"""HTTP streaming for the reader chat, including attachment lifecycle."""
import json
import threading
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from ..chat import answer_styles, chat, chat_models, chat_store, documents, library_search
from ..app import config
from ..app.i18n import tr
from ..app.log import log
from ..engines import engines, usage
from .task_notices import RequestNotice

HEARTBEAT_SECONDS = 10


@contextmanager
def _keepalive(send, cancel):
    """Whole-turn engines can be silent for minutes. Keep the HTTP stream alive."""
    finished = threading.Event()

    def pulse():
        while not finished.wait(HEARTBEAT_SECONDS):
            try:
                send({"heartbeat": True})
            except OSError:
                cancel.set()
                return

    timer = threading.Thread(target=pulse, name="reader-chat-heartbeat", daemon=True)
    timer.start()
    try:
        yield
    finally:
        finished.set()
        timer.join()


def handle(self, ws, body: dict):
    with RequestNotice(getattr(self, "app", None), "reader-chat", paper_id=ws.id) as activity:
        return _handle(self, ws, body, activity)


def _handle(self, ws, body: dict, activity):
    """流式回答：一行一个 JSON，{"t": 片段} … 最后 {"done": true, "id": …} 或 {"error": …}。"""
    text = (body.get("text") or "").strip() or (tr("请解释这张图片。") if body.get("images") else "")
    if not text:
        raise ValueError(tr("问题是空的"))
    thread = chat_store.get(ws, body.get("thread"))
    style = answer_styles.parse(body.get("answer_style", (thread or {}).get("answer_style")))
    cfg = config.load()
    chat_models.require_qa_model(cfg, body.get("model"))
    settings = cfg.get("answer_prompts", {})
    if not thread and "answer_style" not in body:
        style = settings.get("default", answer_styles.DEFAULT)
    template = next((item for item in settings.get("templates", []) if item["id"] == style), None)
    if answer_styles.custom_id(style) and template is None:
        if "answer_style" in body:
            raise ValueError(tr("该提示词已删除，请重新选择回答方式"))
        style = answer_styles.DEFAULT
    context_scope = body.get("context_scope", "paper")
    if context_scope not in ("paper", "selection"):
        raise ValueError("Invalid paper context scope")
    ecfg, m = chat_models.engine_cfg(cfg, body.get("model"))
    from ..chat import chat_options
    options = chat_options.apply(ecfg, body.get("chat_options"))
    images = []
    model = chat_models.label(m)
    tid = thread["id"] if thread else chat_store.new_id()
    refs = [{"anchor": str(r.get("anchor") or ""), "quote": str(r.get("quote") or "")[:1000]}
            for r in (body.get("refs") or [])[:12] if isinstance(r, dict) and r.get("anchor")]
    first = refs[0] if refs else {}
    user = {"content": text, "anchor": body.get("anchor") or first.get("anchor"), "quote": (body.get("quote") or first.get("quote") or "")[:1000],
            "note": body.get("note"), "refs": refs, "answer_style": style, "chat_options": options, "images": images}
    user["documents"] = documents.extract(body.get("documents"))
    if template:
        user["answer_style_name"] = template["name"]
    past = (thread or {}).get("messages", [])
    convo = [{"role": x["role"], "content": x["content"]} for x in past] + [{"role": "user", "content": text}]
    scope = body.get("library_scope")
    if scope is not None:
        user["library_scope"] = scope
    images = chat.receive_images(ws, body.get("images"), ecfg)
    user["images"] = images
    cancel = threading.Event()
    write_lock = threading.Lock()
    committed = False
    sources = None
    missing = []
    pieces: list[str] = []
    meter = usage.Meter(ecfg["engine"])

    def send(obj):
        with write_lock:
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()
    try:
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        send({"model": model, "thread": tid, "answer_style": style,
              **({"answer_style_name": template["name"]} if template else {}),
              "documents": [{k: f[k] for k in ("name", "truncated")} for f in user["documents"]]})
        def seen(actual):
            nonlocal model
            if m.get("engine") == "claude":
                chat_models.remember(m.get("model") or "_default", actual)
            elif not m.get("model"):
                chat_models.remember("last-default:" + m["engine"], actual)
            model = chat_models.pretty(actual)
            send({"model": model})
        attachments = chat.image_paths(ws, past + [user])
        image_options = {"images": attachments} if attachments else {}
        with _keepalive(send, cancel), (TemporaryDirectory(prefix="easyread-chat-") if scope is not None else nullcontext(ws.root)) as directory:
            cwd = Path(directory)
            evidence = None
            if scope is not None:
                lean_ecfg = engines.for_translation(ecfg)
                query = "\n".join([text] + [r["quote"] for r in refs if r["quote"]])
                found = library_search.retrieve(self.app.lib, self.app.lib.passage_index, scope, query, lean_ecfg, cwd, meter, cancel)
                sources = found["sources"]
                missing = found["missing"]
                send({"sources": sources, "missing": missing})
                evidence = library_search.evidence_prompt(found)
            prompt_text = chat.prompt(ws, convo, user["anchor"], user["quote"], ecfg["engine"], refs,
                                      answer_style=style, context_scope=context_scope, evidence=evidence,
                                      custom_prompt=template["prompt"] if template else "")
            prompt_text += documents.context((past + [user])[-chat.HISTORY:])
            if scope is not None and not sources and not (refs or attachments or user["documents"]):
                pieces.append(tr("没有找到相关段落"))
                send({"t": pieces[-1]})
            else:
                for piece in chat.stream(ecfg, prompt_text, cwd, cancel, seen, meter,
                                         qa=(scope is None), library_scope=(scope is not None), **image_options):
                    pieces.append(piece)
                    send({"t": piece})
        if cancel.is_set():
            raise engines.Cancelled()
        msg = chat_store.append(ws, tid, user, "".join(pieces), m["id"], model, meter.snapshot(), sources=sources, missing=missing)
        committed = True
        activity.finish("completed")
        send({"done": True, "id": msg["id"], "usage": msg.get("usage")})
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, engines.Cancelled) as exc:
        disconnected = cancel.is_set() or not isinstance(exc, engines.Cancelled)
        cancel.set()
        if not committed:
            activity.finish("cancelled")
        if pieces and disconnected and not committed:
            chat_store.append(ws, tid, {**user, "note": None}, "".join(pieces) + "\n\n" + tr("（已停止）"),
                              m["id"], model, meter.snapshot(), sources=sources, missing=missing)
    except Exception as e:  # noqa: BLE001
        activity.finish("failed")
        log.exception("对话出错 %s", ws.id)
        try:
            send({"error": str(e)[:500]})
        except OSError:
            pass
    finally:
        saved = chat_store.get(ws, tid) or {}
        retained = {name for message in saved.get("messages", [])
                    for name in message.get("images", [])}
        for path in chat.image_paths(ws, [{"images": images}]):
            if path.relative_to(ws.root.resolve()).as_posix() not in retained:
                path.unlink(missing_ok=True)
