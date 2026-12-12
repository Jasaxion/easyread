import unittest
from unittest.mock import patch

from easyread.pdf import sources


class PageMetaTest(unittest.TestCase):
    def test_apostrophes_and_quotes_inside_content_are_kept(self):
        page = """
        <meta name="citation_title" content="Don't Stop Pretraining: Adapt Language Models to Domains and Tasks">
        <meta name="citation_author" content="O'Brien, Sean">
        <meta content='Say "hi" to transformers' property='og:title'>
        """
        tags = sources._page_meta(page)
        self.assertEqual(tags["citation_title"], ["Don't Stop Pretraining: Adapt Language Models to Domains and Tasks"])
        self.assertEqual(tags["citation_author"], ["O'Brien, Sean"])
        self.assertEqual(tags["og:title"], ['Say "hi" to transformers'])

    def test_entities_and_attribute_order(self):
        page = """
        <meta name="citation_pdf_url" content="https://example.org/paper.pdf?a=1&amp;b=2">
        <meta content="Attention Is All You Need" name="citation_title">
        """
        tags = sources._page_meta(page)
        self.assertEqual(tags["citation_pdf_url"], ["https://example.org/paper.pdf?a=1&b=2"])
        self.assertEqual(tags["citation_title"], ["Attention Is All You Need"])


class DirectAndPagePdfTest(unittest.TestCase):
    def test_huggingface_and_github_blob_pdf_urls_rewrite_to_raw_download(self):
        cases = (
            (
                "https://huggingface.co/datasets/xlangai/RoboWild/blob/main/RoboWild.pdf",
                "https://huggingface.co/datasets/xlangai/RoboWild/resolve/main/RoboWild.pdf",
                "RoboWild.pdf",
            ),
            (
                "https://hf.co/org/model/blob/refs/pr/2/paper.pdf?download=true",
                "https://hf.co/org/model/resolve/refs/pr/2/paper.pdf",
                "paper.pdf",
            ),
            (
                "https://github.com/org/repo/blob/main/docs/paper.pdf",
                "https://github.com/org/repo/raw/main/docs/paper.pdf",
                "paper.pdf",
            ),
        )
        for source_url, expected_download, expected_name in cases:
            with self.subTest(url=source_url):
                fetched = []

                def fake_get(url, accept="*/*", timeout=60, limit=sources.MAX_PDF):
                    fetched.append(url)
                    return b"%PDF-1.5\nfixture", "application/pdf", url

                with patch.object(sources, "_get", side_effect=fake_get):
                    data, name, meta = sources.fetch(source_url)
                self.assertEqual(fetched, [expected_download])
                self.assertTrue(data.startswith(b"%PDF"))
                self.assertEqual(name, expected_name)
                self.assertEqual(meta["url"], source_url)

    def test_from_page_skips_self_canonical_and_non_pdf_candidates(self):
        page_url = "https://example.org/view/paper.pdf"
        html_body = (
            b'<html><head>'
            b'<link rel="canonical" href="https://example.org/view/paper.pdf">'
            b'<meta property="og:title" content="Example Paper">'
            b'</head><body>'
            b'<a href="/commits/main/paper.pdf">History</a>'
            b'<a href="/preview/paper.pdf">Preview</a>'
            b'<a href="/files/download/paper.pdf?download=true">Download</a>'
            b'</body></html>'
        )
        requested = []

        def fake_get(url, accept="*/*", timeout=60, limit=sources.MAX_PDF):
            requested.append(url)
            if url == page_url:
                return html_body, "text/html; charset=utf-8", page_url
            if url.endswith("/preview/paper.pdf") or "/commits/" in url:
                return b"<html>not a pdf</html>", "text/html", url
            if url == "https://example.org/files/download/paper.pdf?download=true":
                return b"%PDF-1.5\nreal-pdf", "application/pdf", url
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(sources, "_get", side_effect=fake_get):
            data, name, meta = sources._from_page(page_url)
        self.assertEqual(
            requested,
            [
                page_url,
                "https://example.org/preview/paper.pdf",
                "https://example.org/files/download/paper.pdf?download=true",
            ],
        )
        self.assertTrue(data.startswith(b"%PDF-1.5"))
        self.assertEqual(name, "paper.pdf")
        self.assertEqual(meta["title_en"], "Example Paper")
        self.assertEqual(meta["url"], page_url)


if __name__ == "__main__":
    unittest.main()
