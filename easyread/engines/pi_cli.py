"""Pi Agent one-shot JSON adapter. Tool restriction is not an OS sandbox."""
from __future__ import annotations

import json
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

SETTLE_GRACE = 3.0

THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
# Explicit prompts also suppress native SYSTEM.md and APPEND_SYSTEM.md discovery.
LEAN_ARGS = ["--no-approve", "--offline", "--no-extensions", "--no-mcp", "--no-skills",
             "--no-context-files", "--no-prompt-templates", "--no-themes",
             "--system-prompt", "You are EasyRead's reading assistant. Follow the supplied task using only available tools.",
             "--append-system-prompt", "Do not claim unavailable capabilities or actions you did not perform."]


def path(c):
    return shutil.which(c.get("command") or "pi")


def build_args(executable, c, images=(), skill_args=()):
    from .qa_capabilities import runtime_policy, validate
    selected = runtime_policy("pi", c["_qa_policy"]) if c.get("_qa_policy") else validate("pi", {})
    full = selected["mode"] == "full"
    extra = c.get("extra_args") or []
    if not isinstance(extra, list) or any(not isinstance(arg, str) for arg in extra):
        raise ValueError("Pi extra_args must be a list of strings")
    # Explicit resource arguments bypass Pi's --no-* flags. Never allow them in
    # lean/custom calls, and never retry with weaker restrictions on old CLIs.
    if not full and any(arg != "--verbose" for arg in extra):
        raise ValueError("Pi lean/custom mode supports only --verbose in extra_args; use native full Q&A for other options")
    if full and any(arg.split("=", 1)[0] in {
        "--mode", "--session", "--session-id", "--session-dir", "--continue", "-c", "--resume", "-r",
        "--fork", "--export", "--help", "-h", "--version", "-v", "--list-models", "--",
    } for arg in extra):
        raise ValueError("Pi extra_args cannot change the one-shot protocol or resume sessions")
    args = [executable, *extra, "--mode", "json", "--print", "--no-session"]
    if full:
        args += ["--approve"]  # This invocation only; does not persist project trust.
    else:
        args += LEAN_ARGS
        tools = selected["allowed_tools"] if c.get("_qa_policy") else ["read"]
        args += ["--tools", ",".join(tools)] if tools else ["--no-tools"]
    model = c.get("model") or ""
    if model:
        if not isinstance(model, str) or "/" not in model or not all(model.split("/", 1)):
            raise ValueError("Pi model must be a fully qualified provider/model ID")
        provider, model_id = model.split("/", 1)
        args += ["--provider", provider, "--model", model_id]
    effort = c.get("reasoning_effort") or ""
    if effort:
        if effort not in THINKING_LEVELS:
            raise ValueError("Invalid Pi thinking level")
        args += ["--thinking", effort]
    args += list(skill_args)
    # -- stops image paths from being parsed as options; prompt travels on stdin.
    args += ["--", *("@" + str(Path(image).resolve()) for image in images)]
    return args


def _usage(u):
    cached = int(u.get("cacheRead") or 0)
    used = {"input": int(u.get("input") or 0) + int(u.get("cacheWrite") or 0) + cached,
            "cached": cached, "output": int(u.get("output") or 0)}
    if isinstance(u.get("cost"), dict) and u["cost"].get("total") is not None:
        used["cost_usd"] = float(u["cost"]["total"])
    return used


def parse(out):
    """Read completed messages only, not duplicate turn/agent snapshots or deltas."""
    result = {"text": "", "error": "", "model": "", "aborted": False, "settled": False,
              "stop_reason": "", "usage": []}
    for line in out.split("\n"):  # U+2028/U+2029 are valid within JSON strings.
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "message_end":
            message = event.get("message")
            if not isinstance(message, dict):
                continue
            if message.get("role") in ("assistant", "toolResult") and isinstance(message.get("usage"), dict):
                result["usage"].append(_usage(message["usage"]))
            if message.get("role") != "assistant":
                continue
            content = message.get("content") or []
            result["text"] = "\n\n".join(block["text"] for block in content
                                           if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)).strip()
            result["stop_reason"] = message.get("stopReason") or ""
            result["error"] = str(message.get("errorMessage") or "") if result["stop_reason"] in ("error", "aborted") else ""
            result["aborted"] = result["stop_reason"] == "aborted"
            if message.get("provider") and message.get("model"):
                result["model"] = str(message["provider"]) + "/" + str(message["model"])
        elif kind == "compaction_end" and isinstance(event.get("result"), dict):
            if isinstance(event["result"].get("usage"), dict):
                result["usage"].append(_usage(event["result"]["usage"]))
        elif kind == "auto_retry_end" and event.get("success") is False:
            result["error"] = str(event.get("finalError") or "Pi retry failed")
        elif kind == "agent_settled":
            result["settled"] = True
            result["aborted"] = result["aborted"] or event.get("aborted") is True
    return result


def _wait_proc(proc, timeout=None):
    wait = getattr(proc, "wait", None)
    if not callable(wait):
        return
    try:
        if timeout is None:
            wait()
        else:
            wait(timeout=timeout)
    except TypeError:
        wait()
    except subprocess.TimeoutExpired:
        pass


def _close_stream(stream):
    if stream is None:
        return
    close = getattr(stream, "close", None)
    if callable(close) and not getattr(stream, "closed", False):
        try:
            close()
        except (OSError, ValueError):
            pass


def _iter_lines(proc, prompt, timeout, cancel):
    from . import engines
    deadline = time.monotonic() + timeout
    err_chunks: list[str] = []
    err_len = 0
    q: queue.Queue = queue.Queue()

    def write_stdin():
        stream = getattr(proc, "stdin", None)
        if stream is None:
            return
        try:
            if prompt:
                stream.write(prompt)
                flush = getattr(stream, "flush", None)
                if callable(flush):
                    flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            _close_stream(stream)

    def drain_stderr():
        nonlocal err_len
        stream = getattr(proc, "stderr", None)
        if stream is None:
            return
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                err_chunks.append(chunk)
                err_len += len(chunk)
                while err_len > 16384 and len(err_chunks) > 1:
                    err_len -= len(err_chunks.pop(0))
        except (OSError, ValueError):
            pass
        finally:
            _close_stream(stream)

    def read_stdout():
        stream = getattr(proc, "stdout", None)
        if stream is None:
            q.put(("eof", None))
            return
        try:
            for line in stream:
                q.put(("line", line))
        except (OSError, ValueError):
            pass
        finally:
            _close_stream(stream)
            q.put(("eof", None))

    stdin_thread = threading.Thread(target=write_stdin, daemon=True)
    stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
    stdout_thread = threading.Thread(target=read_stdout, daemon=True)
    stdin_thread.start()
    stderr_thread.start()
    stdout_thread.start()

    saw_output = False
    settle_deadline = None
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise engines.Cancelled()
            now = time.monotonic()
            if now >= deadline:
                raise engines.EngineError(f"Pi Agent exceeded {timeout} seconds")
            if settle_deadline is not None and now >= settle_deadline:
                if proc.poll() is None:
                    proc._settled_reaped = True
                    engines._kill_proc(proc)
                break
            limit = min(deadline, settle_deadline) if settle_deadline is not None else deadline
            wait_s = min(0.1, max(0.01, limit - now))
            try:
                kind, payload = q.get(timeout=wait_s)
            except queue.Empty:
                continue
            if kind == "eof":
                break
            saw_output = True
            if settle_deadline is None and "agent_settled" in payload:
                try:
                    ev = json.loads(payload)
                except ValueError:
                    ev = None
                if isinstance(ev, dict) and ev.get("type") == "agent_settled":
                    settle_deadline = min(deadline, time.monotonic() + SETTLE_GRACE)
            yield payload
        if cancel is not None and cancel.is_set():
            raise engines.Cancelled()
        if proc.poll() is None and getattr(proc, "_settled_reaped", None) is not True:
            grace = SETTLE_GRACE if settle_deadline is not None else 1.0
            _wait_proc(proc, timeout=min(grace, max(0.05, deadline - time.monotonic())))
            if proc.poll() is None and settle_deadline is not None:
                proc._settled_reaped = True
                engines._kill_proc(proc)
        stderr_thread.join(timeout=0.5)
        reaped_after_settle = getattr(proc, "_settled_reaped", None) is True
        if proc.returncode and not reaped_after_settle and not saw_output:
            err = "".join(err_chunks)[-500:]
            raise engines.EngineError(err or f"Pi Agent exited with code {proc.returncode}")
    finally:
        if proc.poll() is None:
            engines._kill_proc(proc)
        _wait_proc(proc, timeout=1.0)
        for thread, stream in ((stdin_thread, getattr(proc, "stdin", None)),
                               (stdout_thread, getattr(proc, "stdout", None)),
                               (stderr_thread, getattr(proc, "stderr", None))):
            thread.join(timeout=0.2)
            if not thread.is_alive():
                _close_stream(stream)


def _communicate(proc, prompt, timeout, cancel):
    return "".join(_iter_lines(proc, prompt, timeout, cancel))


def run(c, prompt, cwd, images=(), cancel=None, meter=None):
    from . import engines, qa_capabilities
    if cancel is not None and cancel.is_set():
        raise engines.Cancelled()
    exe = path(c)
    if not exe:
        raise engines.EngineError("Pi Agent command not found; install and configure Pi first")
    try:
        selected = qa_capabilities.validate("pi", c.get("_qa_policy") or {})
        with qa_capabilities.invocation("pi", selected, prompt) as (skill_args, prompt):
            args = build_args(exe, c, images, skill_args)
            proc = engines._popen(args, Path(cwd))
            try:
                out = _communicate(proc, prompt, int(c.get("timeout") or 1200), cancel)
            finally:
                if proc.poll() is None:
                    engines._kill_proc(proc)
                proc.wait()
            result = parse(out)
    except (ValueError, OSError) as error:
        raise engines.EngineError(str(error)) from None
    if meter is not None:
        for used in result["usage"]:
            meter.add(**used)
    if result["model"]:
        if c.get("_report_model"):
            c["_report_model"](result["model"])
        if not c.get("model"):
            from ..chat.chat_models import remember
            remember("last-default:pi", result["model"])
    if result["aborted"] or (cancel is not None and cancel.is_set()):
        raise engines.Cancelled()
    if proc.returncode and getattr(proc, "_settled_reaped", None) is not True:
        raise engines.EngineError(result["error"] or f"Pi Agent exited with code {proc.returncode}")
    if result["stop_reason"] == "length":
        raise engines.OutputLimitReached("Pi Agent reached the output token limit")
    if result["error"] or result["stop_reason"] == "error":
        raise engines.EngineError(result["error"] or "Pi Agent failed")
    if not result["settled"] or result["stop_reason"] != "stop" or not result["text"]:
        raise engines.EngineError("Pi Agent did not return a completed answer")
    return result["text"]


def stream(c, prompt, cwd, images=(), cancel=None, on_model=None, meter=None):
    from . import engines, qa_capabilities
    if cancel is not None and cancel.is_set():
        raise engines.Cancelled()
    exe = path(c)
    if not exe:
        raise engines.EngineError("Pi Agent command not found; install and configure Pi first")
    report_cb = on_model or c.get("_report_model")
    reported_model = ""

    def report_actual(message):
        nonlocal reported_model
        if message.get("provider") and message.get("model"):
            actual = str(message["provider"]) + "/" + str(message["model"])
            if actual != reported_model:
                reported_model = actual
                if report_cb:
                    report_cb(actual)
                if not c.get("model"):
                    from ..chat.chat_models import remember
                    remember("last-default:pi", actual)

    emitted_any = False
    has_visible_text = False
    ended_newlines = 2
    need_break = False
    turn_streamed = False
    active_block = None
    stop_reason = ""
    error = ""
    aborted = False
    settled = False

    def emit(piece: str):
        nonlocal emitted_any, has_visible_text, ended_newlines, need_break
        if not piece:
            return
        if need_break:
            lead = len(piece) - len(piece.lstrip("\n"))
            missing = max(0, 2 - ended_newlines - lead)
            if missing:
                yield "\n" * missing
                ended_newlines = min(2, ended_newlines + missing)
            need_break = False
        yield piece
        emitted_any = True
        if piece.strip():
            has_visible_text = True
        if "\n" not in piece:
            ended_newlines = 0
        elif piece.strip("\n") == "":
            ended_newlines = min(2, ended_newlines + len(piece))
        else:
            ended_newlines = min(2, len(piece) - len(piece.rstrip("\n")))

    try:
        selected = qa_capabilities.validate("pi", c.get("_qa_policy") or {})
        with qa_capabilities.invocation("pi", selected, prompt) as (skill_args, prompt):
            args = build_args(exe, c, images, skill_args)
            proc = engines._popen(args, Path(cwd))
            try:
                for line in _iter_lines(proc, prompt, int(c.get("timeout") or 1200), cancel):
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    kind = event.get("type")
                    if kind == "message_start":
                        msg = event.get("message")
                        if isinstance(msg, dict) and msg.get("role") == "assistant":
                            report_actual(msg)
                            turn_streamed = False
                            active_block = None
                            error = ""
                            aborted = False
                            if emitted_any:
                                need_break = True
                    elif kind == "message_update":
                        update = event.get("assistantMessageEvent")
                        if isinstance(update, dict) and update.get("type") == "text_delta":
                            delta = update.get("delta")
                            if isinstance(delta, str) and delta:
                                idx = update.get("contentIndex", 0)
                                if turn_streamed and active_block is not None and idx != active_block:
                                    need_break = True
                                active_block = idx
                                turn_streamed = True
                                yield from emit(delta)
                    elif kind == "message_end":
                        message = event.get("message")
                        if not isinstance(message, dict):
                            continue
                        if message.get("role") in ("assistant", "toolResult") and isinstance(message.get("usage"), dict) and meter is not None:
                            meter.add(**_usage(message["usage"]))
                        if message.get("role") != "assistant":
                            continue
                        report_actual(message)
                        stop_reason = message.get("stopReason") or ""
                        error = str(message.get("errorMessage") or "") if stop_reason in ("error", "aborted") else ""
                        aborted = stop_reason == "aborted"
                        content = message.get("content") or []
                        text = "\n\n".join(block["text"] for block in content
                                           if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)).strip()
                        if not turn_streamed and text and stop_reason not in ("error", "aborted"):
                            yield from emit(text)
                        if emitted_any:
                            need_break = True
                        turn_streamed = False
                        active_block = None
                    elif kind == "compaction_end" and isinstance(event.get("result"), dict):
                        if isinstance(event["result"].get("usage"), dict) and meter is not None:
                            meter.add(**_usage(event["result"]["usage"]))
                    elif kind == "auto_retry_start":
                        error = ""
                        aborted = False
                        turn_streamed = False
                        active_block = None
                        if emitted_any:
                            need_break = True
                    elif kind == "auto_retry_end" and event.get("success") is False:
                        error = str(event.get("finalError") or "Pi retry failed")
                    elif kind == "agent_settled":
                        settled = True
                        aborted = aborted or event.get("aborted") is True
            finally:
                if proc.poll() is None:
                    engines._kill_proc(proc)
                _wait_proc(proc, timeout=1.0)
    except (ValueError, OSError) as err:
        raise engines.EngineError(str(err)) from None

    if aborted or (cancel is not None and cancel.is_set()):
        raise engines.Cancelled()
    if proc.returncode and getattr(proc, "_settled_reaped", None) is not True:
        raise engines.EngineError(error or f"Pi Agent exited with code {proc.returncode}")
    if stop_reason == "length":
        raise engines.OutputLimitReached("Pi Agent reached the output token limit")
    if error or stop_reason == "error":
        raise engines.EngineError(error or "Pi Agent failed")
    if not settled or stop_reason != "stop" or not has_visible_text:
        raise engines.EngineError("Pi Agent did not return a completed answer")
