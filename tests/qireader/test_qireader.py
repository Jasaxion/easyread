"""QiReader beta integration tests: auth/session, API invariants, sanitizer, zero-storage streaming & explicit save."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock
import urllib.error

from easyread.library.library import Library
from easyread.library.store import write_json_atomic
from easyread.qireader.client import QiReaderClient, QiReaderError
from easyread.qireader.sanitizer import build_library_html, is_public_http_url, sanitize_rss_html
from easyread.server import qireader_api


class _FakeJobs:
    def __init__(self):
        self.enqueued = []

    def enqueue(self, ws, **kwargs):
        self.enqueued.append((ws.id, kwargs))


class _FakeApp:
    def __init__(self, root: Path):
        self.lib = Library(root)
        self.jobs = _FakeJobs()
        self.token = "test-token"
        self.folder_watch = None
        self.qireader = QiReaderClient(root / ".qireader-session.json")


def _set_dummy_cookie(client: QiReaderClient, name: str = "sid", value: str = "abc123"):
    from easyread.qireader.client import _dict_to_cookie
    client.jar.set_cookie(_dict_to_cookie({
        "name": name,
        "value": value,
        "domain": "www.qireader.com.cn",
        "path": "/",
        "secure": True,
    }))


class QiReaderSanitizerTest(unittest.TestCase):
    def test_public_http_url_validation(self):
        self.assertTrue(is_public_http_url("https://example.com/post/1"))
        self.assertTrue(is_public_http_url("http://blog.openai.com/article"))
        for bad in (
            "",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "http://localhost:8765/api/library",
            "http://127.0.0.1/secret",
            "http://10.0.0.1/internal",
            "http://192.168.1.5/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "http://host.docker.internal:8000/",
            "http://terminal:3000/",
        ):
            self.assertFalse(is_public_http_url(bad), bad)

    def test_sanitize_rss_html_strips_active_content_and_fixes_images(self):
        raw = (
            '<div onclick="evil()"><script>alert(1)</script>'
            '<iframe src="https://evil.example/frame"></iframe>'
            '<p style="color:red">Hello <a href="javascript:alert(2)">bad</a> '
            '<a href="/post/2">relative</a></p>'
            '<img width="1" height="1" src="https://tracker.example/pixel.gif">'
            '<img src="https:https://img.jiemian.com/cover.png" alt="Jiemian">'
            '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" data-src="/img/cover.jpg" onerror="alert(3)" alt="Cover">'
            '</div>'
        )
        cleaned = sanitize_rss_html(raw, base_url="https://blog.example.com/articles/1")
        self.assertNotIn("<script", cleaned)
        self.assertNotIn("<iframe", cleaned)
        self.assertNotIn("onclick", cleaned)
        self.assertNotIn("onerror", cleaned)
        self.assertNotIn("javascript:", cleaned)
        self.assertNotIn("tracker.example", cleaned)
        self.assertNotIn('style="color:red"', cleaned)
        self.assertIn('href="https://blog.example.com/post/2"', cleaned)
        self.assertIn('target="_blank"', cleaned)
        self.assertIn('rel="noopener noreferrer"', cleaned)
        self.assertIn('src="https://img.jiemian.com/cover.png"', cleaned)
        self.assertIn('src="https://blog.example.com/img/cover.jpg"', cleaned)
        self.assertIn('referrerpolicy="no-referrer"', cleaned)
        self.assertIn('loading="lazy"', cleaned)
        self.assertIn('decoding="async"', cleaned)

    def test_build_library_html_includes_metadata_and_easyread_variables(self):
        doc = build_library_html(
            {
                "title": "Deep Dive into RSS",
                "url": "https://example.com/rss-deep-dive",
                "author": "Alice",
                "feedTitle": "Tech Weekly",
                "publishedAt": "2026-10-05T12:00:00Z",
            },
            "<p>Body paragraph with <script>bad()</script>text.</p>",
        )
        self.assertIn('data-qireader-article="1"', doc)
        self.assertIn('class="qr-saved-meta" translate="no"', doc)
        self.assertIn("Deep Dive into RSS", doc)
        self.assertIn("Tech Weekly", doc)
        self.assertIn("--er-fs", doc)
        self.assertIn('data-easyread-theme="dark"', doc)
        self.assertNotIn("<script>", doc)

    def test_build_library_html_promotes_br_runs_into_paragraphs(self):
        doc = build_library_html(
            {"title": "Telegram Feed Item", "url": "https://t.me/s/chan/1"},
            "<div>First line of post<br><br>Second paragraph line<br>Third line</div>",
        )
        self.assertIn("<p>First line of post</p>", doc)
        self.assertIn("<p>Second paragraph line</p>", doc)
        self.assertIn("<p>Third line</p>", doc)


class QiReaderClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.session_path = self.root / ".qireader-session.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_login_password_code_cookie_persistence_and_logout(self):
        client = QiReaderClient(self.session_path)

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            self.assertEqual(headers.get("X-Api-Version"), "21.0.0")
            if url.endswith("/api/session") and method == "POST":
                body = json.loads(data.decode("utf-8"))
                self.assertEqual(body["email"], "reader@example.com")
                _set_dummy_cookie(client, "qr_sess", "tok-pwd")
                return 200, json.dumps({"result": {"id": "u1", "displayName": "ReaderDisplay", "email": "reader@example.com", "plan": 1}}).encode(), "application/json"
            if url.endswith("/api/session/code") and method == "POST":
                _set_dummy_cookie(client, "qr_sess", "tok-code")
                return 200, b'{"result": {}}', "application/json"
            if url.endswith("/api/session/user") and method == "GET":
                return 200, json.dumps({"result": {"id": "u1", "email": "reader@example.com", "displayName": "Reader"}}).encode(), "application/json"
            if url.endswith("/api/session") and method == "DELETE":
                return 200, b"{}", "application/json"
            raise AssertionError(f"Unexpected call: {method} {url}")

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            res = client.login_password("reader@example.com", "secret-pass", "https://www.qireader.com.cn")
            self.assertTrue(res["connected"])
            self.assertEqual(res["user"]["email"], "reader@example.com")
            self.assertTrue(self.session_path.is_file())
            if os.name == "posix":
                mode = stat.S_IMODE(self.session_path.stat().st_mode)
                self.assertEqual(mode, 0o600)

            # Session restores cleanly into a fresh client instance.
            restored = QiReaderClient(self.session_path)
            st = restored.status()
            self.assertTrue(st["connected"])
            self.assertEqual(st["user"]["id"], "u1")

            # Code login works and updates session.
            res2 = client.login_code("123456", "https://www.qireader.com.cn")
            self.assertTrue(res2["connected"])

            # Cookie import parses Cookie: prefix and verifies with /api/session/user.
            res3 = client.login_cookie("Cookie: qr_sess=pasted_val; theme=dark", "https://www.qireader.com.cn")
            self.assertTrue(res3["connected"])
            self.assertEqual(res3["user"]["name"], "Reader")

            # Logout removes persisted session file.
            out = client.logout()
            self.assertFalse(out["connected"])
            self.assertFalse(self.session_path.exists())

    def test_auto_api_version_recovery_on_403_client_version_unsupported(self):
        client = QiReaderClient(self.session_path)
        _set_dummy_cookie(client)
        seen_versions = []

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            if url == "https://www.qireader.com.cn/":
                return 200, b'<script type="module" src="/assets/index-NEW123.js"></script>', "text/html"
            if url == "https://www.qireader.com.cn/assets/index-NEW123.js":
                return 200, b'const H={"x-api-version":"22.1.0"};', "application/javascript"
            ver = headers.get("X-Api-Version")
            seen_versions.append(ver)
            if ver == "21.0.0":
                raise urllib.error.HTTPError(
                    url, 403, "Forbidden", {}, io.BytesIO(b"CLIENT_VERSION_UNSUPPORTED")
                )
            return 200, json.dumps({"id": "u1", "email": "ok@example.com"}).encode(), "application/json"

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            st = client.status(verify=True)
            self.assertTrue(st["connected"])
            self.assertEqual(client.api_version, "22.1.0")
            self.assertEqual(seen_versions, ["21.0.0", "22.1.0"])

    def test_bootstrap_resolves_system_ids_dict_tags_and_tag_stream_invariant(self):
        client = QiReaderClient(self.session_path)
        _set_dummy_cookie(client)
        captured_urls = []

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            captured_urls.append((method, url, data))
            if url.endswith("/api/session/user"):
                return 200, json.dumps({"result": {"id": "u1", "email": "u@example.com", "displayName": "U"}}).encode(), "application/json"
            if url.endswith("/api/subscriptions"):
                return 200, json.dumps({"result": {
                    "version": 418,
                    "categories": [
                        {"id": "cat_all_99", "label": "!all"},
                        {"id": "cat_ai", "label": "AI 资讯"},
                    ],
                    "subscriptions": [
                        {"id": "sub_1", "feedId": "f1", "title": "Simon Willison"},
                        {"id": "sub_2", "feedId": "f2", "title": "Uncat Blog"},
                    ],
                    "subscriptionCategories": [
                        {"subscriptionId": "sub_1", "categoryId": "cat_ai"},
                        {"subscriptionId": "sub_2", "categoryId": "cat_all_99"},
                    ],
                }}).encode(), "application/json"
            if url.endswith("/api/tags"):
                # Live QiReader returns {"result": {"version": 20, "tags": [...]}}.
                return 200, json.dumps({"result": {
                    "version": 20,
                    "tags": [
                        {"id": "tag_rl_7", "label": "!readlater"},
                        {"id": "tag_fav", "label": "精选"},
                    ],
                }}).encode(), "application/json"
            if url.endswith("/api/markers/unread/counts"):
                return 200, json.dumps({"result": {
                    "unreadCounts": [
                        {"subscriptionId": "sub_1", "count": 4},
                        {"subscriptionId": "sub_2", "count": 2},
                    ]
                }}).encode(), "application/json"
            if "/api/streams/tag-tag_rl_7" in url:
                self.assertIn("unreadOnly=false", url)
                return 200, json.dumps({"result": {
                    "id": "tag-tag_rl_7",
                    "entries": [
                        {
                            "id": "e1",
                            "title": "Saved Later Post",
                            "url": "https://example.com/later",
                            "status": 1,
                            "tagIds": ["tag_rl_7"],
                            "origin": {"feedId": "f1"},
                            "thumbnail": "https:https://cdn.example.com/a.png",
                            "publishedAt": 1797162336000,
                            "timestamp": "1797164491262554121",
                        }
                    ],
                    "hasMore": True,
                }}).encode(), "application/json"
            raise AssertionError(f"Unexpected call: {method} {url}")

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            boot = client.bootstrap()
            self.assertEqual(boot["allStreamId"], "category-cat_all_99")
            self.assertEqual(boot["readLaterTagId"], "tag_rl_7")
            self.assertEqual(boot["readLaterStreamId"], "tag-tag_rl_7")
            self.assertEqual(boot["totalUnread"], 6)
            self.assertEqual(len(boot["folders"]), 1)
            self.assertEqual(boot["folders"][0]["unreadCount"], 4)
            self.assertEqual(len(boot["uncategorized"]), 1)
            self.assertEqual(boot["tags"][0]["label"], "精选")

            # Passing unread_only=True on a tag-* stream MUST still send unreadOnly=false.
            st = client.stream("tag-tag_rl_7", unread_only=True)
            self.assertEqual(len(st["entries"]), 1)
            self.assertFalse(st["entries"][0]["unread"])
            self.assertEqual(st["entries"][0]["feedId"], "f1")
            self.assertEqual(st["entries"][0]["thumbnail"], "https://cdn.example.com/a.png")
            self.assertFalse(st["end"])

            # Unread counts helper returns subscription map and total.
            cnt = client.unread_counts()
            self.assertEqual(cnt["unreadCounts"], {"sub_1": 4, "sub_2": 2})
            self.assertEqual(cnt["totalUnread"], 6)

    def test_entry_contents_batch_fetches_once_and_caches_in_ram(self):
        client = QiReaderClient(self.session_path)
        _set_dummy_cookie(client)
        calls = []

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            calls.append(url)
            self.assertIn("entryIds=e1", url)
            self.assertIn("entryIds=e2", url)
            return 200, json.dumps({"result": [
                {"id": "e1", "content": "<p>Body one</p>"},
                {"id": "e2", "content": "<p>Body two<script>x()</script></p>"},
            ]}).encode(), "application/json"

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            batch1 = client.entry_contents_batch("category-c1", [
                {"id": "e1", "url": "https://example.com/1"},
                {"id": "e2", "url": "https://example.com/2"},
            ])
            self.assertEqual(len(calls), 1)
            self.assertIn("Body one", batch1["e1"])
            self.assertIn("Body two", batch1["e2"])
            self.assertNotIn("<script>", batch1["e2"])
            # Second call hits RAM LRU cache with 0 network calls.
            batch2 = client.entry_contents_batch("category-c1", [{"id": "e1"}, {"id": "e2"}])
            self.assertEqual(len(calls), 1)
            self.assertEqual(batch2, batch1)

    def test_bootstrap_caches_topology_invalidates_counts_on_mark_read_and_supports_refresh(self):
        client = QiReaderClient(self.session_path)
        _set_dummy_cookie(client)
        unread_val = [5]
        calls = []

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            calls.append((method, url))
            if url.endswith("/api/session/user"):
                return 200, json.dumps({"result": {"id": "u1", "email": "u@example.com", "displayName": "U"}}).encode(), "application/json"
            if url.endswith("/api/subscriptions"):
                return 200, json.dumps({"result": {
                    "categories": [{"id": "c_all", "label": "!all"}],
                    "subscriptions": [{"id": "s1", "feedId": "f1", "title": "Blog"}],
                    "subscriptionCategories": [],
                }}).encode(), "application/json"
            if url.endswith("/api/tags"):
                return 200, json.dumps({"result": {"tags": []}}).encode(), "application/json"
            if url.endswith("/api/markers/unread/counts"):
                return 200, json.dumps({"result": {"unreadCounts": [{"subscriptionId": "s1", "count": unread_val[0]}]}}).encode(), "application/json"
            if url.endswith("/api/markers/reads") and method == "PUT":
                unread_val[0] = 4
                return 200, b"{}", "application/json"
            raise AssertionError(f"Unexpected call: {method} {url}")

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            b1 = client.bootstrap()
            self.assertEqual(b1["totalUnread"], 5)
            self.assertEqual(client.default_stream_id, "category-c_all")
            self.assertEqual(len(calls), 4)

            # Warm second bootstrap makes 0 network calls within TTL.
            b2 = client.bootstrap()
            self.assertEqual(b2["totalUnread"], 5)
            self.assertEqual(len(calls), 4)

            # Marking read invalidates ONLY unread counts (reuses cached /subscriptions + /tags).
            client.mark_read("entries", entry_ids=["e1"])
            calls.clear()
            b3 = client.bootstrap()
            self.assertEqual(b3["totalUnread"], 4)
            self.assertEqual([u.split("/")[-1] for _, u in calls], ["counts"])

            # refresh=True forces fresh fetch of subscriptions, tags, and counts.
            calls.clear()
            b4 = client.bootstrap(refresh=True)
            self.assertEqual(b4["totalUnread"], 4)
            self.assertEqual(len(calls), 3)

        # Persisted session restores default_stream_id cleanly for parallel bootstrap+stream.
        reloaded = QiReaderClient(self.session_path)
        self.assertEqual(reloaded.default_stream_id, "category-c_all")

    def test_extract_full_text_blocks_private_urls(self):
        client = QiReaderClient(self.session_path)
        with self.assertRaises(ValueError):
            client.extract_full_text("http://127.0.0.1:8765/api/config")
        with self.assertRaises(ValueError):
            client.extract_full_text("http://192.168.1.1/router")


class QiReaderLibraryIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = _FakeApp(self.root)
        _set_dummy_cookie(self.app.qireader)

    def tearDown(self):
        self.tmp.cleanup()

    def _paper_dirs(self) -> list[Path]:
        return [p for p in self.root.iterdir() if p.is_dir() and not p.name.startswith(".")]

    def test_transient_reading_creates_zero_library_storage_and_explicit_save_deduplicates(self):
        client = self.app.qireader

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            if url.endswith("/api/session/user"):
                return 200, json.dumps({"id": "u1", "email": "me@example.com"}).encode(), "application/json"
            if url.endswith("/api/subscriptions"):
                return 200, json.dumps({
                    "categories": [{"id": "all1", "label": "!all"}],
                    "subscriptions": [{"id": "s1", "title": "ML Blog"}],
                    "subscriptionCategories": [],
                }).encode(), "application/json"
            if url.endswith("/api/tags"):
                return 200, json.dumps({"rl1": {"id": "rl1", "label": "!readlater"}}).encode(), "application/json"
            if url.endswith("/api/markers/unread/counts"):
                return 200, json.dumps({"unreadCounts": [{"subscriptionId": "s1", "count": 1}]}).encode(), "application/json"
            if "/api/streams/category-all1" in url:
                return 200, json.dumps({
                    "id": "category-all1",
                    "entries": [{
                        "id": "entry-42",
                        "title": "Zero Bloat RSS Reading",
                        "summary": "Short summary",
                        "url": "https://example.com/posts/zero-bloat",
                        "author": "Jane",
                        "publishedAt": "2026-10-12T08:00:00Z",
                        "timestamp": "1760256000000",
                        "status": 0,
                        "subscriptionId": "s1",
                    }],
                    "end": True,
                }).encode(), "application/json"
            if "/api/entry-contents" in url:
                return 200, json.dumps([{
                    "id": "entry-42",
                    "content": "<h2>Overview</h2><p>Streaming RSS without saving to disk.</p>",
                }]).encode(), "application/json"
            if "nettools1.oxyry.com/text" in url:
                return 200, json.dumps({
                    "content": "<article><h2>Full Text</h2><p>Extracted full article paragraph.</p></article>"
                }).encode(), "application/json"
            if "/api/markers/" in url or "/api/entries/" in url:
                return 200, b"{}", "application/json"
            raise AssertionError(f"Unexpected call: {method} {url}")

        with mock.patch.object(client, "_fetch_raw", side_effect=fake_fetch):
            client.bootstrap()
            stream = client.stream("category-all1", unread_only=True)
            entry = stream["entries"][0]
            content = client.entry_content("category-all1", entry["id"], base_url=entry["url"])
            self.assertIn("Streaming RSS without saving to disk.", content["html"])
            full = client.extract_full_text(entry["url"])
            self.assertEqual(full["source"], "oxyry")
            client.mark_read("entries", entry_ids=[entry["id"]])
            client.set_tag(entry["id"], "rl1", True)

            # ZERO library folders created during all browsing/reading/marking actions!
            self.assertEqual(self._paper_dirs(), [])
            self.assertEqual(qireader_api.saved_paper_id(self.app.lib, entry["url"], entry["id"]), "")

        # Now user explicitly clicks "保存到文献库" (translate=False).
        with mock.patch("easyread.weblog.cover.ensure", return_value=None):
            saved = qireader_api.save_entry_to_library(
                self.app,
                {
                    "entry": {**entry, "feedTitle": "ML Blog"},
                    "html": full["html"],
                    "translate": False,
                    "mode": "rss",
                },
            )
            self.assertTrue(saved["new"])
            self.assertEqual(saved["reader_url"], f"/read/{saved['id']}")
            self.assertEqual(len(self._paper_dirs()), 1)

            ws = self.app.lib.ws(saved["id"])
            self.assertIsNotNone(ws)
            paper = ws.load("paper")
            self.assertEqual(paper["meta"]["source_type"], "web")
            self.assertEqual(paper["meta"]["venue"], "ML Blog")
            self.assertEqual(paper["meta"]["authors"], "Jane")
            self.assertEqual(paper["meta"]["date"], "2026-10-12")
            self.assertEqual(paper["meta"]["title_en"], "Zero Bloat RSS Reading")
            self.assertEqual(self.app.jobs.enqueued[-1][1]["translate_after"], False)

            # O(1) lookup now detects the saved paper immediately.
            self.assertEqual(qireader_api.saved_paper_id(self.app.lib, entry["url"], entry["id"]), saved["id"])

            # Mutating user notes then saving again with translate=True deduplicates & preserves notes.
            write_json_atomic(ws.discussion_path, {"notes": [{"id": "n1", "text": "Keep my note"}]})
            saved_again = qireader_api.save_entry_to_library(
                self.app,
                {
                    "entry": {**entry, "feedTitle": "ML Blog"},
                    "html": full["html"],
                    "translate": True,
                    "mode": "rss",
                },
            )
            self.assertEqual(saved_again["id"], saved["id"])
            self.assertFalse(saved_again["new"])
            self.assertEqual(len(self._paper_dirs()), 1)
            self.assertEqual(ws.load("discussion")["notes"][0]["text"], "Keep my note")
            self.assertEqual(self.app.jobs.enqueued[-1][1]["translate_after"], True)


class _FakeHandler:
    def __init__(self, app):
        self.app = app
        self.responses = []

    def _json(self, status, payload):
        self.responses.append((status, payload))


class QiReaderMcpToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.libroot = self.home / "library"
        self.libroot.mkdir()
        self.session_path = self.home / ".qireader-session.json"
        self.client = QiReaderClient(self.session_path)
        _set_dummy_cookie(self.client)

    def tearDown(self):
        self.tmp.cleanup()

    def _paper_dirs(self) -> list[Path]:
        return [p for p in self.libroot.iterdir() if p.is_dir() and not p.name.startswith(".")]

    def _make_fake_fetch(self):
        calls = []

        def fake_fetch(url, *, method="GET", headers=None, data=None, timeout=20):
            calls.append((method, url))
            if method != "GET" or "/api/markers/mark" in url or "/api/entries/" in url:
                raise AssertionError(f"QiReader MCP tool performed write request: {method} {url}")
            if url.endswith("/api/session/user"):
                return 200, json.dumps({"result": {"id": "u1", "email": "u@example.com", "displayName": "U"}}).encode(), "application/json"
            if url.endswith("/api/subscriptions"):
                return 200, json.dumps({"result": {
                    "version": 10,
                    "categories": [
                        {"id": "cat_all", "label": "!all"},
                        {"id": "cat_ai", "label": "AI 研究"},
                        {"id": "cat_sys", "label": "系统工程"},
                    ],
                    "subscriptions": [
                        {"id": "sub_1", "feedId": "f1", "title": "DeepMind Blog", "homePageUrl": "https://deepmind.google"},
                        {"id": "sub_2", "feedId": "f2", "title": "Kernel Notes", "homePageUrl": "https://kernel.example"},
                    ],
                    "subscriptionCategories": [
                        {"subscriptionId": "sub_1", "categoryId": "cat_ai"},
                        {"subscriptionId": "sub_2", "categoryId": "cat_sys"},
                    ],
                }}).encode(), "application/json"
            if url.endswith("/api/tags"):
                return 200, json.dumps({"result": {
                    "version": 5,
                    "tags": [
                        {"id": "tag_rl", "label": "!readlater"},
                        {"id": "tag_agent", "label": "AI智能体"},
                    ],
                }}).encode(), "application/json"
            if url.endswith("/api/markers/unread/counts"):
                return 200, json.dumps({"result": {
                    "unreadCounts": [
                        {"subscriptionId": "sub_1", "count": 5},
                        {"subscriptionId": "sub_2", "count": 3},
                    ]
                }}).encode(), "application/json"
            if "/api/streams/tag-tag_agent" in url:
                if "olderThan=1002" in url:
                    return 200, json.dumps({"result": {
                        "id": "tag-tag_agent",
                        "entries": [{
                            "id": "e2",
                            "title": "Long-Horizon Agent Planning",
                            "summary": "<p>Structured planning benchmarks for agents.</p>",
                            "url": "https://deepmind.google/planning",
                            "author": "Bob",
                            "publishedAt": 1797160000000,
                            "timestamp": "1001",
                            "status": 0,
                            "origin": {"feedId": "f1"},
                            "tagIds": ["tag_agent"],
                        }],
                        "hasMore": False,
                    }}).encode(), "application/json"
                return 200, json.dumps({"result": {
                    "id": "tag-tag_agent",
                    "entries": [{
                        "id": "e1",
                        "title": "Tool Use Overview",
                        "summary": "<p>Function calling patterns.</p>",
                        "url": "https://deepmind.google/tools",
                        "author": "Alice",
                        "publishedAt": 1797162000000,
                        "timestamp": "1002",
                        "status": 1,
                        "origin": {"feedId": "f1"},
                        "tagIds": ["tag_agent"],
                    }],
                    "hasMore": True,
                }}).encode(), "application/json"
            if "/api/streams/tag-tag_rl" in url:
                return 200, json.dumps({"result": {
                    "id": "tag-tag_rl",
                    "entries": [{
                        "id": "e_rl",
                        "title": "Saved For Later Read",
                        "summary": "<p>Bookmark summary</p>",
                        "url": "https://example.com/later",
                        "timestamp": "2001",
                        "status": 1,
                        "origin": {"feedTitle": "PaperWeekly"},
                        "tagIds": ["tag_rl"],
                    }],
                    "hasMore": False,
                }}).encode(), "application/json"
            if "/api/streams/category-cat_ai" in url:
                return 200, json.dumps({"result": {
                    "id": "category-cat_ai",
                    "entries": [{
                        "id": "e_ai",
                        "title": "AI Category Post",
                        "summary": "<p>Category scoped hit</p>",
                        "url": "https://deepmind.google/cat-ai",
                        "timestamp": "3001",
                        "status": 0,
                        "origin": {"feedId": "f1"},
                    }],
                    "hasMore": False,
                }}).encode(), "application/json"
            if "/api/streams/subscription-sub_2" in url:
                return 200, json.dumps({"result": {
                    "id": "subscription-sub_2",
                    "entries": [{
                        "id": "e_sys",
                        "title": "io_uring Deep Dive",
                        "summary": "<p>Zero-copy Linux IO</p>",
                        "url": "https://kernel.example/io_uring",
                        "timestamp": "4001",
                        "status": 0,
                        "origin": {"feedId": "f2"},
                    }],
                    "hasMore": False,
                }}).encode(), "application/json"
            if "/api/entry-contents" in url:
                return 200, json.dumps({"result": [{
                    "id": "e2",
                    "content": "<h2>Summary</h2><blockquote>Key insight</blockquote><p>Read <a href=\"https://deepmind.google/paper\">paper</a> with <code>plan()</code>.<script>evil()</script></p>",
                }]}).encode(), "application/json"
            if "nettools1.oxyry.com/text" in url:
                return 200, json.dumps({
                    "content": "<article><h1>Full Webpage</h1><p>Complete extracted body paragraph.</p></article>"
                }).encode(), "application/json"
            raise AssertionError(f"Unexpected call: {method} {url}")

        return fake_fetch, calls

    def test_mcp_setting_defaults_off_and_gates_workspace_mcp_tools(self):
        try:
            from mcp.server.fastmcp import FastMCP  # noqa: F401
        except ImportError:
            self.skipTest("Optional MCP dependency is not installed")
        import asyncio
        from easyread.qireader import mcp_tools
        from easyread.workspaces import mcp as ws_mcp
        from easyread.workspaces.store import Store

        store = Store(self.libroot)
        project = store.create({"name": "RSS Research"})["project"]
        pid = project["id"]

        # Default OFF when prefs.json is absent.
        self.assertFalse(mcp_tools.is_mcp_enabled(self.libroot))
        srv_off = ws_mcp.build(self.libroot, pid, store=store)
        tools_off = {t.name for t in asyncio.run(srv_off.list_tools())}
        self.assertFalse(any(name.startswith("qireader_") for name in tools_off))

        # Explicitly false stays OFF.
        write_json_atomic(self.home / "prefs.json", {"ui": {"features": {"qireader_mcp": False}}})
        self.assertFalse(mcp_tools.is_mcp_enabled(self.libroot))
        srv_false = ws_mcp.build(self.libroot, pid, store=store)
        self.assertFalse(any(t.name.startswith("qireader_") for t in asyncio.run(srv_false.list_tools())))

        # Explicitly true enables ONLY the 3 read-only QiReader tools (never save_to_project or discover_feeds).
        write_json_atomic(self.home / "prefs.json", {"ui": {"features": {"qireader_mcp": True}}})
        self.assertTrue(mcp_tools.is_mcp_enabled(self.libroot))
        srv_on = ws_mcp.build(self.libroot, pid, store=store)
        tools_on = {t.name: t for t in asyncio.run(srv_on.list_tools())}
        expected_qr = {"qireader_list_feeds", "qireader_search_articles", "qireader_read_article"}
        self.assertTrue(expected_qr.issubset(tools_on.keys()))
        self.assertNotIn("qireader_save_to_project", tools_on)
        self.assertNotIn("qireader_discover_feeds", tools_on)
        for name in expected_qr:
            self.assertTrue(tools_on[name].annotations.readOnlyHint, name)
            self.assertFalse(tools_on[name].annotations.destructiveHint, name)

        # Library-local .prefs.json takes precedence over parent prefs.json.
        write_json_atomic(self.libroot / ".prefs.json", {"ui": {"features": {"qireader_mcp": False}}})
        self.assertFalse(mcp_tools.is_mcp_enabled(self.libroot))

    def test_list_feeds_search_scoping_pagination_and_read_article_are_strictly_read_only(self):
        from easyread.qireader import mcp_tools

        fake_fetch, _ = self._make_fake_fetch()
        with mock.patch.object(self.client, "_fetch_raw", side_effect=fake_fetch):
            directory = mcp_tools.list_feeds(self.client)
            self.assertEqual(directory["total_unread"], 8)
            self.assertEqual([c["label"] for c in directory["categories"]], ["AI 研究", "系统工程"])
            self.assertEqual([t["label"] for t in directory["tags"]], ["稍后读", "AI智能体"])
            self.assertEqual(len(directory["subscriptions"]), 2)

            filtered = mcp_tools.list_feeds(self.client, query="DeepMind")
            self.assertEqual([s["title"] for s in filtered["subscriptions"]], ["DeepMind Blog"])

            # Tag-scoped search paginates across olderThan cursor to match page 2.
            res_tag = mcp_tools.search_articles(self.client, libroot=self.libroot, tag="AI智能体", query="planning", max_scan=50)
            self.assertEqual(res_tag["scope_label"], "tag:AI智能体")
            self.assertEqual(res_tag["scanned"], 2)
            self.assertEqual(res_tag["matched"], 1)
            self.assertEqual(res_tag["items"][0]["entry_id"], "e2")
            self.assertEqual(res_tag["items"][0]["feed_title"], "DeepMind Blog")
            self.assertEqual(res_tag["items"][0]["tags"], ["AI智能体"])
            self.assertEqual(res_tag["items"][0]["saved_document_id"], "")

            # Cursor continuation resumes directly from olderThan without rescanning page 1 (and accepts max_scan > 300).
            res_cursor = mcp_tools.search_articles(self.client, libroot=self.libroot, tag="AI智能体", cursor="1002", max_scan=600)
            self.assertEqual(res_cursor["scanned"], 1)
            self.assertEqual(res_cursor["matched"], 1)
            self.assertEqual(res_cursor["items"][0]["entry_id"], "e2")

            # Read Later tag alias scoping (also verifies origin.feedTitle fallback).
            res_rl = mcp_tools.search_articles(self.client, libroot=self.libroot, tag="稍后读")
            self.assertEqual(res_rl["scope_label"], "tag:!readlater")
            self.assertEqual(res_rl["items"][0]["entry_id"], "e_rl")
            self.assertEqual(res_rl["items"][0]["feed_title"], "PaperWeekly")

            # Category scoping.
            res_cat = mcp_tools.search_articles(self.client, libroot=self.libroot, category="AI 研究")
            self.assertEqual(res_cat["scope_label"], "category:AI 研究")
            self.assertEqual(res_cat["items"][0]["entry_id"], "e_ai")

            # Subscription scoping.
            res_sub = mcp_tools.search_articles(self.client, libroot=self.libroot, subscription="Kernel")
            self.assertEqual(res_sub["scope_label"], "subscription:Kernel Notes")
            self.assertEqual(res_sub["items"][0]["entry_id"], "e_sys")

            # Unknown tag or category MUST raise ValueError (never silently fall back to !all).
            with self.assertRaises(ValueError):
                mcp_tools.search_articles(self.client, tag="不存在的标签")
            with self.assertRaises(ValueError):
                mcp_tools.search_articles(self.client, category="不存在的分类")

            # Read article (RSS & full_text) converts HTML cleanly without mutating state or disk.
            rss_doc = mcp_tools.read_article(self.client, stream_id="tag-tag_agent", entry_id="e2", url="https://deepmind.google/planning")
            self.assertEqual(rss_doc["source"], "rss")
            self.assertIn("## Summary", rss_doc["text"])
            self.assertIn("> Key insight", rss_doc["text"])
            self.assertIn("[paper](https://deepmind.google/paper)", rss_doc["text"])
            self.assertIn("`plan()`", rss_doc["text"])
            self.assertNotIn("evil()", rss_doc["text"])

            full_doc = mcp_tools.read_article(
                self.client,
                stream_id="tag-tag_agent",
                entry_id="e2",
                url="https://deepmind.google/planning",
                full_text=True,
            )
            self.assertEqual(full_doc["source"], "full_text:oxyry")
            self.assertIn("# Full Webpage", full_doc["text"])
            self.assertIn("Complete extracted body paragraph.", full_doc["text"])

            # Still ZERO library folders created.
            self.assertEqual(self._paper_dirs(), [])

    def test_http_search_endpoint_respects_mcp_toggle_when_source_is_mcp(self):
        app = _FakeApp(self.libroot)
        app.qireader = self.client
        handler = _FakeHandler(app)

        fake_fetch, _ = self._make_fake_fetch()
        with mock.patch.object(self.client, "_fetch_raw", side_effect=fake_fetch):
            # When source=mcp and setting is default OFF, endpoint returns 403.
            handled = qireader_api.get(handler, "/api/qireader/search", {"source": ["mcp"], "tag": ["AI智能体"]})
            self.assertTrue(handled)
            self.assertEqual(handler.responses[-1][0], 403)

            # Direct read-only search works for authenticated user.
            qireader_api.get(handler, "/api/qireader/search", {"tag": ["AI智能体"], "q": ["planning"]})
            status, body = handler.responses[-1]
            self.assertEqual(status, 200)
            self.assertEqual(body["matched"], 1)
            self.assertEqual(body["items"][0]["entry_id"], "e2")

            # Turning setting ON allows source=mcp search.
            write_json_atomic(self.home / "prefs.json", {"ui": {"features": {"qireader_mcp": True}}})
            qireader_api.get(handler, "/api/qireader/search", {"source": ["mcp"], "category": ["AI 研究"]})
            status2, body2 = handler.responses[-1]
            self.assertEqual(status2, 200)
            self.assertEqual(body2["items"][0]["entry_id"], "e_ai")


if __name__ == "__main__":
    unittest.main()
