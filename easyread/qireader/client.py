"""QiReader REST API client with persistent cookie session and zero-disk-bloat streaming."""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import http.cookiejar
import io
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode, urlsplit

try:
    import requests as _requests
    from requests.adapters import HTTPAdapter as _HTTPAdapter
except ImportError:  # pragma: no cover - optional fallback in minimal stdlib envs
    _requests = None
    _HTTPAdapter = None

from ..app import config
from ..app.i18n import tr
from ..app.log import log
from ..server.http import SafeProxyHandler, SafeRedirectHandler, _context
from ..weblog import snapshot
from .sanitizer import is_public_http_url, sanitize_rss_html

ALLOWED_HOSTS = ("https://www.qireader.com.cn", "https://www.qireader.com")
DEFAULT_HOST = "https://www.qireader.com.cn"
DEFAULT_API_VERSION = "21.0.0"
STREAM_ID_RE = re.compile(r"^(category|subscription|feed|tag)-[A-Za-z0-9_!.-]+$")
_API_VER_RE = re.compile(r"""["']x-api-version["']\s*:\s*["'](\d+\.\d+\.\d+)["']""", re.I)
_INDEX_ASSET_RE = re.compile(r"""["'](/assets/index-[^"']+\.js)["']""")
_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
MAX_CONTENT_CACHE = 1000
META_CACHE_TTL = 120.0
COUNTS_CACHE_TTL = 15.0


class QiReaderError(Exception):
    def __init__(self, message: str, status: int = 400, *, auth_required: bool = False):
        super().__init__(message)
        self.status = status
        self.auth_required = auth_required


def normalize_host(host: str | None) -> str:
    value = (host or "").strip().rstrip("/")
    if not value:
        return DEFAULT_HOST
    if value not in ALLOWED_HOSTS:
        raise ValueError(tr("仅支持官方 QiReader 服务地址（qireader.com.cn 或 qireader.com）"))
    return value


def _cookie_to_dict(c: http.cookiejar.Cookie) -> dict:
    return {
        "version": c.version,
        "name": c.name,
        "value": c.value,
        "port": c.port,
        "domain": c.domain,
        "domain_specified": c.domain_specified,
        "domain_initial_dot": c.domain_initial_dot,
        "path": c.path,
        "path_specified": c.path_specified,
        "secure": c.secure,
        "expires": c.expires,
        "discard": c.discard,
        "comment": c.comment,
        "comment_url": c.comment_url,
        "rfc2109": c.rfc2109,
    }


def _dict_to_cookie(d: dict) -> http.cookiejar.Cookie:
    return http.cookiejar.Cookie(
        version=int(d.get("version", 0)),
        name=str(d["name"]),
        value=str(d.get("value", "")),
        port=d.get("port"),
        port_specified=bool(d.get("port")),
        domain=str(d.get("domain", "")),
        domain_specified=bool(d.get("domain_specified", bool(d.get("domain")))),
        domain_initial_dot=bool(d.get("domain_initial_dot", str(d.get("domain", "")).startswith("."))),
        path=str(d.get("path", "/")),
        path_specified=bool(d.get("path_specified", True)),
        secure=bool(d.get("secure", True)),
        expires=d.get("expires"),
        discard=bool(d.get("discard", False)),
        comment=d.get("comment"),
        comment_url=d.get("comment_url"),
        rest={},
        rfc2109=bool(d.get("rfc2109", False)),
    )


def _normalize_user(raw) -> dict | None:
    if isinstance(raw, dict) and isinstance(raw.get("result"), dict):
        raw = raw["result"]
    if not isinstance(raw, dict):
        return None
    if not any(raw.get(k) for k in ("id", "email", "displayName", "name", "username", "nickname")):
        return None
    return {
        "id": str(raw.get("id") or ""),
        "email": str(raw.get("email") or ""),
        "name": str(raw.get("displayName") or raw.get("name") or raw.get("nickname") or raw.get("username") or raw.get("email") or ""),
        "plan": str(raw.get("plan") if raw.get("plan") is not None else (raw.get("tier") or "")),
    }


def _parse_unread_counts(raw) -> dict[str, int]:
    out: dict[str, int] = {}
    if isinstance(raw, dict):
        items = raw.get("unreadCounts")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    sid = str(item.get("subscriptionId") or item.get("id") or "")
                    if sid:
                        out[sid] = max(0, int(item.get("count") or 0))
            return out
        for k, v in raw.items():
            if isinstance(v, (int, float)):
                out[str(k)] = max(0, int(v))
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                sid = str(item.get("subscriptionId") or item.get("id") or "")
                if sid:
                    out[sid] = max(0, int(item.get("count") or 0))
    return out


def _extract_entry_html(resp, entry_id: str) -> str:
    if isinstance(resp, list):
        for item in resp:
            if isinstance(item, dict) and str(item.get("id") or "") == str(entry_id):
                return str(item.get("content") or item.get("html") or "")
        if resp and isinstance(resp[0], dict):
            return str(resp[0].get("content") or resp[0].get("html") or "")
    elif isinstance(resp, dict):
        if isinstance(resp.get("contents"), list):
            return _extract_entry_html(resp["contents"], entry_id)
        if str(entry_id) in resp and isinstance(resp[str(entry_id)], str):
            return resp[str(entry_id)]
        if isinstance(resp.get("content"), str):
            return resp["content"]
    return ""


class QiReaderClient:
    """Thread-safe QiReader API client with persistent cookie storage and bounded RAM cache."""

    def __init__(self, session_path: Path):
        self.session_path = Path(session_path)
        self._lock = threading.RLock()
        self.host = DEFAULT_HOST
        self.api_version = DEFAULT_API_VERSION
        self.user: dict | None = None
        self.default_stream_id: str = ""
        self.jar = _requests.cookies.RequestsCookieJar() if _requests is not None else http.cookiejar.CookieJar()
        self._content_cache: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._meta_cache: tuple[float, object, object] | None = None
        self._counts_cache: tuple[float, dict[str, int]] | None = None
        self._http = self._make_session(trust_env=True)
        self._http_direct = self._make_session(trust_env=False)
        self._load_session()

    def _make_session(self, *, trust_env: bool):
        if _requests is None:
            return None
        sess = _requests.Session()
        sess.trust_env = trust_env
        sess.cookies = self.jar
        adapter = _HTTPAdapter(pool_connections=8, pool_maxsize=16)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        return sess

    def _opener(self):
        ctx = _context(os.environ.get("SSL_CERT_FILE"), os.environ.get("SSL_CERT_DIR"))
        return urllib.request.build_opener(
            SafeProxyHandler(),
            SafeRedirectHandler(),
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(self.jar),
        )

    def _has_cookies(self) -> bool:
        return any(True for _ in self.jar)

    def _load_session(self):
        with self._lock:
            if not self.session_path.is_file():
                return
            try:
                data = json.loads(self.session_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    return
                host = data.get("host")
                if host in ALLOWED_HOSTS:
                    self.host = host
                ver = str(data.get("api_version") or "").strip()
                if re.fullmatch(r"\d+\.\d+\.\d+", ver):
                    self.api_version = ver
                self.user = _normalize_user(data.get("user"))
                saved_stream = str(data.get("default_stream_id") or "").strip()
                self.default_stream_id = saved_stream if STREAM_ID_RE.match(saved_stream) else ""
                self.jar.clear()
                for raw_c in data.get("cookies") or []:
                    if isinstance(raw_c, dict) and raw_c.get("name"):
                        try:
                            self.jar.set_cookie(_dict_to_cookie(raw_c))
                        except (KeyError, ValueError, TypeError):
                            continue
            except (OSError, json.JSONDecodeError, ValueError):
                log.warning("读取 QiReader 会话文件失败，将忽略旧会话 %s", self.session_path)

    def _save_session(self):
        with self._lock:
            self.session_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "host": self.host,
                "api_version": self.api_version,
                "user": self.user,
                "default_stream_id": self.default_stream_id,
                "cookies": [_cookie_to_dict(c) for c in self.jar],
            }
            tmp = self.session_path.with_name(self.session_path.name + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.session_path)

    def _invalidate_caches(self, *, meta: bool = True, counts: bool = True):
        with self._lock:
            if meta:
                self._meta_cache = None
            if counts:
                self._counts_cache = None

    def _clear_session(self):
        with self._lock:
            self.jar.clear()
            self.user = None
            self.default_stream_id = ""
            self._content_cache.clear()
            self._meta_cache = None
            self._counts_cache = None
            try:
                if self.session_path.exists():
                    self.session_path.unlink()
            except OSError:
                pass

    def _use_direct_cn(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        if not (host.endswith(".qireader.com.cn") or host == "nettools1.oxyry.com"):
            return False
        try:
            sp = config.load().get("system_proxy")
            if isinstance(sp, dict) and sp.get("enabled") is True:
                return False
        except Exception:  # noqa: BLE001
            pass
        return True

    def _fetch_raw(self, url: str, *, method: str = "GET", headers: dict | None = None, data: bytes | None = None, timeout: int = 20) -> tuple[int, bytes, str]:
        if _requests is not None and self._http is not None:
            prefer_direct = self._use_direct_cn(url)
            sessions = (self._http_direct, self._http) if prefer_direct else (self._http,)
            last_err = None
            for sess in sessions:
                try:
                    resp = sess.request(
                        method=method,
                        url=url,
                        headers=headers or {},
                        data=data,
                        timeout=timeout,
                        allow_redirects=True,
                    )
                    if resp.status_code >= 400:
                        raise urllib.error.HTTPError(
                            url,
                            resp.status_code,
                            resp.reason or "",
                            resp.headers,
                            io.BytesIO(resp.content),
                        )
                    return resp.status_code, resp.content, resp.headers.get("Content-Type", "")
                except urllib.error.HTTPError:
                    raise
                except _requests.exceptions.Timeout as err:
                    last_err = err
                    continue
                except _requests.exceptions.RequestException as err:
                    last_err = err
                    continue
            if isinstance(last_err, _requests.exceptions.Timeout):
                raise TimeoutError(str(last_err)) from None
            raise urllib.error.URLError(str(last_err)) from None

        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        opener = self._opener()
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")

    def _refresh_api_version(self) -> bool:
        """Discover the current X-Api-Version from QiReader's web bundle if QiReader upgrades."""
        try:
            _, html_bytes, _ = self._fetch_raw(self.host + "/", headers={"User-Agent": _UA}, timeout=15)
            html = html_bytes.decode("utf-8", "replace")
            m_asset = _INDEX_ASSET_RE.search(html)
            if not m_asset:
                return False
            _, js_bytes, _ = self._fetch_raw(self.host + m_asset.group(1), headers={"User-Agent": _UA}, timeout=20)
            m_ver = _API_VER_RE.search(js_bytes.decode("utf-8", "replace"))
            if not m_ver:
                return False
            new_ver = m_ver.group(1)
            if new_ver and new_ver != self.api_version:
                self.api_version = new_ver
                if self._has_cookies():
                    self._save_session()
                return True
        except Exception:  # noqa: BLE001
            log.warning("自动检测 QiReader API 版本失败", exc_info=True)
        return False

    def _request_json(self, method: str, api_path: str, body=None, *, timeout: int = 20, _retried: bool = False):
        url = self.host + api_path
        headers = {
            "Accept": "application/json",
            "X-Api-Version": self.api_version,
            "User-Agent": _UA,
            "Origin": self.host,
            "Referer": self.host + "/",
        }
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            _, raw, _ = self._fetch_raw(url, method=method, headers=headers, data=payload, timeout=timeout)
        except urllib.error.HTTPError as err:
            err_body = ""
            try:
                err_body = err.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                pass
            if err.code == 403 and "CLIENT_VERSION_UNSUPPORTED" in err_body and not _retried:
                if self._refresh_api_version():
                    return self._request_json(method, api_path, body, timeout=timeout, _retried=True)
            if err.code == 401:
                raise QiReaderError(tr("QiReader 登录已失效，请重新登录"), status=401, auth_required=True) from None
            if err.code == 403:
                raise QiReaderError(tr("QiReader 拒绝了本次请求，请检查账号状态或重新登录"), status=403) from None
            if err.code == 429:
                raise QiReaderError(tr("QiReader 请求过于频繁，请稍后重试"), status=429) from None
            detail = self._extract_error_message(err_body)
            raise QiReaderError(detail or tr("QiReader 请求失败（{code}）", code=err.code), status=min(max(err.code, 400), 502)) from None
        except urllib.error.URLError as err:
            raise QiReaderError(tr("无法连接到 QiReader，请检查网络或代理设置：{reason}", reason=str(err.reason)), status=502) from None
        except TimeoutError:
            raise QiReaderError(tr("连接 QiReader 超时，请稍后重试"), status=504) from None

        if not raw or not raw.strip():
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            return {"raw": raw.decode("utf-8", "replace")}
        if isinstance(parsed, dict) and "result" in parsed:
            return parsed["result"]
        return parsed

    @staticmethod
    def _extract_error_message(body: str) -> str:
        text = (body or "").strip()
        if not text:
            return ""
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                msg = obj.get("detail") or obj.get("message") or obj.get("error") or obj.get("code")
                if isinstance(msg, str) and msg.strip():
                    return msg.strip()
        except json.JSONDecodeError:
            pass
        return text[:200] if len(text) <= 200 else ""

    # ---------- Auth ----------

    def status(self, *, verify: bool = False) -> dict:
        with self._lock:
            if not self._has_cookies():
                return {"connected": False, "host": self.host, "user": None}
            if verify or not self.user:
                try:
                    user = _normalize_user(self._request_json("GET", "/api/session/user"))
                    if user:
                        self.user = user
                        self._save_session()
                    else:
                        self._clear_session()
                        return {"connected": False, "host": self.host, "user": None}
                except QiReaderError as err:
                    if err.auth_required:
                        self._clear_session()
                        return {"connected": False, "host": self.host, "user": None}
                    raise
            return {"connected": True, "host": self.host, "user": self.user}

    def login_password(self, email: str, password: str, host: str | None = None) -> dict:
        email = (email or "").strip()
        password = password or ""
        if not email or not password:
            raise ValueError(tr("请输入 QiReader 邮箱和密码"))
        target_host = normalize_host(host)
        with self._lock:
            self.host = target_host
            self.jar.clear()
            self.user = None
            self.default_stream_id = ""
            self._content_cache.clear()
            self._meta_cache = None
            self._counts_cache = None
            try:
                resp = self._request_json("POST", "/api/session", {"email": email, "password": password})
            except QiReaderError as err:
                if err.status in (400, 401):
                    raise QiReaderError(tr("QiReader 邮箱或密码不正确"), status=401, auth_required=True) from None
                raise
            user = _normalize_user(resp)
            if not user:
                user = _normalize_user(self._request_json("GET", "/api/session/user"))
            if not user or not self._has_cookies():
                self._clear_session()
                raise QiReaderError(tr("QiReader 登录未返回有效会话，请检查账号或密码"), status=401, auth_required=True)
            self.user = user
            self._save_session()
            return {"connected": True, "host": self.host, "user": self.user}

    def login_code(self, code: str, host: str | None = None) -> dict:
        code = (code or "").strip()
        if not code:
            raise ValueError(tr("请输入 QiReader 登录码"))
        target_host = normalize_host(host)
        with self._lock:
            self.host = target_host
            self.jar.clear()
            self.user = None
            self.default_stream_id = ""
            self._content_cache.clear()
            self._meta_cache = None
            self._counts_cache = None
            resp = self._request_json("POST", "/api/session/code", {"code": code})
            user = _normalize_user(resp)
            if not user:
                user = _normalize_user(self._request_json("GET", "/api/session/user"))
            if not user or not self._has_cookies():
                self._clear_session()
                raise QiReaderError(tr("登录码无效或已过期，请重试"), status=401, auth_required=True)
            self.user = user
            self._save_session()
            return {"connected": True, "host": self.host, "user": self.user}

    def login_cookie(self, raw_cookie: str, host: str | None = None) -> dict:
        text = (raw_cookie or "").strip()
        if text.lower().startswith("cookie:"):
            text = text[7:].strip()
        if not text:
            raise ValueError(tr("请粘贴浏览器中的 QiReader Cookie"))
        target_host = normalize_host(host)
        domain = urlsplit(target_host).hostname or "www.qireader.com.cn"
        pairs = []
        for chunk in text.split(";"):
            part = chunk.strip()
            if "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            value = value.strip()
            if name and not any(c.isspace() for c in name):
                pairs.append((name, value))
        if not pairs:
            raise ValueError(tr("未识别到有效的 Cookie 键值对"))
        with self._lock:
            self.host = target_host
            self.jar.clear()
            self.user = None
            self.default_stream_id = ""
            self._content_cache.clear()
            self._meta_cache = None
            self._counts_cache = None
            for name, value in pairs:
                self.jar.set_cookie(_dict_to_cookie({
                    "name": name,
                    "value": value,
                    "domain": domain,
                    "domain_specified": False,
                    "domain_initial_dot": False,
                    "path": "/",
                    "path_specified": True,
                    "secure": True,
                }))
            try:
                user = _normalize_user(self._request_json("GET", "/api/session/user"))
            except QiReaderError:
                self._clear_session()
                raise
            if not user:
                self._clear_session()
                raise QiReaderError(tr("Cookie 无效或已过期，请重新复制"), status=401, auth_required=True)
            self.user = user
            self._save_session()
            return {"connected": True, "host": self.host, "user": self.user}

    def logout(self) -> dict:
        with self._lock:
            if self._has_cookies():
                try:
                    self._request_json("DELETE", "/api/session", timeout=8)
                except Exception:  # noqa: BLE001
                    pass
            self._clear_session()
            return {"connected": False, "host": self.host, "user": None}

    # ---------- Feeds & Streams ----------

    def bootstrap(self, *, refresh: bool = False) -> dict:
        now = time.monotonic()
        with self._lock:
            if not self._has_cookies():
                return {"connected": False, "host": self.host, "user": None}
            need_user = self.user is None
            meta_hit = self._meta_cache if (not refresh and self._meta_cache and (now - self._meta_cache[0]) < META_CACHE_TTL) else None
            counts_hit = self._counts_cache if (not refresh and self._counts_cache and (now - self._counts_cache[0]) < COUNTS_CACHE_TTL) else None

        need_meta = meta_hit is None
        need_counts = counts_hit is None
        user_resp = None
        subs_resp = meta_hit[1] if meta_hit is not None else None
        tags_resp = meta_hit[2] if meta_hit is not None else None
        unread_map = dict(counts_hit[1]) if counts_hit is not None else None

        if need_user or need_meta or need_counts:
            try:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    f_user = pool.submit(self._request_json, "GET", "/api/session/user") if need_user else None
                    f_subs = pool.submit(self._request_json, "GET", "/api/subscriptions") if need_meta else None
                    f_tags = pool.submit(self._request_json, "GET", "/api/tags") if need_meta else None
                    f_counts = pool.submit(self._request_json, "GET", "/api/markers/unread/counts") if need_counts else None
                    if f_user is not None:
                        user_resp = f_user.result()
                    if f_subs is not None:
                        subs_resp = f_subs.result()
                    if f_tags is not None:
                        tags_resp = f_tags.result()
                    if f_counts is not None:
                        unread_map = _parse_unread_counts(f_counts.result())
            except QiReaderError as err:
                if err.auth_required:
                    self._clear_session()
                    return {"connected": False, "host": self.host, "user": None}
                raise

        fetched_at = time.monotonic()
        with self._lock:
            if need_user:
                user = _normalize_user(user_resp)
                if not user:
                    self._clear_session()
                    return {"connected": False, "host": self.host, "user": None}
                self.user = user
            if need_meta:
                self._meta_cache = (fetched_at, subs_resp, tags_resp)
            if need_counts and unread_map is not None:
                self._counts_cache = (fetched_at, dict(unread_map))
            cur_user = self.user

        unread_map = unread_map or {}
        raw_categories = subs_resp.get("categories") if isinstance(subs_resp, dict) else []
        raw_subs = subs_resp.get("subscriptions") if isinstance(subs_resp, dict) else []
        raw_links = subs_resp.get("subscriptionCategories") if isinstance(subs_resp, dict) else []

        all_category_id = ""
        user_categories = []
        for cat in raw_categories or []:
            if not isinstance(cat, dict):
                continue
            cid = str(cat.get("id") or "")
            label = str(cat.get("label") or "")
            if label == "!all":
                all_category_id = cid
            elif cid and not label.startswith("!"):
                user_categories.append({"id": cid, "label": label, "streamId": f"category-{cid}"})

        sub_by_id: dict[str, dict] = {}
        sub_cat_map: dict[str, list[str]] = {}
        for sub in raw_subs or []:
            if not isinstance(sub, dict):
                continue
            sid = str(sub.get("id") or "")
            if not sid:
                continue
            item = {
                "id": sid,
                "feedId": str(sub.get("feedId") or ""),
                "title": str(sub.get("title") or sub.get("originalTitle") or sub.get("feedUrl") or sid),
                "feedUrl": str(sub.get("feedUrl") or ""),
                "homePageUrl": str(sub.get("homePageUrl") or ""),
                "streamId": f"subscription-{sid}",
                "unreadCount": unread_map.get(sid, 0),
            }
            sub_by_id[sid] = item
            embedded = sub.get("categoryIds") or sub.get("categories") or []
            if isinstance(embedded, list):
                for c in embedded:
                    cid = str(c.get("id") if isinstance(c, dict) else c or "")
                    if cid:
                        sub_cat_map.setdefault(sid, []).append(cid)

        for link in raw_links or []:
            if isinstance(link, dict):
                sid = str(link.get("subscriptionId") or "")
                cid = str(link.get("categoryId") or "")
                if sid and cid and cid not in sub_cat_map.get(sid, []):
                    sub_cat_map.setdefault(sid, []).append(cid)

        assigned_subs: set[str] = set()
        folders = []
        for cat in user_categories:
            cid = cat["id"]
            members = [sub_by_id[sid] for sid, cids in sub_cat_map.items() if cid in cids and sid in sub_by_id]
            for m in members:
                assigned_subs.add(m["id"])
            folders.append({
                "id": cid,
                "label": cat["label"],
                "streamId": cat["streamId"],
                "unreadCount": sum(m["unreadCount"] for m in members),
                "subscriptions": members,
            })

        uncategorized = [sub for sid, sub in sub_by_id.items() if sid not in assigned_subs]
        total_unread = sum(sub["unreadCount"] for sub in sub_by_id.values())

        if isinstance(tags_resp, dict) and isinstance(tags_resp.get("tags"), list):
            raw_tags = tags_resp["tags"]
        elif isinstance(tags_resp, dict):
            raw_tags = list(tags_resp.values())
        elif isinstance(tags_resp, list):
            raw_tags = tags_resp
        else:
            raw_tags = []
        readlater_tag_id = ""
        user_tags = []
        for tag in raw_tags:
            if not isinstance(tag, dict):
                continue
            tid = str(tag.get("id") or "")
            label = str(tag.get("label") or "")
            if label == "!readlater":
                readlater_tag_id = tid
            elif tid and not label.startswith("!"):
                user_tags.append({"id": tid, "label": label, "streamId": f"tag-{tid}"})

        all_stream_id = f"category-{all_category_id}" if all_category_id else ""
        rl_stream_id = f"tag-{readlater_tag_id}" if readlater_tag_id else ""
        subs_list = list(sub_by_id.values())
        resolved_default = all_stream_id or (subs_list[0]["streamId"] if subs_list else "") or rl_stream_id
        with self._lock:
            prev_default = self.default_stream_id
            if resolved_default:
                self.default_stream_id = resolved_default
            if need_user or (resolved_default and resolved_default != prev_default and self.session_path.is_file()):
                self._save_session()

        return {
            "connected": True,
            "host": self.host,
            "user": cur_user,
            "allCategoryId": all_category_id,
            "allStreamId": all_stream_id,
            "readLaterTagId": readlater_tag_id,
            "readLaterStreamId": rl_stream_id,
            "totalUnread": total_unread,
            "folders": folders,
            "uncategorized": uncategorized,
            "subscriptions": subs_list,
            "tags": user_tags,
        }

    def unread_counts(self) -> dict:
        counts_resp = self._request_json("GET", "/api/markers/unread/counts")
        unread_map = _parse_unread_counts(counts_resp)
        with self._lock:
            self._counts_cache = (time.monotonic(), dict(unread_map))
        return {"unreadCounts": unread_map, "totalUnread": sum(unread_map.values())}

    def stream(
        self,
        stream_id: str,
        *,
        unread_only: bool = False,
        order: int = 0,
        older_than: str = "",
        newer_than: str = "",
        count: int = 30,
    ) -> dict:
        stream_id = (stream_id or "").strip()
        if not STREAM_ID_RE.match(stream_id):
            raise ValueError(tr("无效的订阅流标识"))
        # QiReader enforces unreadOnly=false for tag streams (e.g. !readlater).
        if stream_id.startswith("tag-"):
            unread_only = False
        safe_count = max(1, min(int(count or 30), 100))
        safe_order = 1 if int(order or 0) == 1 else 0
        params: dict[str, str] = {
            "articleOrder": str(safe_order),
            "unreadOnly": "true" if unread_only else "false",
            "count": str(safe_count),
        }
        if older_than:
            params["olderThan"] = str(older_than)
        if newer_than:
            params["newerThan"] = str(newer_than)

        resp = self._request_json("GET", f"/api/streams/{quote(stream_id, safe='')}?{urlencode(params)}")
        raw_entries = resp.get("entries") if isinstance(resp, dict) else []
        entries = []
        for item in raw_entries or []:
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id") or "")
            if not eid:
                continue
            attachments = []
            for att in item.get("attachments") or []:
                if isinstance(att, dict) and att.get("url") and is_public_http_url(str(att["url"])):
                    attachments.append({
                        "url": str(att["url"]),
                        "mimeType": str(att.get("mimeType") or ""),
                    })
            origin = item.get("origin") if isinstance(item.get("origin"), dict) else {}
            thumb = re.sub(r"^https?:(https?://)", r"\1", str(item.get("thumbnail") or "").strip(), flags=re.I)
            entries.append({
                "id": eid,
                "title": str(item.get("title") or tr("（无标题）")),
                "summary": str(item.get("summary") or ""),
                "url": str(item.get("url") or ""),
                "author": str(item.get("author") or ""),
                "publishedAt": item.get("publishedAt") or "",
                "crawledAt": item.get("crawledAt") or "",
                "timestamp": str(item.get("timestamp") or ""),
                "unread": int(item.get("status", 0) or 0) == 0,
                "tagIds": [str(t) for t in (item.get("tagIds") or [])],
                "isSaved": bool(item.get("isSaved")),
                "thumbnail": thumb,
                "subscriptionId": str(item.get("subscriptionId") or ""),
                "feedId": str(item.get("feedId") or origin.get("feedId") or ""),
                "feedTitle": str(item.get("feedTitle") or origin.get("feedTitle") or origin.get("title") or ""),
                "attachments": attachments,
            })
        if isinstance(resp, dict) and "hasMore" in resp:
            is_end = not bool(resp["hasMore"])
        elif isinstance(resp, dict):
            is_end = bool(resp.get("end", len(entries) < safe_count))
        else:
            is_end = True
        return {
            "id": stream_id,
            "entries": entries,
            "end": is_end,
        }

    def entry_content(self, stream_id: str, entry_id: str, *, base_url: str = "") -> dict:
        stream_id = (stream_id or "").strip()
        entry_id = (entry_id or "").strip()
        if not STREAM_ID_RE.match(stream_id) or not entry_id:
            raise ValueError(tr("缺少有效的文章或订阅流标识"))

        cache_key = (stream_id, entry_id)
        with self._lock:
            cached = self._content_cache.get(cache_key)
            if cached is not None:
                self._content_cache.move_to_end(cache_key)
                return {"id": entry_id, "html": cached, "cached": True}

        qs = urlencode({"streamId": stream_id, "entryIds": entry_id})
        resp = self._request_json("GET", f"/api/entry-contents?{qs}")
        raw_html = _extract_entry_html(resp, entry_id)
        if not raw_html:
            try:
                single = self._request_json(
                    "GET",
                    f"/api/entry/{quote(entry_id, safe='')}?{urlencode({'streamId': stream_id})}",
                )
                raw_html = _extract_entry_html(single, entry_id)
                if not base_url and isinstance(single, dict):
                    base_url = str(single.get("url") or "")
            except QiReaderError:
                pass
        cleaned = sanitize_rss_html(raw_html, base_url=base_url)
        with self._lock:
            self._content_cache[cache_key] = cleaned
            self._content_cache.move_to_end(cache_key)
            while len(self._content_cache) > MAX_CONTENT_CACHE:
                self._content_cache.popitem(last=False)
        return {"id": entry_id, "html": cleaned, "cached": False}

    def entry_contents_batch(self, stream_id: str, items: list[dict]) -> dict[str, str]:
        """Batch-fetch and sanitize up to 50 RSS entry bodies in a single QiReader API call."""
        stream_id = (stream_id or "").strip()
        if not STREAM_ID_RE.match(stream_id):
            raise ValueError(tr("无效的订阅流标识"))
        result: dict[str, str] = {}
        missing_ids: list[str] = []
        url_by_id: dict[str, str] = {}
        with self._lock:
            for item in (items or [])[:50]:
                if not isinstance(item, dict):
                    continue
                eid = str(item.get("id") or "").strip()
                if not eid or eid in result or eid in url_by_id:
                    continue
                url_by_id[eid] = str(item.get("url") or "")
                cached = self._content_cache.get((stream_id, eid))
                if cached is not None:
                    self._content_cache.move_to_end((stream_id, eid))
                    result[eid] = cached
                else:
                    missing_ids.append(eid)

        if missing_ids:
            qs = urlencode({"streamId": stream_id, "entryIds": missing_ids}, doseq=True)
            resp = self._request_json("GET", f"/api/entry-contents?{qs}")
            raw_by_id: dict[str, str] = {}
            if isinstance(resp, list):
                for entry in resp:
                    if isinstance(entry, dict) and entry.get("id"):
                        raw_by_id[str(entry["id"])] = str(entry.get("content") or entry.get("html") or "")
            elif isinstance(resp, dict):
                if isinstance(resp.get("contents"), list):
                    for entry in resp["contents"]:
                        if isinstance(entry, dict) and entry.get("id"):
                            raw_by_id[str(entry["id"])] = str(entry.get("content") or entry.get("html") or "")
                else:
                    for eid in missing_ids:
                        if isinstance(resp.get(eid), str):
                            raw_by_id[eid] = resp[eid]
            with self._lock:
                for eid in missing_ids:
                    cleaned = sanitize_rss_html(raw_by_id.get(eid, ""), base_url=url_by_id.get(eid, ""))
                    self._content_cache[(stream_id, eid)] = cleaned
                    self._content_cache.move_to_end((stream_id, eid))
                    result[eid] = cleaned
                while len(self._content_cache) > MAX_CONTENT_CACHE:
                    self._content_cache.popitem(last=False)
        return result

    def extract_full_text(self, url: str) -> dict:
        url = (url or "").strip()
        if not is_public_http_url(url):
            raise ValueError(tr("仅支持抓取公开的 HTTP/HTTPS 网页链接"))

        nettools = "https://nettools1.oxyry.com" if self.host.endswith(".cn") else "https://nettools3.oxyry.com"
        target = f"{nettools}/text?{urlencode({'url': url, 'keep-classes': '1'})}"
        raw_html = ""
        source = "oxyry"
        try:
            _, body, _ = self._fetch_raw(target, headers={"Accept": "application/json", "User-Agent": _UA}, timeout=20)
            parsed = json.loads(body.decode("utf-8", "replace"))
            if isinstance(parsed, dict) and isinstance(parsed.get("content"), str):
                raw_html = parsed["content"]
        except Exception:  # noqa: BLE001
            raw_html = ""

        if not raw_html.strip():
            source = "direct"
            try:
                soup, final_url = snapshot._read_page(url)
                scope = snapshot._body_scope(soup, min_text=60)
                raw_html = str(scope)
                url = final_url or url
            except Exception as err:  # noqa: BLE001
                raise QiReaderError(tr("无法抓取原文全文：{reason}", reason=str(err)), status=502) from None

        cleaned = sanitize_rss_html(raw_html, base_url=url)
        if not cleaned.strip():
            raise QiReaderError(tr("未从原文页面提取到可读正文"), status=422)
        return {"html": cleaned, "source": source}

    # ---------- Markers & Tags ----------

    def mark_read(
        self,
        kind: str,
        *,
        entry_ids: list[str] | None = None,
        subscription_id: str = "",
        category_id: str = "",
        as_of: str | int = "",
    ) -> dict:
        if kind == "entries":
            ids = [str(x).strip() for x in (entry_ids or []) if str(x).strip()]
            if not ids:
                raise ValueError(tr("缺少需要标记已读的文章编号"))
            body = {"type": "entries", "entryIds": ids}
        elif kind == "subscription":
            if not str(subscription_id).strip():
                raise ValueError(tr("缺少订阅源编号"))
            body = {"type": "subscription", "subscriptionId": str(subscription_id).strip()}
            if as_of != "":
                body["asOf"] = as_of
        elif kind == "category":
            if not str(category_id).strip():
                raise ValueError(tr("缺少分类编号"))
            body = {"type": "category", "categoryId": str(category_id).strip()}
            if as_of != "":
                body["asOf"] = as_of
        else:
            raise ValueError(tr("不支持的已读标记类型"))
        self._request_json("PUT", "/api/markers/reads", body)
        self._invalidate_caches(meta=False, counts=True)
        return {"ok": True}

    def mark_unread(self, entry_id: str) -> dict:
        eid = str(entry_id or "").strip()
        if not eid:
            raise ValueError(tr("缺少文章编号"))
        self._request_json("PUT", "/api/markers/unread", {"entryId": eid})
        self._invalidate_caches(meta=False, counts=True)
        return {"ok": True}

    def set_tag(self, entry_id: str, tag_id: str, active: bool, *, entry_type: str = "feed") -> dict:
        eid = str(entry_id or "").strip()
        tid = str(tag_id or "").strip()
        if not eid or not tid:
            raise ValueError(tr("缺少文章或标签编号"))
        etype = "saved" if entry_type == "saved" else "feed"
        if active:
            self._request_json(
                "PUT",
                f"/api/entries/{quote(eid, safe='')}/tags/{quote(tid, safe='')}",
                {"entryType": etype, "entryId": eid, "tagId": tid},
            )
        else:
            self._request_json(
                "DELETE",
                f"/api/entries/{etype}/{quote(eid, safe='')}/tags/{quote(tid, safe='')}",
            )
        return {"ok": True, "active": bool(active)}
