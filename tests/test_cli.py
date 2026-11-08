"""CLI behaviour: offline mode must work with an empty vault, and never reach the network."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from research_loop import cli


def run_cli(argv):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        rc = cli.main(argv)
    return rc, buffer.getvalue()


class TestOfflineCli(unittest.TestCase):
    def test_empty_vault_stays_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = run_cli(["research", "--topic", "nothing-here", "--corpus", tmp,
                               "--offline", "--max-rounds", "1"])
            self.assertEqual(rc, 0)
            report = json.loads(out)
            self.assertEqual(report["vault_hits"], 0)
            self.assertEqual(report["fetched"], 0)
            self.assertEqual(report["pages_written"], 2)

    def test_offline_backend_never_raises(self):
        self.assertEqual(cli.OfflineBackend().search("anything"), [])

    def test_second_offline_run_appends_only_the_changed_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_cli(["research", "--topic", "alpha", "--corpus", tmp, "--offline",
                     "--max-rounds", "1", "--max-pages", "5"])
            rc, out = run_cli(["research", "--topic", "alpha", "--corpus", tmp, "--offline",
                               "--max-rounds", "1", "--max-pages", "5"])
            self.assertEqual(rc, 0)
            report = json.loads(out)
            self.assertEqual(report["pages_skipped"], 1)
            self.assertEqual(report["pages_written"], 1)

    def test_index_holds_both_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_cli(["research", "--topic", "alpha", "--corpus", tmp, "--offline",
                     "--max-rounds", "1", "--max-pages", "5"])
            index = (pathlib.Path(tmp) / "index.md").read_text()
            self.assertIn("[[Source: alpha (round 1)]]", index)
            self.assertIn("[[Research: alpha]]", index)


if __name__ == "__main__":
    unittest.main()
