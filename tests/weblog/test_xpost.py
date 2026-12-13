import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup
from PIL import Image

from easyread.library.library import Library
from easyread.pdf import sources
from easyread.server import public_imports, public_network
from easyread.weblog import snapshot, xpost


def _png_bytes(width=320, height=180, color=(40, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _sample_article_payload():
    return {
        "code": 200,
        "message": "OK",
        "tweet": {
            "id": "2130989212077822130",
            "url": "https://x.com/ChrisHKAI/status/2130989212077822130",
            "text": "推荐一篇深度好文 https://x.com/i/article/2130887533617889280",
            "created_timestamp": 1796902394,
            "author": {
                "name": "Chris",
                "screen_name": "ChrisHKAI",
                "avatar_url": "https://pbs.twimg.com/profile_images/avatar.png",
            },
            "article": {
                "id": "2130887533617889280",
                "created_at": "2026-12-10T11:33:14.000Z",
                "title": "如何像聪明人一样清晰表达",
                "cover_media": {
                    "media_id": "cover-1",
                    "media_info": {
                        "__typename": "ApiImage",
                        "original_img_url": "https://pbs.twimg.com/media/cover.png",
                    },
                },
                "media_entities": [
                    {
                        "media_id": "img-1",
                        "media_info": {
                            "__typename": "ApiImage",
                            "original_img_url": "https://pbs.twimg.com/media/chart.png",
                        },
                    }
                ],
                "content": {
                    "blocks": [
                        {"type": "unstyled", "text": "如何像聪明人一样清晰表达", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "header-one", "text": "一、核心原则", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {
                            "type": "unstyled",
                            "text": "Hello bolditalic world",
                            "inlineStyleRanges": [
                                {"offset": 6, "length": 8, "style": "Bold"},
                                {"offset": 10, "length": 12, "style": "Italic"},
                            ],
                            "entityRanges": [],
                            "data": {},
                        },
                        {
                            "type": "unstyled",
                            "text": "查看 @ChrisHKAI 全部译文合集",
                            "inlineStyleRanges": [],
                            "entityRanges": [{"key": 0, "offset": 0, "length": 20}],
                            "data": {"mentions": [{"fromIndex": 3, "toIndex": 13, "text": "ChrisHKAI"}]},
                        },
                        {"type": "header-two", "text": "细节拆解", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "blockquote", "text": "写作就是思考的显影液。", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "unordered-list-item", "text": "要点一", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "unordered-list-item", "text": "要点二", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "ordered-list-item", "text": "步骤 1", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "ordered-list-item", "text": "步骤 2", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        {"type": "atomic", "text": " ", "inlineStyleRanges": [], "entityRanges": [{"key": 1, "offset": 0, "length": 1}], "data": {}},
                        {"type": "atomic", "text": " ", "inlineStyleRanges": [], "entityRanges": [{"key": 2, "offset": 0, "length": 1}], "data": {}},
                        {"type": "atomic", "text": " ", "inlineStyleRanges": [], "entityRanges": [{"key": 3, "offset": 0, "length": 1}], "data": {}},
                        {"type": "atomic", "text": " ", "inlineStyleRanges": [], "entityRanges": [{"key": 4, "offset": 0, "length": 1}], "data": {}},
                    ],
                    "entityMap": [
                        {"key": "0", "value": {"type": "LINK", "data": {"url": "https://x.com/ChrisHKAI/articles"}}},
                        {
                            "key": "1",
                            "value": {
                                "type": "MEDIA",
                                "data": {
                                    "caption": "框架示意图",
                                    "mediaItems": [{"mediaId": "img-1", "mediaCategory": "DraftTweetImage"}],
                                },
                            },
                        },
                        {"key": "2", "value": {"type": "DIVIDER", "data": {}}},
                        {
                            "key": "3",
                            "value": {
                                "type": "MARKDOWN",
                                "data": {"markdown": "```python\nprint('hi')\n```"},
                            },
                        },
                        {"key": "4", "value": {"type": "TWEET", "data": {"tweetId": "2011827303962329458"}}},
                    ],
                },
            },
        },
    }


class XPostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lib = Library(Path(self.tmp.name) / "library")

    def test_url_parsing_and_canonical_dedup(self):
        variants = [
            "https://x.com/ChrisHKAI/status/2130989212077822130?a=_r2KaIXnHs_tJN4bVW0&s=19",
            "https://x.com/ChrisHKAI/article/2130989212077822130",
            "https://x.com/ChrisHKAI/articles/2130989212077822130?s=20",
            "https://twitter.com/chrishkai/article/2130989212077822130?s=19",
            "https://twitter.com/chrishkai/status/2130989212077822130",
            "https://mobile.x.com/ChrisHKAI/status/2130989212077822130/photo/1",
            "https://x.com/i/status/2130989212077822130",
            "https://x.com/i/web/status/2130989212077822130#section",
            "https://fxtwitter.com/ChrisHKAI/status/2130989212077822130",
        ]
        for url in variants:
            self.assertTrue(xpost.is_x_url(url), url)
            self.assertEqual(snapshot.canonical_url(url), "https://x.com/i/status/2130989212077822130", url)
        self.assertEqual(xpost.parse_url("https://x.com/ChrisHKAI/article/2130989212077822130"), ("status", "ChrisHKAI", "2130989212077822130"))
        self.assertEqual(snapshot.canonical_url("https://example.com/blog?p=1#top"), "https://example.com/blog?p=1")
        self.assertEqual(xpost.parse_url("https://x.com/i/article/2130887533617889280"), ("article_only", None, "2130887533617889280"))
        self.assertEqual(xpost.parse_url("https://x.com/ChrisHKAI"), ("unsupported", None, ""))
        self.assertIsNone(xpost.parse_url("https://example.com/ChrisHKAI/status/123"))

    def test_x_article_import_dedup_figures_and_no_nested_links(self):
        payload = _sample_article_payload()
        embed_payload = {
            "code": 200,
            "message": "OK",
            "tweet": {
                "id": "2011827303962329458",
                "url": "https://x.com/thedankoe/status/2011827303962329458",
                "author": {"name": "Dan Koe", "screen_name": "thedankoe"},
                "article": {"title": "How to sound articulate", "preview_text": "Original English essay."},
            },
        }
        cover_png = _png_bytes(400, 220, (30, 80, 140))
        chart_png = _png_bytes(360, 240, (140, 80, 30))
        avatar_png = _png_bytes(40, 40, (90, 90, 90))
        calls = []

        def fake_get(url, accept="*/*", timeout=60, limit=sources.MAX_PDF):
            calls.append(url)
            if url == "https://api.fxtwitter.com/ChrisHKAI/status/2130989212077822130":
                return json.dumps(payload).encode("utf-8"), "application/json", url
            if url == "https://api.fxtwitter.com/i/status/2011827303962329458":
                return json.dumps(embed_payload).encode("utf-8"), "application/json", url
            if url == "https://pbs.twimg.com/media/cover.png":
                return cover_png, "image/png", url
            if url == "https://pbs.twimg.com/media/chart.png":
                return chart_png, "image/png", url
            if url == "https://pbs.twimg.com/profile_images/avatar.png":
                return avatar_png, "image/png", url
            raise sources.SourceError(f"Unexpected URL: {url}")

        with patch.object(sources, "_get", side_effect=fake_get):
            ws, fresh = self.lib.import_reference(
                "https://x.com/ChrisHKAI/status/2130989212077822130?a=_r2KaIXnHs_tJN4bVW0&s=19",
                kind="auto",
            )
            self.assertTrue(fresh)
            # Never makes a direct request to x.com's JS shell
            self.assertFalse(any(u.startswith("https://x.com/") for u in calls))

            ws.apply_reader_ops([{"op": "paper_note", "body": "keep my note"}])
            before_calls = len(calls)
            dup, fresh2 = self.lib.import_reference("https://x.com/ChrisHKAI/article/2130989212077822130?s=20", kind="auto")
            self.assertFalse(fresh2)
            self.assertEqual(dup.id, ws.id)
            self.assertEqual(len(calls), before_calls)
            self.assertEqual(dup.load("reader")["paper_note"]["body"], "keep my note")

        paper = ws.load("paper")
        meta = paper["meta"]
        self.assertEqual(meta["source_type"], "web")
        self.assertEqual(meta["title_en"], "如何像聪明人一样清晰表达")
        self.assertEqual(meta["authors"], "Chris (@ChrisHKAI)")
        self.assertEqual(meta["date"], "2026-12-10")
        self.assertEqual(meta["year"], "2026")
        self.assertEqual(meta["venue"], "x.com")
        self.assertEqual(meta["url"], "https://x.com/ChrisHKAI/status/2130989212077822130")
        self.assertTrue((ws.root / "pages/web-cover.webp").is_file())

        source_html = (ws.root / "source.html").read_text(encoding="utf-8")
        doc = BeautifulSoup(source_html, "html.parser")
        # Duplicate leading title block skipped; only 1 h1 in document
        self.assertEqual(len(doc.find_all("h1")), 1)
        self.assertEqual([h.get_text() for h in doc.find_all("h2")], ["一、核心原则"])
        self.assertEqual([h.get_text() for h in doc.find_all("h3")], ["细节拆解"])
        self.assertEqual(len(doc.find_all("ul")), 1)
        self.assertEqual(len(doc.find_all("ol")), 1)
        self.assertEqual(len(doc.find_all("hr")), 1)
        self.assertIn("print('hi')", doc.find("pre").get_text())
        # Companion tweet commentary preserved without article URL
        lead = doc.select_one("blockquote.x-lead")
        self.assertIsNotNone(lead)
        self.assertIn("推荐一篇深度好文", lead.get_text())
        self.assertNotIn("/i/article/", lead.get_text())
        # Mention inside LINK entity never produces nested <a> tags
        for anchor in doc.find_all("a"):
            self.assertIsNone(anchor.find("a"))
        # Overlapping Bold + Italic rendered cleanly
        self.assertTrue(doc.find("strong"))
        self.assertTrue(doc.find("em"))
        # Embedded tweet card present and marked translate="no", excluded from web_runs
        card = doc.select_one(".x-embed-card")
        self.assertIsNotNone(card)
        self.assertEqual(card.get("translate"), "no")
        self.assertIn("How to sound articulate", card.get_text())
        all_runs = " ".join(r["en"] for b in paper["blocks"] for r in b.get("web_runs", []))
        self.assertNotIn("How to sound articulate", all_runs)
        self.assertNotIn("X 原文", all_runs)
        # Figures match cover + inline image (2 figures), excluding 40x40 avatar
        figures = [b for b in paper["blocks"] if b["type"] == "figure"]
        self.assertEqual(len(figures), 2)
        self.assertEqual(figures[0]["caption_en"], "")
        for fig in figures:
            self.assertTrue(fig["src"].startswith("figures/"))
            self.assertTrue((ws.root / fig["src"]).is_file())
        content_imgs = [img for img in doc.find_all("img") if not (str(img.get("width", "")).isdigit() and int(img["width"]) <= 150)]
        self.assertEqual(len(content_imgs), len(figures))
        article_el = doc.select_one("article.x-article[data-x-article='1']")
        self.assertIsNotNone(article_el)
        self.assertIn('[data-easyread-theme="dark"]', source_html)

    def test_article_url_implicit_headings_multiline_lead_and_continued_ordered_list(self):
        payload = {
            "code": 200,
            "message": "OK",
            "tweet": {
                "id": "2127233446582091963",
                "url": "https://x.com/ChrisHKAI/status/2127233446582091963",
                "text": "第一行推荐语\n第二行补充说明 https://x.com/i/article/2127218354444447744 https://t.co/abc123",
                "created_timestamp": 1796006950,
                "author": {"name": "Chris", "screen_name": "ChrisHKAI"},
                "article": {
                    "id": "2127218354444447744",
                    "created_at": "2026-11-30T02:49:10.000Z",
                    "title": "独立思考测试长文",
                    "content": {
                        "blocks": [
                            {"type": "unstyled", "text": "一、先立假设再行动", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "ordered-list-item", "text": "第一问：是否先立假设？", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "ordered-list-item", "text": "第二问：是辅助还是外包？", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "unstyled", "text": "两条路都可以，只要自己清楚。", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "ordered-list-item", "text": "第三问：什么前提会让结论翻车？", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "unstyled", "text": "二、“反正过两年模型更强，我还费这劲干嘛？”", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "ordered-list-item", "text": "新章节重新从 1 开始。", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                            {"type": "unstyled", "text": "一、这是一句很长的普通正文句子，并且以句号结尾。", "inlineStyleRanges": [], "entityRanges": [], "data": {}},
                        ],
                        "entityMap": [],
                    },
                },
            },
        }

        def fake_get(url, accept="*/*", timeout=60, limit=sources.MAX_PDF):
            self.assertEqual(url, "https://api.fxtwitter.com/ChrisHKAI/status/2127233446582091963")
            return json.dumps(payload).encode("utf-8"), "application/json", url

        with patch.object(sources, "_get", side_effect=fake_get):
            ws, fresh = self.lib.import_reference("https://x.com/ChrisHKAI/article/2127233446582091963", kind="auto")
        self.assertTrue(fresh)
        doc = BeautifulSoup((ws.root / "source.html").read_text(encoding="utf-8"), "html.parser")
        lead_ps = [p.get_text() for p in doc.select("blockquote.x-lead p")]
        self.assertEqual(lead_ps, ["第一行推荐语", "第二行补充说明"])
        h2s = [h.get_text() for h in doc.find_all("h2")]
        self.assertEqual(h2s, ["一、先立假设再行动", "二、“反正过两年模型更强，我还费这劲干嘛？”"])
        ols = doc.find_all("ol")
        self.assertEqual(len(ols), 3)
        self.assertIsNone(ols[0].get("start"))
        self.assertEqual(ols[1].get("start"), "3")
        self.assertIsNone(ols[2].get("start"))
        note = doc.select_one("p.x-list-note")
        self.assertIsNotNone(note)
        self.assertEqual(note.get_text(), "两条路都可以，只要自己清楚。")

    def test_short_note_tweet_with_photo_and_quote(self):
        payload = {
            "code": 200,
            "message": "OK",
            "tweet": {
                "id": "1900000000000000001",
                "url": "https://x.com/alice/status/1900000000000000001",
                "text": "Short insight about attention mechanisms https://arxiv.org/abs/1706.03762",
                "created_timestamp": 1765324800,
                "author": {"name": "Alice", "screen_name": "alice"},
                "media": {
                    "photos": [{"url": "https://pbs.twimg.com/media/diagram.png", "altText": "Attention diagram"}]
                },
                "quote": {
                    "id": "1899999999999999999",
                    "url": "https://x.com/bob/status/1899999999999999999",
                    "text": "Quoted post text",
                    "author": {"name": "Bob", "screen_name": "bob"},
                },
            },
        }
        png = _png_bytes(300, 200)

        def fake_get(url, accept="*/*", timeout=60, limit=sources.MAX_PDF):
            if "api.fxtwitter.com" in url:
                return json.dumps(payload).encode("utf-8"), "application/json", url
            return png, "image/png", url

        with patch.object(sources, "_get", side_effect=fake_get):
            ws, fresh = self.lib.import_reference("https://x.com/alice/status/1900000000000000001", kind="web")
        self.assertTrue(fresh)
        paper = ws.load("paper")
        title = paper["meta"]["title_en"]
        para_blocks = [b for b in paper["blocks"] if b["type"] == "para"]
        self.assertEqual(len(para_blocks), 2)
        # Body paragraph must differ from title_en so render.js never hides single-line posts
        self.assertTrue(all(b["en"].strip() != title.strip() for b in para_blocks))
        self.assertIn("Short insight about attention mechanisms", para_blocks[0]["en"])
        self.assertEqual(para_blocks[1]["en"], "Attention diagram")
        self.assertEqual(len([b for b in paper["blocks"] if b["type"] == "figure"]), 1)
        doc = BeautifulSoup((ws.root / "source.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(doc.select_one("p a")["href"], "https://arxiv.org/abs/1706.03762")
        self.assertIn("Quoted post text", doc.select_one(".x-embed-card").get_text())

    def test_error_handling_and_pdf_kind(self):
        with self.assertRaises(ValueError) as ctx:
            self.lib.import_reference("https://x.com/i/article/2130887533617889280", kind="auto")
        self.assertIn("/status/", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx2:
            self.lib.import_reference("https://x.com/ChrisHKAI", kind="web")
        self.assertIn("/status/", str(ctx2.exception))

        with patch.object(sources, "_get") as mocked_get:
            with self.assertRaises(sources.SourceError):
                self.lib.import_reference("https://x.com/ChrisHKAI/status/2130989212077822130", kind="pdf")
            mocked_get.assert_not_called()

        net_err = public_network.NetworkError("Private, loopback, link-local and reserved import addresses are blocked")
        wrapped = sources.SourceError("blocked")
        wrapped.__cause__ = net_err
        with patch.object(sources, "_get", side_effect=wrapped):
            with self.assertRaises(sources.SourceError) as ctx3:
                xpost.fetch("https://x.com/ChrisHKAI/status/2130989212077822130")
        self.assertEqual(public_imports.failure(ctx3.exception)["code"], "import_network_rejected")


if __name__ == "__main__":
    unittest.main()
