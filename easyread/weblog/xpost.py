"""Import public X (Twitter) articles and posts into EasyRead's frozen web format."""
from __future__ import annotations

from concurrent.futures import CancelledError
from datetime import datetime, timezone
import html
import json
import re
from urllib.parse import urldefrag, urlparse

from bs4 import BeautifulSoup

from ..app.i18n import tr
from ..pdf import sources
from . import snapshot

X_HOSTS = frozenset({
    "x.com",
    "twitter.com",
    "fxtwitter.com",
    "fixupx.com",
    "vxtwitter.com",
    "fixvx.com",
    "twittpr.com",
})

_RESERVED_USERS = frozenset({"i", "web", "intent", "home", "explore", "search"})
_STATUS_DIRECT_RE = re.compile(r"^/(?:i/(?:web/)?)?status(?:es)?/(\d+)(?:/.*)?$", re.I)
_ARTICLE_ONLY_RE = re.compile(r"^/i/articles?/(\d+)(?:/.*)?$", re.I)
_STATUS_USER_RE = re.compile(r"^/([A-Za-z0-9_]{1,30})/(?:status(?:es)?|articles?)/(\d+)(?:/.*)?$", re.I)
_ARTICLE_LINK_RE = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:i|[A-Za-z0-9_]{1,30})/(?:articles?|status(?:es)?)/\d+\S*", re.I)
_TRAILING_TCO_RE = re.compile(r"(?:\s*https?://t\.co/[A-Za-z0-9]+)+\s*$", re.I)
_IMPLICIT_HEADING_RE = re.compile(r"^(?:[一二三四五六七八九十百]+[、.．]|第[一二三四五六七八九十百\d]+[章节部分篇][：:、\s])\s*\S")
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
_FENCED_CODE_RE = re.compile(r"^\s*```[^\n]*\n(.*?)\n```\s*$", re.S)

MAX_EMBED_TWEETS = 5
_STYLE_ORDER = (
    ("CODE", "code"),
    ("STRIKETHROUGH", "del"),
    ("UNDERLINE", "u"),
    ("ITALIC", "em"),
    ("BOLD", "strong"),
)
_SUPPORTED_STYLES = frozenset(name for name, _ in _STYLE_ORDER)

_PAGE_CSS = """
:root {
  color-scheme: light;
  --x-bg: #fbfaf6;
  --x-surface: #f3efe6;
  --x-ink: #23211d;
  --x-ink-2: #5a554c;
  --x-ink-3: #8c8579;
  --x-rule: #e2dcd0;
  --x-accent: #2d6173;
  --x-code-bg: #1e1d1a;
  --x-code-ink: #ece7dc;
  --x-inline-code-bg: #ece7dc;
}
:root[data-easyread-theme="dark"] {
  color-scheme: dark;
  --x-bg: #1a1917;
  --x-surface: #23221f;
  --x-ink: #ddd7cb;
  --x-ink-2: #b2aa9c;
  --x-ink-3: #7d766b;
  --x-rule: #33312d;
  --x-accent: #86b8c9;
  --x-code-bg: #121110;
  --x-code-ink: #ddd7cb;
  --x-inline-code-bg: #2c2a26;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-easyread-theme="light"]) {
    color-scheme: dark;
    --x-bg: #1a1917;
    --x-surface: #23221f;
    --x-ink: #ddd7cb;
    --x-ink-2: #b2aa9c;
    --x-ink-3: #7d766b;
    --x-rule: #33312d;
    --x-accent: #86b8c9;
    --x-code-bg: #121110;
    --x-code-ink: #ddd7cb;
    --x-inline-code-bg: #2c2a26;
  }
}
html {
  background: var(--x-bg);
}
body {
  max-width: var(--er-measure, 40em);
  margin: 0 auto;
  padding: 36px 24px 80px;
  color: var(--x-ink);
  background: var(--x-bg);
  font-family: var(--er-font, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", "Microsoft YaHei", sans-serif);
  font-size: var(--er-fs, 18px);
  line-height: var(--er-lh, 1.82);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
article h1.x-title {
  font-size: 1.62em;
  line-height: 1.32;
  font-weight: 700;
  margin: 0 0 18px;
  letter-spacing: -0.01em;
  color: var(--x-ink);
}
.x-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--x-rule);
  font-size: 0.8em;
  line-height: 1.5;
  color: var(--x-ink-2);
}
.x-avatar {
  width: 40px;
  height: 40px;
  border-radius: 9999px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid var(--x-rule);
}
.x-author-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 10px;
}
.x-author-name {
  font-weight: 700;
  color: var(--x-ink);
}
.x-cover {
  margin: 0 0 26px;
}
article figure {
  margin: 24px 0;
}
article figure img {
  display: block;
  max-width: 100%;
  width: 100%;
  height: auto;
  border-radius: 10px;
  border: 1px solid var(--x-rule);
  cursor: zoom-in;
}
article figcaption {
  margin-top: 8px;
  font-size: 0.78em;
  color: var(--x-ink-3);
  text-align: center;
}
article h2 {
  font-size: 1.28em;
  line-height: 1.4;
  font-weight: 700;
  margin: 2em 0 0.75em;
  color: var(--x-ink);
}
article h3 {
  font-size: 1.12em;
  line-height: 1.45;
  font-weight: 700;
  margin: 1.6em 0 0.55em;
  color: var(--x-ink);
}
article h4 {
  font-size: 1.02em;
  line-height: 1.5;
  font-weight: 700;
  margin: 1.3em 0 0.45em;
  color: var(--x-ink);
}
article p {
  margin: 0 0 1em;
  word-break: break-word;
}
article p.x-list-note {
  padding-left: 1.5em;
  color: var(--x-ink-2);
}
article ul, article ol {
  margin: 0 0 1.05em;
  padding-left: 1.5em;
}
article li {
  margin: 0 0 0.5em;
}
article blockquote {
  margin: 1.25em 0;
  padding: 12px 18px;
  border-left: 3.5px solid var(--x-accent);
  background: var(--x-surface);
  color: var(--x-ink-2);
  border-radius: 0 8px 8px 0;
}
article blockquote.x-lead {
  border-left-color: var(--x-ink-3);
  font-size: 0.94em;
}
article blockquote p {
  margin: 0 0 0.55em;
}
article blockquote p:last-child {
  margin-bottom: 0;
}
article pre {
  margin: 1.15em 0;
  padding: 14px 16px;
  background: var(--x-code-bg);
  color: var(--x-code-ink);
  border-radius: 10px;
  overflow-x: auto;
  font-size: 0.82em;
  line-height: 1.58;
}
article code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.9em;
  background: var(--x-inline-code-bg);
  padding: 2px 5px;
  border-radius: 4px;
}
article pre code {
  background: none;
  padding: 0;
  color: inherit;
}
article hr {
  border: 0;
  border-top: 1px solid var(--x-rule);
  margin: 1.8em 0;
}
article a {
  color: var(--x-accent);
  text-decoration: none;
}
article a:hover {
  text-decoration: underline;
}
.x-embed-card {
  margin: 1.2em 0;
  padding: 14px 16px;
  border: 1px solid var(--x-rule);
  border-radius: 12px;
  background: var(--x-surface);
  font-size: 0.84em;
  line-height: 1.58;
  color: var(--x-ink-2);
}
.x-embed-author {
  font-weight: 700;
  color: var(--x-ink);
  margin-bottom: 6px;
}
.x-embed-body {
  color: var(--x-ink);
  margin: 0 0 8px;
  white-space: pre-wrap;
  word-break: break-word;
}
.x-embed-link {
  font-size: 0.92em;
  word-break: break-all;
}
@media (max-width: 640px) {
  body {
    padding: 22px 16px 64px;
  }
}
""".strip()


def _host(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return ""
    host = parsed.hostname.lower()
    for prefix in ("www.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
            break
    return host if host in X_HOSTS else ""


def is_x_url(url: str) -> bool:
    return bool(_host(url))


def parse_url(url: str) -> tuple[str, str | None, str] | None:
    if not is_x_url(url):
        return None
    path = urlparse(url.strip()).path or ""
    m = _STATUS_DIRECT_RE.match(path)
    if m:
        return ("status", None, m.group(1))
    m = _ARTICLE_ONLY_RE.match(path)
    if m:
        return ("article_only", None, m.group(1))
    m = _STATUS_USER_RE.match(path)
    if m:
        user = m.group(1)
        if user.lower() in _RESERVED_USERS:
            if "/article" in path.lower():
                return ("article_only", None, m.group(2))
            return ("status", None, m.group(2))
        return ("status", user, m.group(2))
    return ("unsupported", None, "")


def canonical_url(url: str) -> str:
    raw = urldefrag((url or "").strip())[0]
    parsed = parse_url(raw)
    if parsed and parsed[0] == "status":
        return f"https://x.com/i/status/{parsed[2]}"
    return raw


def _normalize_entity_map(raw_map) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if isinstance(raw_map, list):
        for item in raw_map:
            if isinstance(item, dict) and "key" in item and isinstance(item.get("value"), dict):
                out[str(item["key"])] = item["value"]
    elif isinstance(raw_map, dict):
        for key, value in raw_map.items():
            if isinstance(value, dict):
                out[str(key)] = value
    return out


def _media_image_url(media: dict) -> tuple[str, bool]:
    info = (media or {}).get("media_info") or {}
    typename = str(info.get("__typename") or "")
    is_video = typename in ("ApiVideo", "ApiGif")
    preview = info.get("preview_image") or {}
    img = info.get("original_img_url") or preview.get("original_img_url") or (media or {}).get("url") or ""
    return str(img).strip(), is_video


def _index_media_entities(article: dict) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for media in article.get("media_entities") or []:
        if not isinstance(media, dict):
            continue
        for key_field in ("media_id", "id", "media_key"):
            val = media.get(key_field)
            if val is not None and str(val):
                index[str(val)] = media
    return index


def _iso_date(tweet: dict, article: dict | None = None) -> str:
    created = (article or {}).get("created_at") or ""
    if isinstance(created, str) and len(created) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", created):
        return created[:10]
    ts = tweet.get("created_timestamp")
    if isinstance(ts, (int, float)) or (isinstance(ts, str) and ts.isdigit()):
        try:
            return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return ""
    return ""


def _safe_http_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return raw
    return ""


def _autolink_text(text: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in _URL_RE.finditer(text):
        start, end = m.span()
        if start > pos:
            parts.append(html.escape(text[pos:start]).replace("\n", "<br>"))
        raw = m.group(0)
        trimmed = raw.rstrip(".,;:!?)]}\"'")
        trailing = raw[len(trimmed):]
        safe = _safe_http_url(trimmed)
        if safe:
            esc = html.escape(safe, quote=True)
            parts.append(f'<a href="{esc}">{html.escape(trimmed)}</a>')
        else:
            parts.append(html.escape(trimmed))
        if trailing:
            parts.append(html.escape(trailing))
        pos = end
    if pos < len(text):
        parts.append(html.escape(text[pos:]).replace("\n", "<br>"))
    return "".join(parts)


def _render_styled_chunk(chunk: str, active_styles: frozenset[str]) -> str:
    out = html.escape(chunk).replace("\n", "<br>")
    for style_name, tag in _STYLE_ORDER:
        if style_name in active_styles:
            out = f"<{tag}>{out}</{tag}>"
    return out


def _render_inline(text: str, block: dict, entity_map: dict[str, dict]) -> str:
    n = len(text)
    if n == 0:
        return ""
    hrefs: list[str | None] = [None] * n
    styles: list[set[str]] = [set() for _ in range(n)]

    # 1. Explicit LINK entities (highest link precedence)
    for er in block.get("entityRanges") or []:
        if not isinstance(er, dict):
            continue
        ent = entity_map.get(str(er.get("key")))
        if not ent or str(ent.get("type") or "").upper() != "LINK":
            continue
        url = _safe_http_url((ent.get("data") or {}).get("url") or "")
        if not url:
            continue
        try:
            start = max(0, int(er.get("offset", 0)))
            end = min(n, start + max(0, int(er.get("length", 0))))
        except (TypeError, ValueError):
            continue
        for idx in range(start, end):
            hrefs[idx] = url

    data = block.get("data") or {}
    # 2. Inline data.urls (fill only where LINK entity did not set href)
    for item in data.get("urls") or []:
        if not isinstance(item, dict):
            continue
        raw_url = item.get("url") or item.get("expanded_url") or item.get("text") or ""
        if isinstance(raw_url, dict):
            raw_url = raw_url.get("url") or raw_url.get("expanded_url") or ""
        url = _safe_http_url(str(raw_url))
        if not url:
            continue
        try:
            start = max(0, int(item.get("fromIndex", 0)))
            end = min(n, int(item.get("toIndex", 0)))
        except (TypeError, ValueError):
            continue
        for idx in range(start, end):
            if hrefs[idx] is None:
                hrefs[idx] = url

    # 3. Inline data.mentions (lowest link precedence; never nests inside LINK)
    for item in data.get("mentions") or []:
        if not isinstance(item, dict):
            continue
        handle = str(item.get("text") or "").strip().lstrip("@")
        if not handle or not re.fullmatch(r"[A-Za-z0-9_]{1,30}", handle):
            continue
        url = f"https://x.com/{handle}"
        try:
            start = max(0, int(item.get("fromIndex", 0)))
            end = min(n, int(item.get("toIndex", 0)))
        except (TypeError, ValueError):
            continue
        for idx in range(start, end):
            if hrefs[idx] is None:
                hrefs[idx] = url

    # 4. Inline styles
    for sr in block.get("inlineStyleRanges") or []:
        if not isinstance(sr, dict):
            continue
        style = str(sr.get("style") or "").upper()
        if style not in _SUPPORTED_STYLES:
            continue
        try:
            start = max(0, int(sr.get("offset", 0)))
            end = min(n, start + max(0, int(sr.get("length", 0))))
        except (TypeError, ValueError):
            continue
        for idx in range(start, end):
            styles[idx].add(style)

    # Emit two-level runs: outer contiguous href, inner contiguous style set
    out: list[str] = []
    i = 0
    while i < n:
        cur_href = hrefs[i]
        j = i + 1
        while j < n and hrefs[j] == cur_href:
            j += 1
        inner: list[str] = []
        k = i
        while k < j:
            cur_styles = frozenset(styles[k])
            m = k + 1
            while m < j and frozenset(styles[m]) == cur_styles:
                m += 1
            inner.append(_render_styled_chunk(text[k:m], cur_styles))
            k = m
        segment = "".join(inner)
        if cur_href:
            out.append(f'<a href="{html.escape(cur_href, quote=True)}">{segment}</a>')
        else:
            out.append(segment)
        i = j
    return "".join(out)


def _render_embed_card(tweet_id: str, embedded: dict | None = None) -> str:
    fallback_url = f"https://x.com/i/status/{tweet_id}" if tweet_id else "https://x.com"
    if not isinstance(embedded, dict):
        esc_url = html.escape(fallback_url, quote=True)
        label = f"x.com/i/status/{tweet_id}" if tweet_id else "x.com"
        return (
            '<div class="x-embed-card" translate="no">'
            f'<div class="x-embed-link"><a href="{esc_url}">{html.escape(label)}</a></div>'
            '</div>'
        )
    author = embedded.get("author") or {}
    name = (author.get("name") or "").strip()
    handle = (author.get("screen_name") or "").strip()
    author_line = f"{name} (@{handle})" if name and handle and name != handle else (name or (f"@{handle}" if handle else "X"))
    eid = str(embedded.get("id") or tweet_id).strip()
    link = _safe_http_url(embedded.get("url") or "") or (f"https://x.com/{handle or 'i'}/status/{eid}" if eid else fallback_url)
    art = embedded.get("article") if isinstance(embedded.get("article"), dict) else None
    snippet = ""
    if art and art.get("title"):
        snippet = str(art.get("title") or "").strip()
        preview = str(art.get("preview_text") or "").strip()
        if preview:
            snippet = f"{snippet}\n{preview}"
    else:
        snippet = str(embedded.get("text") or "").strip()
    if len(snippet) > 220:
        snippet = snippet[:220].rstrip() + "..."
    parts = ['<div class="x-embed-card" translate="no">']
    parts.append(f'<div class="x-embed-author">{html.escape(author_line)}</div>')
    if snippet:
        parts.append(f'<div class="x-embed-body">{html.escape(snippet)}</div>')
    parts.append(f'<div class="x-embed-link"><a href="{html.escape(link, quote=True)}">{html.escape(link)}</a></div>')
    parts.append("</div>")
    return "".join(parts)


def _render_atomic(block: dict, entity_map: dict[str, dict], media_by_id: dict[str, dict],
                   embeds: dict[str, dict], source_url: str) -> str:
    out: list[str] = []
    for er in block.get("entityRanges") or []:
        if not isinstance(er, dict):
            continue
        ent = entity_map.get(str(er.get("key")))
        if not ent:
            continue
        etype = str(ent.get("type") or "").upper()
        edata = ent.get("data") or {}
        if etype == "DIVIDER":
            out.append("<hr>")
        elif etype == "MEDIA":
            caption = str(edata.get("caption") or "").strip()
            items = edata.get("mediaItems") or []
            if not items and edata.get("mediaId"):
                items = [{"mediaId": edata["mediaId"]}]
            for item in items:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("mediaId") or item.get("media_id") or "")
                media = media_by_id.get(mid)
                if not media:
                    continue
                img_url, is_video = _media_image_url(media)
                safe_img = _safe_http_url(img_url)
                if not safe_img:
                    continue
                fig = [f'<figure><img src="{html.escape(safe_img, quote=True)}" alt="{html.escape(caption, quote=True)}">']
                if caption:
                    fig.append(f"<figcaption>{html.escape(caption)}</figcaption>")
                elif is_video:
                    fig.append(f'<figcaption translate="no"><a href="{html.escape(source_url, quote=True)}">{html.escape(tr("在 X 查看视频或动图"))}</a></figcaption>')
                fig.append("</figure>")
                out.append("".join(fig))
        elif etype in ("MARKDOWN", "CODE", "CODE_BLOCK"):
            raw = str(edata.get("markdown") or edata.get("code") or edata.get("text") or "")
            if raw.strip():
                m = _FENCED_CODE_RE.match(raw)
                code = m.group(1) if m else raw
                out.append(f"<pre><code>{html.escape(code)}</code></pre>")
        elif etype == "TWEET":
            tid = str(edata.get("tweetId") or edata.get("id") or "").strip()
            if tid:
                out.append(_render_embed_card(tid, embeds.get(tid)))
    return "".join(out)


def _render_header(title: str, author_name: str, handle: str, avatar_url: str, date_str: str, source_url: str) -> str:
    parts = ['<header class="x-article-head">']
    parts.append(f'<h1 class="x-title">{html.escape(title)}</h1>')
    parts.append('<div class="x-header" translate="no">')
    safe_avatar = _safe_http_url(avatar_url)
    if safe_avatar:
        parts.append(f'<img class="x-avatar" src="{html.escape(safe_avatar, quote=True)}" alt="" width="40" height="40">')
    parts.append('<div class="x-author-meta">')
    if author_name:
        parts.append(f'<span class="x-author-name">{html.escape(author_name)}</span>')
    if handle:
        profile_url = f"https://x.com/{handle}"
        parts.append(f'<a href="{html.escape(profile_url, quote=True)}">@{html.escape(handle)}</a>')
    if date_str:
        parts.append(f"<span>{html.escape(date_str)}</span>")
    parts.append(f'<a href="{html.escape(source_url, quote=True)}">{html.escape(tr("X 原文"))}</a>')
    parts.append("</div></div></header>")
    return "".join(parts)


def _is_implicit_heading(text: str, block: dict) -> bool:
    if str(block.get("type") or "unstyled") != "unstyled":
        return False
    if block.get("entityRanges") or "\n" in text:
        return False
    stripped = text.strip()
    if not (3 <= len(stripped) <= 48):
        return False
    if stripped.endswith(("。", "；", ";", "，", ",")):
        return False
    return bool(_IMPLICIT_HEADING_RE.match(stripped))


def _block_has_divider(block: dict, entity_map: dict[str, dict]) -> bool:
    for er in block.get("entityRanges") or []:
        if not isinstance(er, dict):
            continue
        ent = entity_map.get(str(er.get("key")))
        if ent and str(ent.get("type") or "").upper() == "DIVIDER":
            return True
    return False


def _ordered_list_continues(blocks: list[dict], start_idx: int, entity_map: dict[str, dict]) -> bool:
    for nxt in blocks[start_idx + 1 : start_idx + 4]:
        ntype = str(nxt.get("type") or "unstyled")
        ntext = str(nxt.get("text") or "")
        if ntype == "ordered-list-item":
            return True
        if ntype in ("unordered-list-item", "header-one", "header-two", "header-three", "header-four", "header-five", "header-six"):
            return False
        if ntype == "atomic" and _block_has_divider(nxt, entity_map):
            return False
        if _is_implicit_heading(ntext, nxt):
            return False
    return False


def _article_body_parts(tweet: dict, article: dict, source_url: str, embeds: dict[str, dict]) -> tuple[str, str, list[str]]:
    content = article.get("content") or {}
    blocks = [b for b in (content.get("blocks") or []) if isinstance(b, dict)]
    entity_map = _normalize_entity_map(content.get("entityMap"))
    media_by_id = _index_media_entities(article)

    author = tweet.get("author") or {}
    author_fallback = (author.get("name") or "").strip() or (f"@{author.get('screen_name')}" if author.get("screen_name") else "X")
    title = str(article.get("title") or "").strip()
    if not title:
        for b in blocks:
            candidate = str(b.get("text") or "").strip()
            if candidate:
                title = candidate[:80]
                break
    if not title:
        title = f"{author_fallback} - X Article"

    cover_url, _ = _media_image_url(article.get("cover_media") or {})
    cover_url = _safe_http_url(cover_url)

    body: list[str] = []
    if cover_url:
        body.append(f'<figure class="x-cover"><img src="{html.escape(cover_url, quote=True)}" alt=""></figure>')

    lead_raw = _TRAILING_TCO_RE.sub("", _ARTICLE_LINK_RE.sub("", str(tweet.get("text") or ""))).strip()
    if lead_raw and lead_raw != title:
        lead_lines = [line.strip() for line in lead_raw.splitlines() if line.strip()]
        if lead_lines:
            lead_html = "".join(f"<p>{_autolink_text(line)}</p>" for line in lead_lines)
            body.append(f'<blockquote class="x-lead">{lead_html}</blockquote>')

    open_list: str | None = None
    code_lines: list[str] = []
    ol_next = 1
    ol_gap = 0

    def flush_list():
        nonlocal open_list
        if open_list:
            body.append(f"</{open_list}>")
            open_list = None

    def flush_code():
        nonlocal code_lines
        if code_lines:
            body.append(f"<pre><code>{html.escape(chr(10).join(code_lines))}</code></pre>")
            code_lines = []

    for idx, block in enumerate(blocks):
        btype = str(block.get("type") or "unstyled")
        text = str(block.get("text") or "")
        if idx == 0 and text.strip() == title:
            continue

        if btype == "unordered-list-item":
            flush_code()
            ol_next = 1
            ol_gap = 0
            if open_list != "ul":
                flush_list()
                body.append("<ul>")
                open_list = "ul"
            body.append(f"<li>{_render_inline(text, block, entity_map)}</li>")
            continue

        if btype == "ordered-list-item":
            flush_code()
            if open_list != "ol":
                flush_list()
                body.append(f'<ol start="{ol_next}">' if ol_next > 1 else "<ol>")
                open_list = "ol"
            body.append(f"<li>{_render_inline(text, block, entity_map)}</li>")
            ol_next += 1
            ol_gap = 0
            continue

        if btype == "code-block":
            flush_list()
            code_lines.append(text)
            continue

        flush_list()
        flush_code()

        if btype == "atomic":
            if _block_has_divider(block, entity_map):
                ol_next = 1
                ol_gap = 0
            rendered = _render_atomic(block, entity_map, media_by_id, embeds, source_url)
            if rendered:
                body.append(rendered)
        elif btype == "header-one":
            ol_next = 1
            ol_gap = 0
            if text.strip():
                body.append(f"<h2>{_render_inline(text, block, entity_map)}</h2>")
        elif btype == "header-two":
            ol_next = 1
            ol_gap = 0
            if text.strip():
                body.append(f"<h3>{_render_inline(text, block, entity_map)}</h3>")
        elif btype in ("header-three", "header-four", "header-five", "header-six"):
            ol_next = 1
            ol_gap = 0
            if text.strip():
                body.append(f"<h4>{_render_inline(text, block, entity_map)}</h4>")
        elif _is_implicit_heading(text, block):
            ol_next = 1
            ol_gap = 0
            body.append(f"<h2>{_render_inline(text, block, entity_map)}</h2>")
        elif btype == "blockquote":
            if text.strip():
                if ol_next > 1:
                    ol_gap += 1
                    if ol_gap > 3:
                        ol_next = 1
                        ol_gap = 0
                body.append(f"<blockquote><p>{_render_inline(text, block, entity_map)}</p></blockquote>")
        else:
            if text.strip():
                if ol_next > 1:
                    ol_gap += 1
                    if _ordered_list_continues(blocks, idx, entity_map):
                        body.append(f'<p class="x-list-note">{_render_inline(text, block, entity_map)}</p>')
                        continue
                    if ol_gap > 3:
                        ol_next = 1
                        ol_gap = 0
                body.append(f"<p>{_render_inline(text, block, entity_map)}</p>")

    flush_list()
    flush_code()
    return title, cover_url, body


def _post_body_parts(tweet: dict, source_url: str) -> tuple[str, str, list[str]]:
    body_text = str(tweet.get("text") or "").strip()
    media = tweet.get("media") if isinstance(tweet.get("media"), dict) else {}
    photos = [p for p in (media.get("photos") or []) if isinstance(p, dict) and _safe_http_url(p.get("url") or "")]
    videos = [v for v in (media.get("videos") or []) if isinstance(v, dict) and _safe_http_url(v.get("thumbnail_url") or "")]
    quote = tweet.get("quote") if isinstance(tweet.get("quote"), dict) else None

    if not body_text and not photos and not videos and not quote:
        raise ValueError(tr("该 X 推文没有可导入的正文内容。"))

    author = tweet.get("author") or {}
    author_label = (author.get("name") or "").strip() or (f"@{author.get('screen_name')}" if author.get("screen_name") else "X")
    first_line = next((line.strip() for line in body_text.splitlines() if line.strip()), "")
    snippet = " ".join(first_line.split()) if first_line else tr("图片推文")
    if len(snippet) > 64:
        snippet = snippet[:64].rstrip() + "..."
    title = f"{author_label} - {snippet}"

    og_image = ""
    if photos:
        og_image = _safe_http_url(photos[0].get("url") or "")
    elif videos:
        og_image = _safe_http_url(videos[0].get("thumbnail_url") or "")

    body: list[str] = []
    if body_text:
        paras = [line.strip() for line in body_text.splitlines() if line.strip()]
        for para in paras:
            body.append(f"<p>{_autolink_text(para)}</p>")

    for photo in photos:
        url = _safe_http_url(photo.get("url") or "")
        alt = str(photo.get("altText") or "").strip()
        fig = [f'<figure><img src="{html.escape(url, quote=True)}" alt="{html.escape(alt, quote=True)}">']
        if alt:
            fig.append(f"<figcaption>{html.escape(alt)}</figcaption>")
        fig.append("</figure>")
        body.append("".join(fig))

    for video in videos:
        thumb = _safe_http_url(video.get("thumbnail_url") or "")
        body.append(
            f'<figure><img src="{html.escape(thumb, quote=True)}" alt="">'
            f'<figcaption translate="no"><a href="{html.escape(source_url, quote=True)}">{html.escape(tr("在 X 查看视频或动图"))}</a></figcaption>'
            "</figure>"
        )

    if quote:
        qid = str(quote.get("id") or "").strip()
        body.append(_render_embed_card(qid, quote))

    return title, og_image, body


def build_html(tweet: dict, source_url: str, *, embeds: dict[str, dict] | None = None) -> str:
    embeds = embeds or {}
    author = tweet.get("author") or {}
    name = (author.get("name") or "").strip()
    handle = (author.get("screen_name") or "").strip()
    author_meta = f"{name} (@{handle})" if name and handle and name != handle else (name or (f"@{handle}" if handle else "X"))
    avatar_url = (author.get("avatar_url") or "").strip()

    article = tweet.get("article") if isinstance(tweet.get("article"), dict) else None
    has_article = bool(article and isinstance((article.get("content") or {}).get("blocks"), list) and (article.get("content") or {}).get("blocks"))
    date_str = _iso_date(tweet, article if has_article else None)

    if has_article:
        title, og_image, body_parts = _article_body_parts(tweet, article, source_url, embeds)
    else:
        title, og_image, body_parts = _post_body_parts(tweet, source_url)

    head = [
        '<meta charset="utf-8">',
        f"<title>{html.escape(title)}</title>",
        f'<meta property="og:title" content="{html.escape(title, quote=True)}">',
        f'<meta name="author" content="{html.escape(author_meta, quote=True)}">',
    ]
    if date_str:
        head.append(f'<meta property="article:published_time" content="{html.escape(date_str, quote=True)}">')
    if og_image:
        head.append(f'<meta property="og:image" content="{html.escape(og_image, quote=True)}">')
    head.append(f"<style>{_PAGE_CSS}</style>")

    header_html = _render_header(title, name, handle, avatar_url, date_str, source_url)
    return (
        "<!doctype html><html><head>"
        + "".join(head)
        + '</head><body><article class="x-article" data-x-article="1">'
        + header_html
        + "".join(body_parts)
        + "</article></body></html>"
    )


def _fetch_embed_tweets(article: dict, main_id: str, cancel) -> dict[str, dict]:
    content = article.get("content") or {}
    entity_map = _normalize_entity_map(content.get("entityMap"))
    seen: list[str] = []
    for block in content.get("blocks") or []:
        if not isinstance(block, dict) or block.get("type") != "atomic":
            continue
        for er in block.get("entityRanges") or []:
            if not isinstance(er, dict):
                continue
            ent = entity_map.get(str(er.get("key")))
            if not ent or str(ent.get("type") or "").upper() != "TWEET":
                continue
            tid = str((ent.get("data") or {}).get("tweetId") or (ent.get("data") or {}).get("id") or "").strip()
            if tid and tid.isdigit() and tid != main_id and tid not in seen:
                seen.append(tid)
                if len(seen) >= MAX_EMBED_TWEETS:
                    break
        if len(seen) >= MAX_EMBED_TWEETS:
            break

    embeds: dict[str, dict] = {}
    for tid in seen:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        try:
            data, _, _ = sources._get(f"https://api.fxtwitter.com/i/status/{tid}", "application/json", 8, 2 * 1024 * 1024)
            payload = json.loads(data.decode("utf-8", "replace"))
            if isinstance(payload, dict) and payload.get("code") == 200 and isinstance(payload.get("tweet"), dict):
                embeds[tid] = payload["tweet"]
        except (sources.SourceError, ValueError, OSError):
            continue
    return embeds


def fetch(url: str, *, progress=None, cancel=None) -> tuple[str, dict, list[dict]]:
    parsed = parse_url(url)
    if parsed is None:
        raise ValueError("Not an X URL")
    kind, user, item_id = parsed
    if kind == "article_only":
        raise ValueError(tr("请粘贴带用户名的 X 文章或推文链接（含 /用户名/article/ 或 /status/ 编号），暂不支持单独的 /i/article/ 内部链接。"))
    if kind != "status":
        raise ValueError(tr("暂只支持导入单条 X 推文或文章链接（形如 https://x.com/用户名/article/编号 或 https://x.com/用户名/status/编号）。"))
    if cancel is not None and cancel.is_set():
        raise CancelledError()
    if progress:
        progress("fetch", 0, 0, tr("正在获取 X 文章内容"))

    api_url = f"https://api.fxtwitter.com/{user or 'i'}/status/{item_id}"
    try:
        data, _, _ = sources._get(api_url, "application/json", 30, 5 * 1024 * 1024)
        payload = json.loads(data.decode("utf-8", "replace"))
    except CancelledError:
        raise
    except (sources.SourceError, ValueError, OSError) as exc:
        raise sources.SourceError(tr("无法获取该 X 推文或文章（可能已删除、受保护或网络受限）")) from exc

    if not isinstance(payload, dict) or payload.get("code") != 200 or not isinstance(payload.get("tweet"), dict):
        raise sources.SourceError(tr("无法获取该 X 推文或文章（可能已删除、受保护或网络受限）"))

    tweet = payload["tweet"]
    author = tweet.get("author") or {}
    screen_name = str(author.get("screen_name") or user or "i").strip()
    tid = str(tweet.get("id") or item_id).strip()
    source_url = f"https://x.com/{screen_name}/status/{tid}"

    embeds: dict[str, dict] = {}
    article = tweet.get("article")
    if isinstance(article, dict) and isinstance((article.get("content") or {}).get("blocks"), list):
        embeds = _fetch_embed_tweets(article, tid, cancel)

    raw_html = build_html(tweet, source_url, embeds=embeds)
    assets = snapshot.Assets(progress=progress, cancel=cancel) if (progress is not None or cancel is not None) else None
    frozen_html, meta, blocks = snapshot.freeze(BeautifulSoup(raw_html, "html.parser"), source_url, assets=assets, min_text=1)
    if len(meta.get("date", "")) >= 4 and meta["date"][:4].isdigit():
        meta["year"] = meta["date"][:4]
    return frozen_html, meta, blocks
