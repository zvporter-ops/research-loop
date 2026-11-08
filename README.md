# research-loop

Bounded, vault-first research over a markdown corpus: search, fetch, sanitise, file, index.

This is the deterministic half of a research pipeline. It does not generate analysis — the
synthesis page it writes says so explicitly. What it does is gather evidence, keep it out of your
existing notes, and account for every page it touched.

```
research-loop research --topic "attention residue" --corpus ~/notes --max-rounds 3
```

## What it guarantees

| Guarantee | Why it exists |
|---|---|
| Vault is searched before the web | Local notes are cheaper and usually more specific than a search result |
| Word-boundary matching | The script this replaces matched `art` inside `partial` |
| One URL counted once | Tracking parameters (`utm_*`, `fbclid`, …) are stripped before dedupe |
| Rounds actually run | The original loop ended with an unconditional `break`, so `max_rounds` did nothing |
| Each round asks new questions | Round *n* derives follow-up queries from round *n-1* titles; re-running identical queries cannot find anything new |
| Existing pages are never overwritten | Writes return `created` / `appended` / `skipped`; repeats are appended under a dated heading or skipped verbatim |
| TLS verification is on | The original set `CERT_NONE`; opting out needs an explicit `--insecure` and prints a warning |
| Reads are bounded | Byte cap on fetch, character cap on text |
| Every page is in the index | Index rows are scoped to their section and deduplicated there |

## Install

```bash
python -m pip install -e .
python -m unittest discover -s tests
```

No third-party dependencies. Python 3.9+.

## Usage

```bash
# gather sources for a topic (vault first, then web, up to 3 rounds)
research-loop research --topic "interoception" --corpus ~/notes

# show what would be written, without writing
research-loop research --topic "interoception" --corpus ~/notes --dry-run

# vault only, no network
research-loop research --topic "interoception" --corpus ~/notes --offline

# probe the built-in search backend
research-loop search --query "interoception research" --limit 5
```

`research` prints a JSON report:

```json
{
  "rounds": 2,
  "vault_hits": 4,
  "urls_seen": 6,
  "fetched": 6,
  "fetch_failures": 1,
  "pages_written": 3,
  "pages_skipped": 0,
  "rounds_log": [{"round": 1, "queries": ["interoception"], "new_urls": 3, "fetched": 3}]
}
```

## Layout

```
research_loop/
  net.py     canonical URLs, redirect unwrapping, bounded fetch, HTML→text
  store.py   slugging, frontmatter, non-destructive page writes, section-scoped index
  loop.py    vault search, round planning, follow-up queries, accounting
  cli.py     research / search commands
```

## Design notes

**The search backend is injected.** `DuckDuckGoBackend` scrapes the HTML endpoint, which is
fragile by nature — the endpoint can change, and scraping may violate a provider's terms. Subclass
`SearchBackend` and pass your own to `run(..., backend=...)`. All tests use a fake backend and a
fake fetcher; one test class exercises a real socket against a local HTTP server, and nothing in
the suite touches the public internet.

**Fetching is not a reader.** `sanitize` strips scripts, styles and tags, but leaves navigation and
boilerplate. Treat output as quotable evidence, not as an article. A readability pass is the
obvious next step.

**Pages are evidence, not conclusions.** The synthesis page lists what was found and states that no
analysis was generated. Wiring a model in is a deliberate, separate step — and one that should
record which model and prompt produced what.

## Licence

MIT © 2026 Zachary Porter
