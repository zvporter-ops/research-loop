"""Fetching and sanitising web sources.

Two rules, both learned from the script this replaces:

* **TLS verification stays on.** The original disabled it (``check_hostname = False``,
  ``CERT_NONE``), which means any certificate is accepted and a network attacker can feed
  arbitrary text into the corpus. Opting out is possible, but only explicitly and loudly.
* **Reads are bounded.** ``response.read()`` with no cap turns one large page into an
  unbounded allocation. A byte cap plus a character cap keeps a bad URL cheap.
"""

from __future__ import annotations

import html
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; research-loop/0.1)"
DEFAULT_MAX_BYTES = 2_000_000
DEFAULT_MAX_CHARS = 50_000
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src",
}
SCRIPT_RE = re.compile(r"<\s*(script|style|iframe|noscript)\b[^>]*>.*?<\s*/\s*\1\s*>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)


def canonical_url(url):
    """Stable identity for a URL: lowercase scheme/host, no fragment, no tracking params.

    Round-to-round deduplication is only meaningful if the same page arriving with different
    campaign parameters counts as one page.
    """
    parts = urllib.parse.urlsplit(url.strip())
    query = [(key, value) for key, value in urllib.parse.parse_qsl(parts.query)
             if key.lower() not in TRACKING_PARAMS]
    path = parts.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path,
                                    urllib.parse.urlencode(query), ""))


def unwrap_redirect(url):
    """Resolve search-engine redirect wrappers (``/l/?uddg=<target>``) to the target URL."""
    parts = urllib.parse.urlsplit(url)
    params = dict(urllib.parse.parse_qsl(parts.query))
    for key in ("uddg", "u", "url", "target"):
        if key in params and params[key].startswith(("http://", "https://")):
            return params[key]
    return url


def sanitize(document, max_chars=DEFAULT_MAX_CHARS):
    """HTML to plain text, with wikilink delimiters escaped so fetched prose cannot create links.

    Boilerplate is not removed — that needs a real readability pass — so treat the result as
    evidence to quote from, not as a finished article.
    """
    text = SCRIPT_RE.sub(" ", document)
    text = TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = re.sub(r"\[\s*\[", r"\\[\\[", text)
    text = re.sub(r"\]\s*\]", r"\\]\\]", text)
    text = re.sub(r"^[ \t]*---[ \t]*$", "", text, flags=re.M)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]


def page_title(document):
    match = TITLE_RE.search(document)
    return html.unescape(match.group(1)).strip() if match else ""


def fetch(url, timeout=20, max_bytes=DEFAULT_MAX_BYTES, verify=True):
    """Fetch one URL. Returns a result dict; never raises for a network failure."""
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            raw = response.read(max_bytes)
            status = response.status
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        return {"url": url, "ok": False, "status": exc.code, "error": "HTTP %s" % exc.code,
                "text": "", "title": "", "bytes": 0}
    except Exception as exc:  # network, TLS, timeout, malformed URL
        return {"url": url, "ok": False, "status": None, "error": str(exc),
                "text": "", "title": "", "bytes": 0}

    document = raw.decode(charset, errors="replace")
    return {"url": url, "ok": True, "status": status, "error": "",
            "title": page_title(document), "text": sanitize(document), "bytes": len(raw)}


class SearchBackend:
    """Interface for a search provider. Implementations return ``[{"url", "title"}]``."""

    def search(self, query, limit=10):
        raise NotImplementedError


class DuckDuckGoBackend(SearchBackend):
    """Scrape the DuckDuckGo HTML endpoint. Fragile by nature; wrap it in your own backend."""

    ENDPOINT = "https://duckduckgo.com/html/?q="
    ANCHOR_RE = re.compile(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
    SKIP_HOSTS = {"duckduckgo.com", "www.duckduckgo.com"}

    def __init__(self, timeout=20, max_bytes=DEFAULT_MAX_BYTES, verify=True):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.verify = verify

    def search(self, query, limit=10):
        url = self.ENDPOINT + urllib.parse.quote_plus(query)
        context = ssl.create_default_context()
        if not self.verify:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=context) as response:
                document = response.read(self.max_bytes).decode("utf-8", errors="replace")
        except Exception:
            return []
        hits = []
        seen = set()
        for match in self.ANCHOR_RE.finditer(document):
            target = unwrap_redirect(html.unescape(match.group(1)))
            if not target.startswith(("http://", "https://")):
                continue
            host = urllib.parse.urlsplit(target).netloc.lower()
            if host in self.SKIP_HOSTS:
                continue
            key = canonical_url(target)
            if key in seen:
                continue
            seen.add(key)
            title = TAG_RE.sub("", match.group(2)).strip()
            hits.append({"url": target, "title": html.unescape(title)})
            if len(hits) >= limit:
                break
        return hits


def search(queries, backend=None, limit_per_query=10):
    """Run every query through the backend, deduplicating on the canonical URL."""
    backend = backend or DuckDuckGoBackend()
    seen = set()
    hits = []
    for query in queries:
        for hit in backend.search(query, limit=limit_per_query):
            key = canonical_url(hit["url"])
            if key in seen:
                continue
            seen.add(key)
            hits.append({"url": hit["url"], "canonical": key, "title": hit.get("title", "")})
    return hits
