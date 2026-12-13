"""HTTP routes for QiReader transient RSS reading and optional library archiving."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import threading
from urllib.parse import quote, urldefrag

from bs4 import BeautifulSoup

from ..app import config
from ..app.i18n import tr
from ..library.library import sha256_bytes
from ..qireader import mcp_tools as qireader_mcp
from ..qireader.client import QiReaderClient, QiReaderError
from ..qireader.sanitizer import build_library_html, format_published_date, is_public_http_url
from ..weblog import snapshot
from .import_flow import finish_import

_CLIENT_LOCK = threading.Lock()
MAX_JSON_BODY = 4 * 1024 * 1024


def client_for(app) -> QiReaderClient:
    existing = getattr(app, "qireader", None)
    if existing is not None:
        return existing
    with _CLIENT_LOCK:
        existing = getattr(app, "qireader", None)
        if existing is None:
            base = app.lib.root if config.temp_library() else config.HOME
            existing = QiReaderClient(base / ".qireader-session.json")
            app.qireader = existing
        return existing


def _canonical_entry_url(url: str, entry_id: str = "", title: str = "") -> str:
    raw = (url or "").strip()
    if is_public_http_url(raw):
        return snapshot.canonical_url(urldefrag(raw)[0])
    key = (entry_id or "").strip()
    if not key:
        key = sha256_bytes((title or "rss-entry").encode("utf-8"))[:12]
    return f"https://www.qireader.com.cn/entry/{quote(key, safe='')}"


def saved_paper_id(lib, url: str, entry_id: str = "") -> str:
    """O(1) filesystem check whether this RSS entry is already archived in EasyRead's library."""
    raw = (url or "").strip()
    if not raw and not (entry_id or "").strip():
        return ""
    canonical = _canonical_entry_url(raw, entry_id)
    pid = sha256_bytes(("web:" + canonical).encode("utf-8"))[:12]
    return pid if (lib.root / pid / "paper.json").is_file() else ""


def save_entry_to_library(app, data: dict) -> dict:
    """Archive a single user-selected QiReader entry into EasyRead's library."""
    entry = data.get("entry") if isinstance(data.get("entry"), dict) else {}
    html = str(data.get("html") or "")
    translate = bool(data.get("translate", False))
    mode = str(data.get("mode") or "rss").strip().lower()
    category = str(data.get("category") or "").strip()
    stream_id = str(data.get("stream_id") or "").strip()

    raw_url = str(entry.get("url") or "").strip()
    entry_id = str(entry.get("id") or "").strip()
    title = str(entry.get("title") or "").strip()
    author = str(entry.get("author") or "").strip()
    feed_title = str(entry.get("feedTitle") or "").strip()
    published_iso = format_published_date(entry.get("publishedAt") or entry.get("timestamp"))

    if mode == "web":
        if not is_public_http_url(raw_url):
            raise ValueError(tr("缺少可抓取的原文网页链接"))
        ws, fresh = app.lib.import_reference(raw_url, "web")
    else:
        canonical = _canonical_entry_url(raw_url, entry_id, title)
        digest = sha256_bytes(("web:" + canonical).encode("utf-8"))
        existing = app.lib.ws(digest[:12])
        if existing:
            ws, fresh = existing, False
        else:
            if not html.strip() and entry_id and stream_id:
                try:
                    html = client_for(app).entry_content(stream_id, entry_id, base_url=canonical).get("html", "")
                except (QiReaderError, ValueError):
                    html = ""
            if not html.strip() and not str(entry.get("summary") or "").strip() and is_public_http_url(raw_url):
                ws, fresh = app.lib.import_reference(raw_url, "web")
            else:
                doc_html = build_library_html(entry, html)
                soup = BeautifulSoup(doc_html, "html.parser")
                frozen, meta, blocks = snapshot.freeze(soup, canonical, min_text=1)
                if title:
                    meta["title_en"] = title
                if feed_title:
                    meta["venue"] = feed_title
                if author:
                    meta["authors"] = author
                if published_iso:
                    meta["date"] = published_iso
                    meta["year"] = published_iso[:4]
                if entry_id:
                    meta["qireader_entry_id"] = entry_id
                ws, fresh = app.lib._create_web_snapshot(digest, frozen, meta, blocks)

    result = finish_import(
        app,
        ws,
        fresh,
        translate_after=translate,
        scope="all",
        read=not translate,
        resume_processing=translate and not fresh,
        category=category,
    )
    return {**result, "reader_url": f"/read/{ws.id}"}


def _read_json_body(handler) -> dict:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    if length < 0 or length > MAX_JSON_BODY:
        handler.close_connection = True
        raise ValueError(tr("请求内容过大"))
    raw = handler._body() if length else b"{}"
    parsed = json.loads(raw or b"{}")
    if not isinstance(parsed, dict):
        raise ValueError(tr("请求体格式不正确"))
    return parsed


def get(handler, path: str, query: dict) -> bool:
    if path in ("/qireader", "/web/qireader.html"):
        handler._page(config.WEB / "qireader.html")
        return True
    if not path.startswith("/api/qireader/"):
        return False

    client = client_for(handler.app)
    try:
        if path == "/api/qireader/status":
            verify = (query.get("verify") or [""])[0] == "1"
            handler._json(200, {**client.status(verify=verify), "token": handler.app.token})
            return True
        if path == "/api/qireader/bootstrap":
            refresh = (query.get("refresh") or ["0"])[0] in ("1", "true", "True")
            include_stream = (query.get("includeStream") or ["0"])[0] in ("1", "true", "True")
            unread_only = (query.get("unreadOnly") or ["1"])[0] in ("1", "true", "True")
            order = int((query.get("order") or ["0"])[0] or 0)
            count = int((query.get("count") or ["30"])[0] or 30)

            hint_stream = "" if (refresh or not include_stream) else client.default_stream_id
            prefetched_stream = None
            if include_stream and hint_stream and client._has_cookies():
                def _fetch_hint():
                    try:
                        return client.stream(hint_stream, unread_only=unread_only, order=order, count=count)
                    except (QiReaderError, ValueError):
                        return None

                with ThreadPoolExecutor(max_workers=2) as pool:
                    f_boot = pool.submit(client.bootstrap, refresh=refresh)
                    f_stream = pool.submit(_fetch_hint)
                    boot = f_boot.result()
                    prefetched_stream = f_stream.result()
            else:
                boot = client.bootstrap(refresh=refresh)

            if boot.get("connected") and include_stream:
                default_stream = (
                    boot.get("allStreamId")
                    or (boot["subscriptions"][0]["streamId"] if boot.get("subscriptions") else "")
                    or boot.get("readLaterStreamId")
                    or ""
                )
                if default_stream:
                    initial = prefetched_stream if (prefetched_stream and default_stream == hint_stream) else None
                    if initial is None:
                        try:
                            initial = client.stream(default_stream, unread_only=unread_only, order=order, count=count)
                        except (QiReaderError, ValueError):
                            initial = None
                    if initial is not None:
                        for entry in initial.get("entries") or []:
                            entry["savedPaperId"] = saved_paper_id(handler.app.lib, entry.get("url", ""), entry.get("id", ""))
                        boot["initialStream"] = initial
            handler._json(200, {**boot, "token": handler.app.token})
            return True
        if path == "/api/qireader/counts":
            handler._json(200, client.unread_counts())
            return True
        if path == "/api/qireader/search":
            if (query.get("source") or [""])[0] == "mcp" and not qireader_mcp.is_mcp_enabled(handler.app.lib.root):
                handler._json(403, {"error": tr("研究空间 QiReader MCP 检索开关未开启，请先在设置中启用")})
                return True
            q_str = (query.get("q") or query.get("query") or [""])[0]
            cat = (query.get("category") or [""])[0]
            tag = (query.get("tag") or [""])[0]
            sub = (query.get("subscription") or [""])[0]
            sid = (query.get("streamId") or query.get("stream_id") or [""])[0]
            unread_only = (query.get("unreadOnly") or query.get("unread_only") or ["0"])[0] in ("1", "true", "True")
            limit = int((query.get("limit") or ["20"])[0] or 20)
            max_scan = int((query.get("maxScan") or query.get("max_scan") or ["120"])[0] or 120)
            cursor = (query.get("cursor") or query.get("olderThan") or [""])[0]
            handler._json(
                200,
                qireader_mcp.search_articles(
                    client,
                    libroot=handler.app.lib.root,
                    query=q_str,
                    category=cat,
                    tag=tag,
                    subscription=sub,
                    stream_id=sid,
                    unread_only=unread_only,
                    limit=limit,
                    max_scan=max_scan,
                    cursor=cursor,
                ),
            )
            return True
        if path == "/api/qireader/stream":
            stream_id = (query.get("streamId") or [""])[0]
            unread_only = (query.get("unreadOnly") or ["0"])[0] in ("1", "true", "True")
            order = int((query.get("order") or ["0"])[0] or 0)
            older_than = (query.get("olderThan") or [""])[0]
            newer_than = (query.get("newerThan") or [""])[0]
            count = int((query.get("count") or ["30"])[0] or 30)
            result = client.stream(
                stream_id,
                unread_only=unread_only,
                order=order,
                older_than=older_than,
                newer_than=newer_than,
                count=count,
            )
            for entry in result.get("entries") or []:
                entry["savedPaperId"] = saved_paper_id(handler.app.lib, entry.get("url", ""), entry.get("id", ""))
            handler._json(200, result)
            return True
        if path == "/api/qireader/entry":
            stream_id = (query.get("streamId") or [""])[0]
            entry_id = (query.get("entryId") or [""])[0]
            url = (query.get("url") or [""])[0]
            result = client.entry_content(stream_id, entry_id, base_url=url)
            result["savedPaperId"] = saved_paper_id(handler.app.lib, url, entry_id)
            handler._json(200, result)
            return True
    except QiReaderError as err:
        handler._json(err.status, {"error": str(err), "qireader_auth_required": err.auth_required})
        return True
    except ValueError as err:
        handler._json(400, {"error": str(err)})
        return True

    handler._json(404, {"error": "not found"})
    return True


def post(handler, path: str) -> bool:
    if not path.startswith("/api/qireader/"):
        return False

    client = client_for(handler.app)
    try:
        data = _read_json_body(handler)
        if path == "/api/qireader/login":
            mode = str(data.get("mode") or "password").strip().lower()
            host = str(data.get("host") or "").strip() or None
            if mode == "code":
                res = client.login_code(str(data.get("code") or ""), host=host)
            elif mode == "cookie":
                res = client.login_cookie(str(data.get("cookie") or ""), host=host)
            else:
                res = client.login_password(str(data.get("email") or ""), str(data.get("password") or ""), host=host)
            handler._json(200, {**res, "token": handler.app.token})
            return True
        if path == "/api/qireader/logout":
            handler._json(200, client.logout())
            return True
        if path == "/api/qireader/entries":
            stream_id = str(data.get("stream_id") or data.get("streamId") or "")
            entries = data.get("entries") if isinstance(data.get("entries"), list) else []
            handler._json(200, {"contents": client.entry_contents_batch(stream_id, entries)})
            return True
        if path == "/api/qireader/fulltext":
            handler._json(200, client.extract_full_text(str(data.get("url") or "")))
            return True
        if path == "/api/qireader/mark-read":
            kind = str(data.get("type") or "entries")
            handler._json(
                200,
                client.mark_read(
                    kind,
                    entry_ids=data.get("entry_ids") or data.get("entryIds"),
                    subscription_id=str(data.get("subscription_id") or data.get("subscriptionId") or ""),
                    category_id=str(data.get("category_id") or data.get("categoryId") or ""),
                    as_of=data.get("as_of") if data.get("as_of") is not None else data.get("asOf", ""),
                ),
            )
            return True
        if path == "/api/qireader/mark-unread":
            handler._json(200, client.mark_unread(str(data.get("entry_id") or data.get("entryId") or "")))
            return True
        if path == "/api/qireader/tag":
            handler._json(
                200,
                client.set_tag(
                    str(data.get("entry_id") or data.get("entryId") or ""),
                    str(data.get("tag_id") or data.get("tagId") or ""),
                    bool(data.get("active", True)),
                    entry_type=str(data.get("entry_type") or data.get("entryType") or "feed"),
                ),
            )
            return True
        if path == "/api/qireader/save":
            handler._json(200, save_entry_to_library(handler.app, data))
            return True
    except QiReaderError as err:
        handler._json(err.status, {"error": str(err), "qireader_auth_required": err.auth_required})
        return True
    except ValueError as err:
        handler._json(400, {"error": str(err)})
        return True

    handler._json(404, {"error": "not found"})
    return True
