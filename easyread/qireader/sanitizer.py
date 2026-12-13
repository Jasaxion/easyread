"""RSS HTML sanitization and EasyRead editorial snapshot wrapper for QiReader articles."""
from __future__ import annotations

import datetime
import html as html_lib
import ipaddress
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, Tag

_BLOCKED_HOSTS = {"localhost", "easyread", "terminal", "gateway", "host.docker.internal"}
_DROP_TAGS = (
    "script", "noscript", "style", "link", "meta", "base", "iframe", "frame",
    "frameset", "object", "embed", "form", "input", "button", "textarea",
    "select", "template", "applet",
)
_SAFE_ATTRS = {
    "href", "src", "alt", "title", "colspan", "rowspan", "controls", "poster",
    "preload", "start", "type", "open", "width", "height", "lang", "dir",
}
_LAZY_IMAGE_ATTRS = ("data-src", "data-original", "data-actualsrc", "data-lazy-src", "data-url")
_DATA_IMAGE_RE = re.compile(r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+$", re.I)
_PLACEHOLDER_SRC_RE = re.compile(r"^(?:data:image/(?:gif|svg\+xml)|about:blank|javascript:)", re.I)

_SAVED_ARTICLE_CSS = """
:root {
  color-scheme: light dark;
  --qr-bg: #f6f3ec;
  --qr-surface: #fbf9f4;
  --qr-ink: #1e2124;
  --qr-ink-2: #52575c;
  --qr-ink-3: #83888d;
  --qr-rule: #dedad0;
  --qr-accent: #2d6173;
  --qr-code-bg: #f0ece3;
  --qr-code-ink: #1e2124;
}
:root[data-easyread-theme="dark"], html[data-theme="dark"] {
  color-scheme: dark;
  --qr-bg: #1a1917;
  --qr-surface: #23221f;
  --qr-ink: #ddd7cb;
  --qr-ink-2: #b2aa9c;
  --qr-ink-3: #7d766b;
  --qr-rule: #33312d;
  --qr-accent: #86b8c9;
  --qr-code-bg: #121110;
  --qr-code-ink: #ddd7cb;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-easyread-theme="light"]):not([data-theme="light"]) {
    color-scheme: dark;
    --qr-bg: #1a1917;
    --qr-surface: #23221f;
    --qr-ink: #ddd7cb;
    --qr-ink-2: #b2aa9c;
    --qr-ink-3: #7d766b;
    --qr-rule: #33312d;
    --qr-accent: #86b8c9;
    --qr-code-bg: #121110;
    --qr-code-ink: #ddd7cb;
  }
}
html {
  background: var(--er-web-bg, var(--qr-bg));
}
body {
  max-width: var(--er-measure, 42em);
  margin: 0 auto;
  padding: 36px 24px 80px;
  color: var(--er-web-ink, var(--qr-ink));
  background: var(--er-web-bg, var(--qr-bg));
  font-family: var(--er-font, var(--er-web-font, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", "Microsoft YaHei", sans-serif));
  font-size: calc(var(--er-fs, 17px) * var(--web-font-scale, 1));
  line-height: var(--er-lh, var(--er-web-line-height, 1.8));
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
.qr-saved-header {
  margin-bottom: 24px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--qr-rule);
}
.qr-saved-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  font-size: 0.82em;
  color: var(--qr-ink-2);
  margin-bottom: 10px;
}
.qr-saved-feed {
  font-weight: 600;
  color: var(--qr-accent);
}
.qr-saved-header h1 {
  font-size: 1.58em;
  line-height: 1.32;
  font-weight: 700;
  margin: 0;
  color: var(--er-web-ink, var(--qr-ink));
}
.qr-saved-body h1, .qr-saved-body h2, .qr-saved-body h3, .qr-saved-body h4 {
  line-height: 1.38;
  margin: 1.45em 0 0.55em;
}
.qr-saved-body p {
  margin: 0 0 1em;
}
.qr-saved-body img {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 18px auto;
  border-radius: 8px;
}
.qr-saved-body figure {
  margin: 20px 0;
}
.qr-saved-body figcaption {
  margin-top: 6px;
  font-size: 0.8em;
  color: var(--qr-ink-3);
  text-align: center;
}
.qr-saved-body blockquote {
  margin: 1.15em 0;
  padding: 0.3em 0 0.3em 1em;
  border-left: 3px solid var(--qr-accent);
  color: var(--qr-ink-2);
}
.qr-saved-body pre {
  margin: 1.15em 0;
  padding: 14px 16px;
  background: var(--qr-code-bg);
  color: var(--qr-code-ink);
  border-radius: 8px;
  overflow-x: auto;
  font-size: 0.84em;
  line-height: 1.58;
}
.qr-saved-body code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.9em;
  background: var(--qr-code-bg);
  padding: 2px 5px;
  border-radius: 4px;
}
.qr-saved-body pre code {
  background: none;
  padding: 0;
}
.qr-saved-body table {
  border-collapse: collapse;
  width: 100%;
  margin: 1.2em 0;
  font-size: 0.88em;
}
.qr-saved-body th, .qr-saved-body td {
  border: 1px solid var(--qr-rule);
  padding: 8px 10px;
  text-align: left;
}
.qr-saved-body a {
  color: var(--qr-accent);
  text-decoration: none;
}
.qr-saved-body a:hover {
  text-decoration: underline;
}
@media (max-width: 640px) {
  body {
    padding: 22px 16px 64px;
  }
}
""".strip()


def is_public_http_url(url: str) -> bool:
    """Reject non-HTTP(S), loopback, private IP, and internal container hosts."""
    if not isinstance(url, str):
        return False
    raw = url.strip()
    if not raw or any(ord(c) < 32 for c in raw):
        return False
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith((".local", ".localhost", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Domain name must contain a dot (blocks bare single-label Docker service names).
        return "." in host
    return ip.is_global


def _safe_url(raw: str, base_url: str, *, allow_anchor: bool = False, allow_data_image: bool = False) -> str:
    cleaned = re.sub(r"[\x00-\x20]", "", str(raw or "")).strip()
    cleaned = re.sub(r"^https?:(https?://)", r"\1", cleaned, flags=re.I)
    if not cleaned:
        return ""
    if allow_anchor and cleaned.startswith("#"):
        return cleaned
    if allow_data_image and _DATA_IMAGE_RE.match(cleaned):
        return cleaned
    target = urljoin(base_url, cleaned) if base_url else cleaned
    try:
        parsed = urlsplit(target)
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    if scheme in ("http", "https"):
        return target if parsed.hostname else ""
    if allow_anchor and scheme in ("mailto", "tel"):
        return target
    return ""


def _is_tracking_pixel(tag: Tag) -> bool:
    if tag.name != "img":
        return False
    w = str(tag.get("width", "")).strip().removesuffix("px")
    h = str(tag.get("height", "")).strip().removesuffix("px")
    return w in ("0", "1") and h in ("0", "1")


def sanitize_rss_html(raw_html: str, base_url: str = "") -> str:
    """Clean untrusted RSS or extracted HTML for safe rendering in EasyRead."""
    if not isinstance(raw_html, str) or not raw_html.strip():
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in list(soup.find_all(_DROP_TAGS)):
        tag.decompose()

    for tag in list(soup.find_all(True)):
        if tag.parent is None:
            continue
        if _is_tracking_pixel(tag):
            tag.decompose()
            continue

        if tag.name == "img":
            src = str(tag.get("src") or "").strip()
            if not src or _PLACEHOLDER_SRC_RE.match(src):
                for lazy in _LAZY_IMAGE_ATTRS:
                    cand = str(tag.get(lazy) or "").strip()
                    if cand and not _PLACEHOLDER_SRC_RE.match(cand):
                        src = cand
                        break
            resolved = _safe_url(src, base_url, allow_data_image=True)
            if not resolved:
                tag.decompose()
                continue
            tag["src"] = resolved

        keep: dict[str, str] = {}
        for attr, val in list(tag.attrs.items()):
            key = attr.lower()
            if key.startswith("on") or key not in _SAFE_ATTRS:
                continue
            text = " ".join(val) if isinstance(val, list) else str(val or "")
            if key == "href":
                safe = _safe_url(text, base_url, allow_anchor=True)
                if safe:
                    keep["href"] = safe
            elif key == "src":
                safe = _safe_url(text, base_url, allow_data_image=(tag.name == "img"))
                if safe:
                    keep["src"] = safe
            elif key == "poster":
                safe = _safe_url(text, base_url, allow_data_image=True)
                if safe:
                    keep["poster"] = safe
            elif key in ("colspan", "rowspan"):
                if text.isdigit() and 1 <= int(text) <= 100:
                    keep[key] = text
            elif key in ("width", "height"):
                cleaned_dim = text.strip().removesuffix("px")
                if cleaned_dim.isdigit() and 2 <= int(cleaned_dim) <= 8000:
                    keep[key] = cleaned_dim
            else:
                keep[key] = text

        tag.attrs = keep
        if tag.name == "a" and tag.get("href") and not tag["href"].startswith("#"):
            tag["target"] = "_blank"
            tag["rel"] = "noopener noreferrer"
        elif tag.name == "img":
            tag["loading"] = "lazy"
            tag["decoding"] = "async"
            tag["referrerpolicy"] = "no-referrer"
        elif tag.name in ("audio", "video"):
            tag["controls"] = ""
            tag["preload"] = "metadata"

    body = soup.body if soup.body else soup
    return "".join(str(child) for child in body.contents).strip()


def format_published_date(raw) -> str:
    """Normalize QiReader publishedAt (ISO string or epoch ms/s) into YYYY-MM-DD."""
    if raw is None or raw == "":
        return ""
    if isinstance(raw, (int, float)):
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return ""
    text = str(raw).strip()
    if text.isdigit():
        return format_published_date(int(text))
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else ""


_BLOCK_TAGS = {
    "p", "div", "section", "article", "header", "footer", "aside", "nav", "main",
    "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "dl", "dt", "dd",
    "blockquote", "pre", "table", "thead", "tbody", "tfoot", "tr", "figure", "hr",
}


def _promote_br_paragraphs(body_html: str) -> str:
    """Convert bare text/inline runs split by <br> into <p> blocks so snapshot.freeze segments cleanly."""
    if not body_html or "<br" not in body_html.lower():
        return body_html
    soup = BeautifulSoup(f"<div id='__qr_root'>{body_html}</div>", "html.parser")
    root = soup.find(id="__qr_root")
    if root is None or root.find("p"):
        return body_html

    def wrap_container(container: Tag):
        children = list(container.contents)
        if not any(isinstance(c, Tag) and c.name == "br" for c in children):
            return
        new_nodes = []
        buf = []

        def flush():
            while buf and isinstance(buf[0], str) and not buf[0].strip():
                buf.pop(0)
            while buf and isinstance(buf[-1], str) and not buf[-1].strip():
                buf.pop()
            if not buf:
                return
            p = soup.new_tag("p")
            for item in buf:
                p.append(item)
            new_nodes.append(p)
            buf.clear()

        for child in children:
            if isinstance(child, Tag) and child.name == "br":
                flush()
                continue
            if isinstance(child, Tag) and child.name in _BLOCK_TAGS:
                flush()
                new_nodes.append(child)
                continue
            buf.append(child)
        flush()
        container.clear()
        for node in new_nodes:
            container.append(node)

    wrap_container(root)
    for div in list(root.find_all("div")):
        if not div.find("p"):
            wrap_container(div)
    return "".join(str(c) for c in root.contents).strip()


def build_library_html(entry: dict, content_html: str) -> str:
    """Wrap a QiReader RSS entry into an editorial HTML5 document ready for snapshot.freeze."""
    title = str(entry.get("title") or "").strip() or "Untitled RSS Article"
    url = str(entry.get("url") or "").strip()
    author = str(entry.get("author") or "").strip()
    feed_title = str(entry.get("feedTitle") or "").strip()
    published_iso = format_published_date(entry.get("publishedAt") or entry.get("timestamp"))
    summary = str(entry.get("summary") or "").strip()

    body_html = _promote_br_paragraphs(sanitize_rss_html(content_html, base_url=url))
    if not body_html:
        body_html = f"<p>{html_lib.escape(summary or title)}</p>"

    meta_parts = []
    if feed_title:
        meta_parts.append(f'<span class="qr-saved-feed">{html_lib.escape(feed_title)}</span>')
    if author:
        meta_parts.append(f"<span>{html_lib.escape(author)}</span>")
    if published_iso:
        meta_parts.append(f"<time datetime=\"{html_lib.escape(published_iso)}\">{html_lib.escape(published_iso)}</time>")
    if url and is_public_http_url(url):
        meta_parts.append(
            f'<a href="{html_lib.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{html_lib.escape(urlsplit(url).hostname or url)}</a>'
        )
    meta_html = f'<div class="qr-saved-meta" translate="no">{"".join(meta_parts)}</div>' if meta_parts else ""

    head_meta = [
        f"<title>{html_lib.escape(title)}</title>",
        f'<meta property="og:title" content="{html_lib.escape(title, quote=True)}">',
    ]
    if author:
        head_meta.append(f'<meta name="author" content="{html_lib.escape(author, quote=True)}">')
    if published_iso:
        head_meta.append(f'<meta property="article:published_time" content="{html_lib.escape(published_iso, quote=True)}">')

    return (
        "<!doctype html>\n"
        "<html lang=\"zh-CN\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        + "\n".join(head_meta)
        + f"\n<style>\n{_SAVED_ARTICLE_CSS}\n</style>\n"
        "</head>\n"
        "<body>\n"
        "<article data-qireader-article=\"1\">\n"
        f"<header class=\"qr-saved-header\">{meta_html}<h1>{html_lib.escape(title)}</h1></header>\n"
        f"<div class=\"qr-saved-body\">\n{body_html}\n</div>\n"
        "</article>\n"
        "</body>\n"
        "</html>\n"
    )
