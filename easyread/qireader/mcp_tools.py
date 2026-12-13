"""Read-only QiReader RSS directory, tag/category-scoped search, and article reading for MCP & HTTP."""
from __future__ import annotations

from pathlib import Path
import re
import shlex
import threading

from bs4 import BeautifulSoup, NavigableString, Tag

from ..app import config, prefs
from ..library.library import sha256_bytes
from ..library.store import read_json
from ..weblog import snapshot
from .client import QiReaderClient, QiReaderError
from .sanitizer import format_published_date, is_public_http_url

_CACHE_LOCK = threading.Lock()
_CLIENT_CACHE: dict[Path, tuple[int, QiReaderClient]] = {}

MCP_GUIDANCE = (
    " QiReader RSS tools are enabled (read-only): call qireader_list_feeds first to inspect "
    "categories and tags, then narrow searches with qireader_search_articles by tag, category, "
    "or subscription before reading full articles with qireader_read_article."
)

TOOL_DESCRIPTIONS = {
    "qireader_list_feeds": (
        "List the user's QiReader RSS categories (folders), tags (including Read Later), and subscriptions "
        "with unread counts and stream_id values. Call this first to pick a narrow tag, category, or feed "
        "before searching articles. Read-only."
    ),
    "qireader_search_articles": (
        "Search or list QiReader RSS articles scoped by tag, category (folder), subscription, or stream_id "
        "to narrow down candidates across large feeds. Scans entries in memory without writing to disk; pass "
        "cursor=next_cursor to continue scanning older articles beyond one call. Read-only; never modifies "
        "read status or the EasyRead library."
    ),
    "qireader_read_article": (
        "Read the cleaned plain text/Markdown body of one QiReader RSS article identified by stream_id and "
        "entry_id (optionally fetching full webpage text with full_text=true). Read-only; never marks read "
        "or saves into the library."
    ),
}


def _same_as_configured_library(libroot: Path) -> bool:
    try:
        return libroot.resolve() == config.library_dir().resolve()
    except OSError:
        return False


def _prefs_candidates(libroot: Path | None) -> list[Path]:
    out: list[Path] = []
    if libroot is not None:
        root = Path(libroot)
        out.append(root / ".prefs.json")
        out.append(root.parent / "prefs.json")
        if _same_as_configured_library(root):
            out.append(prefs.path())
    else:
        out.append(prefs.path())
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in out:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def is_mcp_enabled(libroot: Path | None = None) -> bool:
    """Return True only when ui.features.qireader_mcp is explicitly enabled (default False)."""
    for candidate in _prefs_candidates(libroot):
        if candidate.is_file():
            data = read_json(candidate, {}) or {}
            ui = data.get("ui") if isinstance(data, dict) else {}
            features = ui.get("features") if isinstance(ui, dict) else {}
            if isinstance(features, dict) and "qireader_mcp" in features:
                return features.get("qireader_mcp") is True
            return False
    return False


def _session_path(libroot: Path | None) -> Path:
    candidates: list[Path] = []
    if libroot is not None:
        root = Path(libroot)
        candidates.append(root / ".qireader-session.json")
        candidates.append(root.parent / ".qireader-session.json")
        if _same_as_configured_library(root):
            candidates.append(config.HOME / ".qireader-session.json")
    else:
        candidates.append(config.HOME / ".qireader-session.json")
    for p in candidates:
        if p.is_file():
            return p
    if libroot is not None:
        root = Path(libroot)
        return (root / ".qireader-session.json") if config.temp_library() else (root.parent / ".qireader-session.json")
    return config.HOME / ".qireader-session.json"


def resolve_client(libroot: Path | None = None) -> QiReaderClient:
    path = _session_path(libroot)
    try:
        mtime = path.stat().st_mtime_ns if path.is_file() else -1
    except OSError:
        mtime = -1
    with _CACHE_LOCK:
        cached = _CLIENT_CACHE.get(path)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        client = QiReaderClient(path)
        _CLIENT_CACHE[path] = (mtime, client)
        return client


def _saved_doc_id(libroot: Path | None, url: str, entry_id: str) -> str:
    if libroot is None:
        return ""
    raw = (url or "").strip()
    if is_public_http_url(raw):
        from urllib.parse import urldefrag
        canonical = snapshot.canonical_url(urldefrag(raw)[0])
    elif entry_id:
        from urllib.parse import quote
        canonical = f"https://www.qireader.com.cn/entry/{quote(entry_id, safe='')}"
    else:
        return ""
    pid = sha256_bytes(("web:" + canonical).encode("utf-8"))[:12]
    return pid if (Path(libroot) / pid / "paper.json").is_file() else ""


def html_to_readable_text(raw_html: str, *, max_chars: int = 20000) -> str:
    """Convert sanitized RSS HTML to clean, token-efficient Markdown-like plain text."""
    if not isinstance(raw_html, str) or not raw_html.strip():
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    lines: list[str] = []

    def inline_text(node) -> str:
        if isinstance(node, NavigableString):
            return str(node)
        if not isinstance(node, Tag):
            return ""
        name = node.name.lower()
        if name == "br":
            return "\n"
        if name == "code":
            return f"`{node.get_text()}`"
        if name == "a":
            label = "".join(inline_text(c) for c in node.children).strip()
            href = str(node.get("href") or "").strip()
            if href and label and href != label:
                return f"[{label}]({href})"
            return label or href
        if name == "img":
            alt = str(node.get("alt") or "").strip()
            return f"[Image: {alt}]" if alt else ""
        return "".join(inline_text(c) for c in node.children)

    def walk(node):
        if isinstance(node, NavigableString):
            txt = str(node).strip()
            if txt:
                lines.append(txt)
            return
        if not isinstance(node, Tag):
            return
        name = node.name.lower()
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = min(4, int(name[1]))
            txt = " ".join(inline_text(node).split())
            if txt:
                lines.append(f"\n{'#' * level} {txt}\n")
        elif name == "pre":
            code = node.get_text().strip("\n")
            if code.strip():
                lines.append(f"\n```\n{code}\n```\n")
        elif name == "blockquote":
            txt = " ".join(inline_text(node).split())
            if txt:
                lines.append(f"\n> {txt}\n")
        elif name == "li":
            txt = " ".join(inline_text(node).split())
            if txt:
                lines.append(f"- {txt}")
        elif name in ("p", "figcaption", "tr"):
            txt = re.sub(r"[ \t]+", " ", inline_text(node)).strip()
            if txt:
                lines.append(f"\n{txt}\n")
        elif name == "hr":
            lines.append("\n---\n")
        else:
            for child in node.children:
                walk(child)

    walk(soup.body if soup.body else soup)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n\n...[truncated]"
    return text


def _tokenize_query(query: str) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    try:
        parts = shlex.split(q)
    except ValueError:
        parts = q.split()
    return [p.lower() for p in parts if p.strip()]


def _match_named(items: list[dict], needle: str, label_key: str, *, extra_keys: tuple[str, ...] = ()) -> dict | None:
    target = needle.strip().lower()
    if not target:
        return None
    for item in items:
        if str(item.get(label_key) or "").strip().lower() == target:
            return item
    for item in items:
        if target in str(item.get(label_key) or "").lower():
            return item
        for ek in extra_keys:
            if target in str(item.get(ek) or "").lower():
                return item
    return None


def list_feeds(client: QiReaderClient, *, query: str = "", include_subscriptions: bool = True) -> dict:
    boot = client.bootstrap()
    if not boot.get("connected"):
        raise ValueError("QiReader account is not signed in. Open /qireader in EasyRead to sign in first.")

    needle = (query or "").strip().lower()
    sub_cats: dict[str, list[str]] = {}
    categories = []
    for folder in boot.get("folders") or []:
        label = str(folder.get("label") or "")
        subs = folder.get("subscriptions") or []
        for s in subs:
            if s.get("id"):
                sub_cats.setdefault(str(s["id"]), []).append(label)
        if not needle or needle in label.lower():
            categories.append({
                "id": str(folder.get("id") or ""),
                "label": label,
                "stream_id": str(folder.get("streamId") or ""),
                "unread_count": int(folder.get("unreadCount") or 0),
                "subscription_count": len(subs),
            })

    tags = []
    if boot.get("readLaterStreamId"):
        rl_entry = {
            "id": str(boot.get("readLaterTagId") or ""),
            "label": "稍后读",  # i18n-ok: canonical QiReader Read Later tag label
            "system_label": "!readlater",
            "stream_id": str(boot.get("readLaterStreamId") or ""),
        }
        if not needle or needle in ("readlater", "read later", "!readlater", "稍后读"):  # i18n-ok: tag alias matching
            tags.append(rl_entry)
    for tag in boot.get("tags") or []:
        label = str(tag.get("label") or "")
        if not needle or needle in label.lower():
            tags.append({
                "id": str(tag.get("id") or ""),
                "label": label,
                "stream_id": str(tag.get("streamId") or ""),
            })

    out = {
        "host": boot.get("host") or "",
        "total_unread": int(boot.get("totalUnread") or 0),
        "all_stream_id": str(boot.get("allStreamId") or ""),
        "read_later_stream_id": str(boot.get("readLaterStreamId") or ""),
        "categories": categories,
        "tags": tags,
    }
    if include_subscriptions:
        subs_out = []
        for sub in boot.get("subscriptions") or []:
            title = str(sub.get("title") or "")
            home = str(sub.get("homePageUrl") or "")
            cats = sub_cats.get(str(sub.get("id") or ""), [])
            if needle and needle not in title.lower() and needle not in home.lower() and not any(needle in c.lower() for c in cats):
                continue
            subs_out.append({
                "id": str(sub.get("id") or ""),
                "feed_id": str(sub.get("feedId") or ""),
                "title": title,
                "stream_id": str(sub.get("streamId") or ""),
                "unread_count": int(sub.get("unreadCount") or 0),
                "categories": cats,
                "home_page_url": home,
            })
        out["subscriptions"] = subs_out
    return out


def search_articles(
    client: QiReaderClient,
    *,
    libroot: Path | None = None,
    query: str = "",
    category: str = "",
    tag: str = "",
    subscription: str = "",
    stream_id: str = "",
    unread_only: bool = False,
    limit: int = 20,
    max_scan: int = 120,
    cursor: str = "",
) -> dict:
    boot = client.bootstrap()
    if not boot.get("connected"):
        raise ValueError("QiReader account is not signed in. Open /qireader in EasyRead to sign in first.")

    safe_limit = max(1, min(int(limit or 20), 100))
    safe_scan = max(10, min(int(max_scan or 120), 1000))

    target_stream = (stream_id or "").strip()
    scope_label = ""
    if target_stream:
        scope_label = target_stream
    elif (tag or "").strip():
        t_raw = tag.strip()
        if t_raw.lower() in ("!readlater", "readlater", "read later", "稍后读") and boot.get("readLaterStreamId"):  # i18n-ok: tag alias matching
            target_stream = str(boot["readLaterStreamId"])
            scope_label = "tag:!readlater"
        else:
            found = _match_named(boot.get("tags") or [], t_raw, "label")
            if not found:
                avail = [str(x.get("label") or "") for x in (boot.get("tags") or [])[:20]]
                raise ValueError(f"QiReader tag not found: {t_raw!r}. Available tags: {', '.join(avail)}")
            target_stream = str(found["streamId"])
            scope_label = f"tag:{found['label']}"
    elif (category or "").strip():
        c_raw = category.strip()
        found = _match_named(boot.get("folders") or [], c_raw, "label")
        if not found:
            avail = [str(x.get("label") or "") for x in (boot.get("folders") or [])[:20]]
            raise ValueError(f"QiReader category not found: {c_raw!r}. Available categories: {', '.join(avail)}")
        target_stream = str(found["streamId"])
        scope_label = f"category:{found['label']}"
    elif (subscription or "").strip():
        s_raw = subscription.strip()
        found = _match_named(boot.get("subscriptions") or [], s_raw, "title", extra_keys=("homePageUrl", "feedUrl"))
        if not found:
            raise ValueError(f"QiReader subscription not found: {s_raw!r}. Call qireader_list_feeds to inspect subscriptions.")
        target_stream = str(found["streamId"])
        scope_label = f"subscription:{found['title']}"
    else:
        target_stream = str(boot.get("allStreamId") or "")
        scope_label = "all"
        if not target_stream:
            return {
                "stream_id": "",
                "scope_label": "all",
                "query": query,
                "scanned": 0,
                "matched": 0,
                "has_more_in_stream": False,
                "next_cursor": "",
                "items": [],
            }

    sub_by_id = {str(s["id"]): s for s in (boot.get("subscriptions") or []) if s.get("id")}
    sub_by_feed = {str(s["feedId"]): s for s in (boot.get("subscriptions") or []) if s.get("feedId")}
    tag_by_id = {str(t["id"]): str(t.get("label") or "") for t in (boot.get("tags") or []) if t.get("id")}
    if boot.get("readLaterTagId"):
        tag_by_id[str(boot["readLaterTagId"])] = "!readlater"

    tokens = _tokenize_query(query)
    items: list[dict] = []
    seen_ids: set[str] = set()
    scanned = 0
    cursor = str(cursor or "").strip()
    has_more = True

    while scanned < safe_scan and len(items) < safe_limit and has_more:
        batch_size = min(100, safe_scan - scanned)
        page = client.stream(
            target_stream,
            unread_only=bool(unread_only),
            order=0,
            older_than=cursor,
            count=batch_size,
        )
        batch = page.get("entries") or []
        if not batch:
            has_more = False
            break
        scanned += len(batch)
        last_ts = str(batch[-1].get("timestamp") or "")
        has_more = (not bool(page.get("end", True))) and bool(last_ts) and last_ts != cursor
        cursor = last_ts

        for entry in batch:
            eid = str(entry.get("id") or "")
            if not eid or eid in seen_ids:
                continue
            seen_ids.add(eid)
            sub = sub_by_id.get(str(entry.get("subscriptionId") or "")) or sub_by_feed.get(str(entry.get("feedId") or ""))
            feed_title = str((sub or {}).get("title") or entry.get("feedTitle") or "")
            title = str(entry.get("title") or "")
            summary_plain = BeautifulSoup(str(entry.get("summary") or ""), "html.parser").get_text(" ", strip=True)
            author = str(entry.get("author") or "")
            url = str(entry.get("url") or "")
            if tokens:
                haystack = f"{title}\n{summary_plain}\n{author}\n{feed_title}\n{url}".lower()
                if not all(tok in haystack for tok in tokens):
                    continue
            items.append({
                "entry_id": eid,
                "stream_id": target_stream,
                "title": title,
                "feed_title": feed_title,
                "author": author,
                "url": url,
                "published_at": format_published_date(entry.get("publishedAt") or entry.get("crawledAt")),
                "unread": bool(entry.get("unread")),
                "tags": [tag_by_id[tid] for tid in (entry.get("tagIds") or []) if tid in tag_by_id],
                "summary": summary_plain[:400],
                "saved_document_id": _saved_doc_id(libroot, url, eid),
            })
            if len(items) >= safe_limit:
                break

    return {
        "stream_id": target_stream,
        "scope_label": scope_label,
        "query": query,
        "scanned": scanned,
        "matched": len(items),
        "has_more_in_stream": has_more,
        "next_cursor": cursor if has_more else "",
        "items": items,
    }


def read_article(
    client: QiReaderClient,
    *,
    stream_id: str,
    entry_id: str,
    url: str = "",
    full_text: bool = False,
    max_chars: int = 20000,
) -> dict:
    if not client._has_cookies():
        raise ValueError("QiReader account is not signed in. Open /qireader in EasyRead to sign in first.")
    safe_chars = max(500, min(int(max_chars or 20000), 60000))
    if full_text and (url or "").strip():
        data = client.extract_full_text(url)
        source = f"full_text:{data.get('source') or 'web'}"
        raw_html = data.get("html") or ""
    else:
        data = client.entry_content(stream_id, entry_id, base_url=url)
        source = "rss"
        raw_html = data.get("html") or ""
    return {
        "stream_id": stream_id,
        "entry_id": entry_id,
        "url": url,
        "source": source,
        "text": html_to_readable_text(raw_html, max_chars=safe_chars),
    }


def make_mcp_handlers(libroot: Path | None = None, *, client_getter=None) -> list[tuple[str, object, str]]:
    """Return the 3 read-only QiReader MCP tool callables gated by is_mcp_enabled."""

    def _client() -> QiReaderClient:
        if not is_mcp_enabled(libroot):
            raise ValueError("QiReader MCP access is disabled in EasyRead Settings.")
        return client_getter() if client_getter is not None else resolve_client(libroot)

    def qireader_list_feeds(query: str = "", include_subscriptions: bool = True) -> dict:
        return list_feeds(_client(), query=query, include_subscriptions=include_subscriptions)

    def qireader_search_articles(
        query: str = "",
        category: str = "",
        tag: str = "",
        subscription: str = "",
        stream_id: str = "",
        unread_only: bool = False,
        limit: int = 20,
        max_scan: int = 120,
        cursor: str = "",
    ) -> dict:
        return search_articles(
            _client(),
            libroot=libroot,
            query=query,
            category=category,
            tag=tag,
            subscription=subscription,
            stream_id=stream_id,
            unread_only=unread_only,
            limit=limit,
            max_scan=max_scan,
            cursor=cursor,
        )

    def qireader_read_article(
        stream_id: str,
        entry_id: str,
        url: str = "",
        full_text: bool = False,
        max_chars: int = 20000,
    ) -> dict:
        return read_article(
            _client(),
            stream_id=stream_id,
            entry_id=entry_id,
            url=url,
            full_text=full_text,
            max_chars=max_chars,
        )

    return [
        ("qireader_list_feeds", qireader_list_feeds, TOOL_DESCRIPTIONS["qireader_list_feeds"]),
        ("qireader_search_articles", qireader_search_articles, TOOL_DESCRIPTIONS["qireader_search_articles"]),
        ("qireader_read_article", qireader_read_article, TOOL_DESCRIPTIONS["qireader_read_article"]),
    ]
