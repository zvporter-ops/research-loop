"""The research loop: vault first, web second, bounded, and honest about what it wrote.

Three behaviours the script this replaces got wrong:

* **``max_rounds`` was dead.** The loop ended with an unconditional ``break``, so it always ran
  exactly one round. The loop here stops on a real condition: rounds exhausted, page budget
  reached, or a round that produced no new URLs.
* **Vault search was substring.** ``topic in text`` matched ``art`` inside ``partial``. Matching
  is on word boundaries, and the number of hits per page is reported so a page that merely
  mentions the topic ranks below one that discusses it.
* **Pages were written before being checked.** Every run overwrote the previous run's synthesis.
  ``store.write_page`` returns ``created`` / ``appended`` / ``skipped`` and the report counts each.

This loop records sources; it does not invent findings. The synthesis page lists evidence and
explicitly says that no analysis was generated, because there is no model in this path.
"""

from __future__ import annotations

import datetime
import pathlib
import re

from . import net, store

WORD_RE = re.compile(r"[a-z0-9']+")
MAX_FETCH_PER_ROUND = 8


def vault_search(root, topic, limit=20):
    """Pages mentioning the topic, matched on word boundaries, ranked by hit count."""
    root = pathlib.Path(root)
    terms = [word for word in WORD_RE.findall(topic.lower()) if len(word) > 2]
    if not terms:
        return []
    matchers = [re.compile(r"\b%s\b" % re.escape(term)) for term in terms]
    hits = []
    for path in sorted(root.rglob("*.md")):
        if path.name == "index.md":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lowered = " ".join(WORD_RE.findall(text.lower()))
        score = sum(len(pattern.findall(lowered)) for pattern in matchers)
        if score:
            hits.append({"path": str(path.relative_to(root)), "title": path.stem, "hits": score})
    return sorted(hits, key=lambda hit: (-hit["hits"], hit["path"]))[:limit]


def _source_body(topic, fetched):
    lines = ["Sources gathered for **%s**. No analysis was generated — this page records evidence."
             % topic, ""]
    for item in fetched:
        if not item.get("ok"):
            lines.append("- `%s` — fetch failed: %s" % (item["url"], item.get("error", "")))
            continue
        lines.append("- `%s` — %s" % (item["url"], item.get("title") or "(no title)"))
        excerpt = (item.get("text") or "")[:300].replace("\n", " ").strip()
        if excerpt:
            lines.append("  > %s…" % excerpt)
    return "\n".join(lines)


def _synthesis_body(topic, vault_hits, fetched, rounds):
    lines = ["# Research: %s" % topic, "",
             "Vault-first research pass. **No synthesis was generated**: this page lists the "
             "evidence found so a human (or a model run) can work from it.", "",
             "## Vault evidence", ""]
    if vault_hits:
        lines.extend("- [[%s]] (`%s`, %d hits)" % (hit["title"], hit["path"], hit["hits"])
                     for hit in vault_hits[:10])
    else:
        lines.append("- none found")
    lines.extend(["", "## Web evidence", ""])
    ok = [item for item in fetched if item.get("ok")]
    if ok:
        lines.extend("- `%s` — %s" % (item["url"], item.get("title") or "(no title)") for item in ok)
    else:
        lines.append("- none fetched")
    lines.extend(["", "## Coverage", "",
                  "- Rounds run: %d" % rounds,
                  "- Vault hits: %d" % len(vault_hits),
                  "- Pages fetched: %d" % len(ok),
                  "- Fetch failures: %d" % (len(fetched) - len(ok))])
    return "\n".join(lines)


def _followups(topic, fetched, used):
    """Derive round-n queries from the titles fetched in round n-1, skipping queries already used.

    Re-running the same queries every round cannot surface anything new, so a round that has no
    follow-up query to offer stops instead of spending identical requests.
    """
    derived = []
    for item in fetched:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        query = "%s %s" % (topic, title)
        if query.lower() in used:
            continue
        used.add(query.lower())
        derived.append(query)
        if len(derived) >= 3:
            break
    return derived


def run(topic, root, queries=None, max_rounds=3, max_pages=15, backend=None,
        fetcher=None, dry_run=False, today=None, max_fetch=MAX_FETCH_PER_ROUND):
    """Search, fetch, and file. Returns a report with per-round accounting.

    One slot of ``max_pages`` is reserved for the synthesis page, so ``max_pages`` is a hard cap on
    pages written rather than a cap the synthesis can exceed.
    """
    root = pathlib.Path(root)
    fetcher = fetcher or net.fetch
    today = today or datetime.date.today().isoformat()

    vault_hits = vault_search(root, topic)
    seen_urls = set()
    used_queries = set()
    fetched_all = []
    written = []
    skipped = []
    rounds_log = []
    rounds = 0
    budget = max(0, max_pages - 1) if max_pages > 0 else 0

    while rounds < max_rounds and len(written) < budget:
        rounds += 1
        if rounds == 1:
            round_queries = [] if vault_hits else list(queries or [topic])
        else:
            round_queries = _followups(topic, fetched_all, used_queries)
            if not round_queries:
                rounds_log.append({"round": rounds, "queries": [], "new_urls": 0,
                                   "note": "no follow-up queries; stopping"})
                break
        used_queries.update(query.lower() for query in round_queries)

        hits = net.search(round_queries, backend=backend) if round_queries else []
        fresh = [hit for hit in hits if hit["canonical"] not in seen_urls][:max_fetch]
        if rounds > 1 and not fresh:
            rounds_log.append({"round": rounds, "queries": round_queries, "new_urls": 0,
                               "note": "no new sources; stopping"})
            break
        for hit in fresh:
            seen_urls.add(hit["canonical"])

        fetched = []
        for hit in fresh:
            result = fetcher(hit["url"])
            result.setdefault("url", hit["url"])
            fetched.append(result)
        fetched_all.extend(fetched)

        source_title = "Source: %s (round %d)" % (topic, rounds)
        body = _source_body(topic, fetched)
        rounds_log.append({"round": rounds, "queries": round_queries, "new_urls": len(fresh),
                           "fetched": sum(1 for item in fetched if item.get("ok"))})

        if dry_run:
            rounds_log[-1]["would_write"] = source_title
            continue
        result = store.write_page(root, "sources", source_title, body,
                                  tags=["source", "research"], today=today)
        (written if result["action"] != "skipped" else skipped).append(result["path"])
        if store.update_index(root, source_title, "research source page", today=today):
            rounds_log[-1]["indexed"] = True
        if len(written) >= budget:
            break

    synthesis_title = "Research: %s" % topic
    synthesis_body = _synthesis_body(topic, vault_hits, fetched_all, rounds)
    if not dry_run:
        result = store.write_page(root, "questions", synthesis_title, synthesis_body,
                                  tags=["research", "synthesis"], today=today)
        (written if result["action"] != "skipped" else skipped).append(result["path"])
        store.update_index(root, synthesis_title, "research synthesis", today=today)
    else:
        rounds_log.append({"would_write": synthesis_title})

    return {
        "status": "ok",
        "topic": topic,
        "dry_run": dry_run,
        "rounds": rounds,
        "vault_hits": len(vault_hits),
        "urls_seen": len(seen_urls),
        "fetched": len(fetched_all),
        "fetch_failures": sum(1 for item in fetched_all if not item.get("ok")),
        "pages_written": 0 if dry_run else len(written),
        "pages_skipped": 0 if dry_run else len(skipped),
        "written": [] if dry_run else [str(path) for path in written],
        "skipped": [] if dry_run else [str(path) for path in skipped],
        "rounds_log": rounds_log,
    }
