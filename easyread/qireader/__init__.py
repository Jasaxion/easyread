"""QiReader (qireader.com.cn) beta integration: transient RSS reading + optional library archiving."""
from .client import ALLOWED_HOSTS, DEFAULT_API_VERSION, DEFAULT_HOST, QiReaderClient, QiReaderError
from .sanitizer import build_library_html, is_public_http_url, sanitize_rss_html

__all__ = [
    "ALLOWED_HOSTS",
    "DEFAULT_API_VERSION",
    "DEFAULT_HOST",
    "QiReaderClient",
    "QiReaderError",
    "build_library_html",
    "is_public_http_url",
    "sanitize_rss_html",
]
