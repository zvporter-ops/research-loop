"""Command line interface for research-loop."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__, net
from .loop import run


class OfflineBackend(net.SearchBackend):
    """A backend that never touches the network. ``--offline`` must not raise when the vault is empty."""

    def search(self, query, limit=10):
        return []


def _cmd_research(args):
    backend = None
    fetcher = net.fetch
    if args.offline:
        backend = OfflineBackend()
        fetcher = lambda url: {"url": url, "ok": False, "status": None,
                               "error": "offline", "text": "", "title": "", "bytes": 0}
    elif args.insecure:
        print("warning: TLS verification disabled — any certificate will be accepted", file=sys.stderr)
        backend = net.DuckDuckGoBackend(verify=False)
        fetcher = lambda url: net.fetch(url, verify=False)

    report = run(args.topic, args.corpus, queries=args.query or None,
                 max_rounds=args.max_rounds, max_pages=args.max_pages,
                 backend=backend, fetcher=fetcher, dry_run=args.dry_run)
    print(json.dumps(report, indent=2))
    return 0


def _cmd_search(args):
    hits = net.search([args.query], backend=net.DuckDuckGoBackend(verify=not args.insecure),
                      limit_per_query=args.limit)
    for hit in hits:
        print("%s\t%s" % (hit["canonical"], hit["title"]))
    print("%d hits" % len(hits), file=sys.stderr)
    return 0 if hits else 1


def build_parser():
    parser = argparse.ArgumentParser(
        prog="research-loop",
        description="Bounded vault-first research: search, fetch, sanitise, file, index.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    research = sub.add_parser("research", help="run the loop for a topic")
    research.add_argument("--topic", required=True)
    research.add_argument("--corpus", required=True, help="markdown corpus root")
    research.add_argument("--query", action="append",
                          help="search query to use in every round (repeatable)")
    research.add_argument("--max-rounds", type=int, default=3)
    research.add_argument("--max-pages", type=int, default=15)
    research.add_argument("--dry-run", action="store_true", help="report without writing")
    research.add_argument("--offline", action="store_true", help="vault search only, no network")
    research.add_argument("--insecure", action="store_true",
                          help="disable TLS verification (prints a warning)")
    research.set_defaults(func=_cmd_research)

    probe = sub.add_parser("search", help="probe a search backend and print hits")
    probe.add_argument("--query", required=True)
    probe.add_argument("--limit", type=int, default=10)
    probe.add_argument("--insecure", action="store_true")
    probe.set_defaults(func=_cmd_search)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except RuntimeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
