"""Writing pages into a markdown corpus without destroying what is already there.

The script this replaces wrote every page unconditionally, so a second run overwrote the first
run's synthesis — and ``exists_any_kind`` was consulted only for the index, never before writing.
Here every write returns an explicit action:

* ``created`` — the slug did not exist;
* ``appended`` — the slug existed, so the new material goes under a dated heading;
* ``skipped`` — the slug existed and the new material was already present verbatim.

The index update is scoped to its section. The original checked ``[[title]]`` against the whole
document, so a title mentioned in any other section silently suppressed the row.
"""

from __future__ import annotations

import datetime
import pathlib
import re

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)")


def slugify(title):
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").strip().lower()).strip("-")
    return slug or "untitled"


def yaml_scalar(value):
    """Quote a scalar when it contains characters YAML would misread (``:``, ``#``, leading ``-``)."""
    text = str(value)
    if not text or text != text.strip() or re.search(r"[:#\[\]{}]|^[-?*&!|>%@`'\"]", text):
        return '"%s"' % text.replace('"', '\\"')
    return text


def frontmatter(title, tags=(), related=(), today=None):
    today = today or datetime.date.today().isoformat()
    lines = ["---", "title: %s" % yaml_scalar(title), "created: %s" % today, "updated: %s" % today]
    if tags:
        lines.append("tags:")
        lines.extend("  - %s" % yaml_scalar(tag) for tag in tags)
    if related:
        lines.append("related:")
        lines.extend('  - "[[%s]]"' % name for name in related)
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def find_existing(root, slug):
    """Any page with this slug, anywhere in the corpus."""
    root = pathlib.Path(root)
    for path in root.rglob("%s.md" % slug):
        return path
    return None


def wikilinks(text):
    return {name.strip().lower() for name in WIKILINK_RE.findall(text)}


def write_page(root, category, title, body, tags=(), related=(), today=None):
    """Create a page, append to it, or skip it. Never overwrites existing content."""
    root = pathlib.Path(root)
    folder = root / category
    folder.mkdir(parents=True, exist_ok=True)
    slug = slugify(title)
    path = folder / ("%s.md" % slug)
    body = (body or "").strip()

    if not path.exists():
        path.write_text(frontmatter(title, tags, related, today) + body + "\n", encoding="utf-8")
        return {"path": path, "slug": slug, "action": "created"}

    existing = path.read_text(encoding="utf-8")
    if body and body in existing:
        return {"path": path, "slug": slug, "action": "skipped"}
    stamp = today or datetime.date.today().isoformat()
    heading = "\n\n## Update %s\n\n" % stamp
    path.write_text(existing.rstrip() + heading + body + "\n", encoding="utf-8")
    return {"path": path, "slug": slug, "action": "appended"}


def update_index(root, title, summary, section="Research", today=None):
    """Add a row to the section's table, at the end of that table. Returns True if added.

    Scoped on purpose: the row is deduplicated inside its own section, and inserted after the
    section's last table row so the newest material sits at the bottom rather than displacing the
    header.
    """
    root = pathlib.Path(root)
    index = root / "index.md"
    today = today or datetime.date.today().isoformat()
    row = "| [[%s]] | %s | %s |" % (title, summary.replace("|", "/"), today)
    heading = "## %s" % section

    text = index.read_text(encoding="utf-8") if index.exists() else "# Index\n"
    lines = text.splitlines()

    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([heading, "", "| Page | Summary | Updated |", "|---|---|---|", row, ""])
        index.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True

    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = lines[start:end]
    if any(("[[%s]]" % title) in line for line in body):
        return False

    table_rows = [i for i in range(start, end) if lines[i].lstrip().startswith("|")]
    if not table_rows:
        lines[start + 1:start + 1] = ["", "| Page | Summary | Updated |", "|---|---|---|", row]
    else:
        lines.insert(table_rows[-1] + 1, row)
    index.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True
