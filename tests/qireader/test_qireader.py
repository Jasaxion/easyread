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


if __name__ == "__main__":
    unittest.main()
