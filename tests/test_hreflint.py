from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hreflint.checks import Options, run_checks
from hreflint.cli import main
from hreflint.indexnow import build_payloads, find_key, sitemap_urls
from hreflint.page import Site, display_width, normalize_path, parse_page

ORIGIN = "https://example.com"
DESCRIPTION = "{} description that is long enough to satisfy the default lower limit of one hundred characters in total."


def html(path="/", lang="en", title=None, description=None, h1="<h1>Heading</h1>", alternates=None, body="", head=""):
    if alternates is None:
        alternates = {"en": "/", "de": "/de/", "x-default": "/"}
    links = "".join(f'<link rel="alternate" hreflang="{c}" href="{ORIGIN}{p}">' for c, p in alternates.items())
    return (f'<!doctype html><html lang="{lang}"><head><title>{title or "Title " + path}</title>'
            f'<meta name="description" content="{description or DESCRIPTION.format(path)}">'
            f'<link rel="canonical" href="{ORIGIN}{path}">{links}{head}</head><body>{h1}{body}</body></html>')


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("index.html", html())
        self.write("de/index.html", html("/de/", "de"))

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def rules(self, file=None, **options):
        issues = run_checks(Site.load(self.root), Options(**options))
        return {i.rule for i in issues if file in (None, i.file)}

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()


class ParsingTests(unittest.TestCase):
    def test_width(self):
        self.assertEqual(display_width("abc"), 3)
        self.assertEqual(display_width("日本"), 4)
        self.assertEqual(display_width("a\u200fb"), 2)

    def test_same_key_for_url_styles(self):
        for path in ("/a", "/a/", "/a.html", "/a/index.html"):
            self.assertEqual(normalize_path(path), "/a")
        self.assertEqual(normalize_path("/index.html"), "/")

    def test_svg_title_is_not_page_title(self):
        page = parse_page("<title>Real</title><svg><title>Icon</title></svg>", "index.html")
        self.assertEqual(page.titles, ["Real"])

    def test_nested_h1_and_entities(self):
        self.assertEqual(parse_page("<h1>A <b>&amp;</b>\n B</h1>", "x.html").h1, ["A & B"])


class CheckTests(Case):
    def test_clean_site(self):
        self.assertEqual(self.rules(), set())

    def test_empty_head(self):
        self.write("bad.html", "<html><body></body></html>")
        self.assertEqual(self.rules("bad.html"), {
            "title-missing", "description-missing", "h1-count", "lang-missing", "canonical-missing"})

    def test_lengths(self):
        self.write("index.html", html(title="x" * 61, description="short"))
        self.assertEqual(self.rules(), {"title-long", "description-length"})
        self.assertEqual(self.rules(title_max=61, description_min=1), set())

    def test_cjk_title_counts_double(self):
        self.write("index.html", html(title="語" * 31))
        self.assertEqual(self.rules(), {"title-long"})

    def test_duplicates(self):
        self.write("a.html", html("/a", title="Title /", description=DESCRIPTION.format("/"), alternates={}))
        self.assertEqual(self.rules(), {"title-duplicate", "description-duplicate"})

    def test_two_h1(self):
        self.write("index.html", html(h1="<h1>A</h1><h1>B</h1>"))
        self.assertEqual(self.rules(), {"h1-count"})

    def test_missing_return_link(self):
        self.write("de/index.html", html("/de/", "de", alternates={"de": "/de/", "x-default": "/de/"}))
        self.assertEqual(self.rules("index.html"), {"hreflang-no-return"})

    def test_self_and_x_default(self):
        self.write("index.html", html(alternates={"de": "/de/"}))
        self.assertEqual(self.rules("index.html"), {"hreflang-self", "hreflang-x-default"})

    def test_broken_target_and_invalid_code(self):
        self.write("index.html", html(alternates={
            "en": "/", "de": "/de/", "x-default": "/", "fr": "/fr/", "en-UK": "/"}))
        self.assertEqual(self.rules("index.html"), {"hreflang-broken", "hreflang-invalid"})

    def test_valid_codes(self):
        self.write("index.html", html(alternates={
            "en": "/", "en-GB": "/", "x-default": "/", "de": "/de/", "de-AT": "/de/"}))
        self.assertEqual(self.rules("index.html"), set())

    def test_language_mismatch(self):
        self.write("de/index.html", html("/de/", "fr"))
        self.assertEqual(self.rules(), {"hreflang-lang-mismatch"})

    def test_canonical(self):
        self.write("a.html", html("/", alternates={}))
        self.assertEqual(self.rules("a.html"), {"canonical-elsewhere"})
        self.write("a.html", html("/nope", alternates={}))
        self.assertEqual(self.rules("a.html"), {"canonical-broken"})

    def test_links(self):
        self.write("file.pdf", "x")
        good = "".join(f'<a href="{h}">x</a>' for h in (
            "/de", "de/", "/de/index.html", "/file.pdf?x=1", "#top", "mailto:a@b.c", "https://other.com/x", ORIGIN))
        self.write("index.html", html(body=good))
        self.assertEqual(self.rules(), set())
        self.write("index.html", html(body='<a href="/api/x">x</a>'))
        self.assertEqual(self.rules(), {"link-broken"})
        self.assertEqual(self.rules(ignore_links=("/api/*",)), set())

    def test_image_alt(self):
        self.write("index.html", html(body='<img src="a.png"><img src="b.png" alt="">'))
        self.assertEqual(self.rules(), {"image-alt"})

    def test_noindex_404_and_redirect_are_skipped(self):
        self.write("404.html", "<h1>Lost</h1>")
        self.write("hidden.html", '<meta name="robots" content="noindex, follow">')
        self.write("old.html", '<meta http-equiv="refresh" content="0; url=/de/">')
        self.assertEqual(self.rules(), set())


class CliTests(Case):
    def test_exit_codes(self):
        self.assertEqual(self.cli("check", self.root)[0], 0)
        self.write("index.html", html(title="x" * 70))
        self.assertEqual(self.cli("check", self.root)[0], 0)
        self.assertEqual(self.cli("check", self.root, "--strict")[0], 1)
        self.assertEqual(self.cli("check", self.root, "--strict", "--disable", "title-long")[0], 0)
        self.assertEqual(self.cli("check", self.root / "none")[0], 2)

    def test_json_and_github(self):
        self.write("index.html", html(h1=""))
        code, out, _ = self.cli("check", self.root, "--format", "json")
        self.assertEqual((code, json.loads(out)["errors"]), (1, 1))
        self.assertIn("title=h1-count::", self.cli("check", self.root, "--format", "github")[1])


class IndexNowTests(Case):
    def setUp(self):
        super().setUp()
        self.write("sitemap-0.xml", '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                   f"<url><loc>{ORIGIN}/</loc><lastmod>2026-01-10</lastmod></url>"
                   f"<url><loc>{ORIGIN}/de/</loc><lastmod>2026-02-10T08:00:00Z</lastmod></url></urlset>")

    def test_urls_and_since(self):
        self.assertEqual(len(sitemap_urls(self.root)), 2)
        self.assertEqual(sitemap_urls(self.root, "2026-02-01"), [f"{ORIGIN}/de/"])

    def test_key_file(self):
        self.write("robots.txt", "User-agent: *")
        self.assertIsNone(find_key(self.root))
        self.write("abcdef123456.txt", "abcdef123456\n")
        self.assertEqual(find_key(self.root), "abcdef123456")

    def test_payload_rejects_mixed_hosts(self):
        with self.assertRaises(ValueError):
            build_payloads(["https://a.com/", "https://b.com/"], "abcdef123456")

    def test_dry_run_sends_nothing(self):
        with mock.patch("hreflint.cli.submit") as submit:
            code, out, _ = self.cli("indexnow", self.root, "--dry-run")
        submit.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("nothing sent", out)

    def test_submit(self):
        with mock.patch("hreflint.cli.submit", return_value=200) as submit:
            code, _, _ = self.cli("indexnow", self.root, "--key", "abcdef123456")
        self.assertEqual(code, 0)
        self.assertEqual(submit.call_args.args[0]["host"], "example.com")


if __name__ == "__main__":
    unittest.main()
