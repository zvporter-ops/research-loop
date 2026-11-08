"""Tests for research-loop. All offline: the search backend and fetcher are injected."""

import json
import pathlib
import tempfile
import unittest

from research_loop import loop, net, store


class FakeBackend(net.SearchBackend):
    def __init__(self, mapping):
        self.mapping = mapping
        self.queries = []

    def search(self, query, limit=10):
        self.queries.append(query)
        return [{"url": url, "title": title} for url, title in self.mapping.get(query, [])][:limit]


class FakeFetcher:
    """Callable fetcher; a class rather than a function so ``.calls`` survives rebinding."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append(url)
        if url in self.pages:
            title, text = self.pages[url]
            return {"url": url, "ok": True, "status": 200, "error": "",
                    "title": title, "text": text, "bytes": len(text)}
        return {"url": url, "ok": False, "status": 404, "error": "HTTP 404",
                "text": "", "title": "", "bytes": 0}


class TestUrls(unittest.TestCase):
    def test_tracking_parameters_are_stripped(self):
        self.assertEqual(net.canonical_url("https://Example.com/Path/?utm_source=x&id=7#frag"),
                         "https://example.com/Path?id=7")

    def test_trailing_slash_is_normalised(self):
        self.assertEqual(net.canonical_url("https://a.com/x/"), net.canonical_url("https://a.com/x"))

    def test_redirect_wrapper_is_unwrapped(self):
        wrapped = "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage&rut=abc"
        self.assertEqual(net.unwrap_redirect(wrapped), "https://example.com/page")

    def test_plain_url_is_unchanged(self):
        self.assertEqual(net.unwrap_redirect("https://example.com/page"),
                         "https://example.com/page")


class TestSanitize(unittest.TestCase):
    def test_tags_and_scripts_are_removed(self):
        document = ("<html><head><title>T</title><script>evil()</script></head>"
                    "<body><p>Hello <b>world</b></p></body></html>")
        text = net.sanitize(document)
        self.assertNotIn("evil()", text)
        self.assertIn("Hello", text)
        self.assertIn("world", text)

    def test_wikilink_delimiters_are_escaped(self):
        text = net.sanitize("<p>see [[secret]] and ]] too</p>")
        self.assertNotIn("[[secret]]", text)
        self.assertIn("\\[\\[secret\\]\\]", text)

    def test_char_cap_is_applied(self):
        self.assertEqual(len(net.sanitize("<p>%s</p>" % ("x" * 500), max_chars=50)), 50)

    def test_title_is_extracted(self):
        self.assertEqual(net.page_title("<title>  A Page  </title>"), "A Page")

    def test_missing_title_is_empty(self):
        self.assertEqual(net.page_title("<p>no title</p>"), "")


class TestStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rl-store-")
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_slugify(self):
        self.assertEqual(store.slugify("A Topic: With / Punctuation!"), "a-topic-with-punctuation")
        self.assertEqual(store.slugify(""), "untitled")

    def test_colon_in_title_is_quoted(self):
        self.assertIn('title: "A: B"', store.frontmatter("A: B"))

    def test_page_is_created_once(self):
        first = store.write_page(self.root, "sources", "Source: X", "body one")
        self.assertEqual(first["action"], "created")
        second = store.write_page(self.root, "sources", "Source: X", "body two")
        self.assertEqual(second["action"], "appended")
        text = first["path"].read_text()
        self.assertIn("body one", text)
        self.assertIn("body two", text)

    def test_identical_body_is_skipped(self):
        store.write_page(self.root, "sources", "Source: X", "body one")
        again = store.write_page(self.root, "sources", "Source: X", "body one")
        self.assertEqual(again["action"], "skipped")
        self.assertEqual(again["path"].read_text().count("body one"), 1)

    def test_append_is_dated(self):
        store.write_page(self.root, "sources", "S", "one", today="2026-01-01")
        result = store.write_page(self.root, "sources", "S", "two", today="2026-02-02")
        self.assertIn("## Update 2026-02-02", result["path"].read_text())

    def test_find_existing_searches_all_categories(self):
        store.write_page(self.root, "concepts", "Thing", "body")
        self.assertIsNotNone(store.find_existing(self.root, "thing"))

    def test_index_row_is_added_once(self):
        self.assertTrue(store.update_index(self.root, "Page A", "summary", section="Research"))
        self.assertFalse(store.update_index(self.root, "Page A", "summary", section="Research"))
        self.assertEqual((self.root / "index.md").read_text().count("[[Page A]]"), 1)

    def test_index_row_is_scoped_to_its_section(self):
        index = self.root / "index.md"
        index.write_text("# Index\n\n## Other\n\n| Page | Summary | Updated |\n|---|---|---|\n"
                         "| [[Page A]] | elsewhere | 2026-01-01 |\n")
        self.assertTrue(store.update_index(self.root, "Page A", "here", section="Research"))
        self.assertEqual(index.read_text().count("[[Page A]]"), 2)

    def test_index_creates_the_section(self):
        store.update_index(self.root, "P", "s", section="Research")
        text = (self.root / "index.md").read_text()
        self.assertIn("## Research", text)
        self.assertIn("| Page | Summary | Updated |", text)

    def test_index_row_appends_after_the_last_row(self):
        index = self.root / "index.md"
        index.write_text("# Index\n\n## Research\n\n| Page | Summary | Updated |\n|---|---|---|\n"
                         "| [[One]] | a | 2026-01-01 |\n")
        store.update_index(self.root, "Two", "b", section="Research")
        lines = index.read_text().splitlines()
        self.assertEqual(lines[7], "| [[Two]] | b | %s |" % store.datetime.date.today().isoformat())


class TestVaultSearch(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rl-vault-")
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_substring_is_not_a_hit(self):
        (self.root / "partial.md").write_text("this is a partial answer")
        self.assertEqual(loop.vault_search(self.root, "art"), [])

    def test_real_hit_is_ranked_by_count(self):
        (self.root / "a.md").write_text("art once")
        (self.root / "b.md").write_text("art art art")
        hits = loop.vault_search(self.root, "art")
        self.assertEqual(hits[0]["path"], "b.md")
        self.assertEqual(hits[0]["hits"], 3)

    def test_index_is_not_searched(self):
        (self.root / "index.md").write_text("art")
        self.assertEqual(loop.vault_search(self.root, "art"), [])


class TestLoop(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rl-loop-")
        self.root = pathlib.Path(self._tmp.name)
        self.pages = {
            "https://a.com/one": ("One", "alpha body"),
            "https://b.com/two": ("Two", "beta body"),
            "https://c.com/three": ("Three", "gamma body"),
        }

    def tearDown(self):
        self._tmp.cleanup()

    def test_first_round_prefers_the_vault(self):
        (self.root / "note.md").write_text("alpha appears here")
        backend = FakeBackend({"alpha overview": [("https://a.com/one", "One")]})
        fetcher = FakeFetcher(self.pages)
        report = loop.run("alpha", self.root, backend=backend, fetcher=fetcher, max_rounds=1)
        self.assertEqual(backend.queries, [])
        self.assertEqual(fetcher.calls, [])
        self.assertEqual(report["vault_hits"], 1)

    def test_rounds_actually_run(self):
        backend = FakeBackend({
            "alpha": [("https://a.com/one", "One")],
            "alpha One": [("https://b.com/two", "Two")],
            "alpha Two": [("https://c.com/three", "Three")],
        })
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=3, max_pages=15)
        self.assertEqual(report["rounds"], 3)
        self.assertEqual(report["urls_seen"], 3)
        self.assertEqual(report["rounds_log"][1]["queries"], ["alpha One"])
        self.assertEqual(report["rounds_log"][2]["queries"], ["alpha Two"])

    def test_loop_stops_when_no_new_urls_arrive(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")],
                               "alpha One": [("https://a.com/one", "One")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=5)
        self.assertEqual(report["rounds"], 2)
        self.assertIn("no new sources", report["rounds_log"][-1]["note"])

    def test_loop_stops_when_no_followup_queries_exist(self):
        backend = FakeBackend({"alpha": [("https://missing.com/x", "")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=5)
        self.assertEqual(report["rounds"], 2)
        self.assertIn("no follow-up queries", report["rounds_log"][-1]["note"])

    def test_queries_are_used_once(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        loop.run("alpha", self.root, backend=backend,
                 fetcher=FakeFetcher(self.pages), max_rounds=3)
        self.assertEqual(len(backend.queries), len(set(backend.queries)))

    def test_duplicate_urls_are_not_refetched(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")],
                               "alpha One": [("https://a.com/one?utm_source=x", "One")]})
        fetcher = FakeFetcher(self.pages)
        report = loop.run("alpha", self.root, backend=backend, fetcher=fetcher, max_rounds=2)
        self.assertEqual(fetcher.calls, ["https://a.com/one"])
        self.assertEqual(report["urls_seen"], 1)

    def test_pages_are_written_and_indexed(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=1, today="2026-01-01")
        self.assertEqual(report["pages_written"], 2)
        index = (self.root / "index.md").read_text()
        self.assertIn("[[Source: alpha (round 1)]]", index)
        self.assertIn("[[Research: alpha]]", index)

    def test_second_run_skips_the_source_page(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        fetcher = FakeFetcher(self.pages)
        loop.run("alpha", self.root, backend=backend, fetcher=fetcher, max_rounds=1,
                 today="2026-01-01")
        second = loop.run("alpha", self.root, backend=backend, fetcher=fetcher, max_rounds=1,
                          today="2026-01-01")
        # The source page is byte-identical, so it is skipped; the synthesis page now sees the
        # vault evidence created by the first run, so its body differs and is appended.
        self.assertEqual(second["pages_skipped"], 1)
        self.assertEqual(second["pages_written"], 1)
        self.assertEqual((self.root / "index.md").read_text().count("[[Research: alpha]]"), 1)

    def test_synthesis_page_does_not_claim_analysis(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        loop.run("alpha", self.root, backend=backend, fetcher=FakeFetcher(self.pages),
                 max_rounds=1, today="2026-01-01")
        text = (self.root / "questions" / "research-alpha.md").read_text()
        self.assertIn("No synthesis was generated", text)

    def test_fetch_failures_are_counted(self):
        backend = FakeBackend({"alpha": [("https://missing.com/x", "X")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=1)
        self.assertEqual(report["fetch_failures"], 1)
        self.assertEqual(report["fetched"], 1)

    def test_page_budget_covers_the_synthesis_page(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")],
                               "alpha One": [("https://b.com/two", "Two")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=5, max_pages=1)
        self.assertEqual(report["pages_written"], 1)
        self.assertTrue((self.root / "questions" / "research-alpha.md").exists())
        self.assertFalse((self.root / "sources" / "source-alpha-round-1.md").exists())

    def test_dry_run_writes_nothing(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=1, dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["pages_written"], 0)
        self.assertEqual(list(self.root.rglob("*.md")), [])

    def test_report_is_json_serialisable(self):
        backend = FakeBackend({"alpha": [("https://a.com/one", "One")]})
        report = loop.run("alpha", self.root, backend=backend,
                          fetcher=FakeFetcher(self.pages), max_rounds=1)
        self.assertIsInstance(json.dumps(report), str)


class TestCli(unittest.TestCase):
    def test_offline_run_reports_without_network(self):
        from research_loop.cli import main
        import contextlib, io
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "note.md").write_text("alpha note")
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                rc = main(["research", "--topic", "alpha", "--corpus", str(root), "--offline",
                           "--max-rounds", "1", "--dry-run"])
            self.assertEqual(rc, 0)
            report = json.loads(buffer.getvalue())
            self.assertTrue(report["dry_run"])
            self.assertEqual(report["vault_hits"], 1)


if __name__ == "__main__":
    unittest.main()
