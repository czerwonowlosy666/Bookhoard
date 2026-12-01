"""The metadata sources chosen in Settings, in priority order (METADATA_SOURCES).

- Matching a book (new imports, "Match all", the refresh): the first source that finds it – verified
  against our title and author – supplies the metadata. With METADATA_FILL_GAPS the next sources are
  asked too, but only for fields still empty (description, cover, ISBN, tags, pages…).
- The "Match" dialog lists candidates from all chosen sources together, best first.
- A stored source link is always read with the source it belongs to.
Missing volumes and an author's missing books come from lubimyczytac only.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from . import googlebooks, hardcover, lubimyczytac, openlibrary
from .config import config

log = logging.getLogger(__name__)

SOURCES = {"lubimyczytac": lubimyczytac, "openlibrary": openlibrary, "googlebooks": googlebooks, "hardcover": hardcover}
LABELS = {"lubimyczytac": "lubimyczytac.pl", "openlibrary": "Open Library", "googlebooks": "Google Books",
          "hardcover": "Hardcover"}
# fields a later source may fill when the first one left them empty
GAP_FIELDS = ("description", "cover_url", "isbn", "tags", "pages", "published", "publisher", "series", "rating")


def parse_list(value: str) -> list[str]:
    out = []
    for x in str(value or "").replace(";", ",").split(","):
        x = x.strip().lower()
        if x in SOURCES and x not in out:
            out.append(x)
    return out


def enabled() -> list[str]:
    """Chosen sources in order; Hardcover only with a token."""
    out = [s for s in parse_list(config.METADATA_SOURCES) if s != "hardcover" or hardcover.configured()]
    return out or ["lubimyczytac"]


def has(name: str) -> bool:
    return name in enabled()


def name_of(url: str | None) -> str | None:
    if not url:
        return None
    if "lubimyczytac.pl/ksiazka/" in url:
        return "lubimyczytac"
    for name, mod in SOURCES.items():
        if name != "lubimyczytac" and mod.is_url(url):
            return name
    return None


def label_of(url: str | None) -> str | None:
    n = name_of(url)
    return LABELS.get(n) if n else None


def info() -> dict:
    return {"sources": enabled(), "labels": {k: LABELS[k] for k in enabled()},
            "primary": enabled()[0], "primary_label": LABELS[enabled()[0]]}


def fetch(url: str) -> dict:
    n = name_of(url)
    if not n:
        raise ValueError("not a book page of a known metadata source")
    d = SOURCES[n].fetch_book(url)
    d.setdefault("source", n)
    return d


def verify(details: dict, title, authors, isbn=None, index=None) -> float:
    from . import metasrc
    return metasrc.verify_any(details, {details.get("original_title")}, title, authors, isbn, index)


def _missing(meta: dict) -> list[str]:
    return [f for f in GAP_FIELDS if not meta.get(f)]


def fill_gaps(meta: dict, title, authors, isbn=None, index=None, skip: str | None = None,
              min_score: float | None = None) -> dict:
    """Ask the other chosen sources for the fields `meta` lacks (each answer verified)."""
    for name in enabled():
        if name == skip or not _missing(meta):
            continue
        try:
            other = SOURCES[name].match(title, authors, meta.get("isbn") or isbn, min_score=min_score, index=index)
        except Exception as e:
            log.info("%s (filling gaps) failed: %s", name, e)
            continue
        if not other:
            continue
        filled = []
        for f in _missing(meta):
            if other.get(f):
                meta[f] = other[f]
                if f == "series":
                    meta["series_index"] = other.get("series_index")
                filled.append(f)
        if filled:
            meta.setdefault("filled_from", {})[name] = filled
    return meta


def match(title, authors, isbn=None, index=None, min_score=None) -> dict | None:
    for name in enabled():
        try:
            d = SOURCES[name].match(title, authors, isbn, min_score=min_score, index=index)
        except Exception as e:
            log.info("%s lookup failed: %s", name, e)
            continue
        if d:
            d.setdefault("source", name)
            if config.METADATA_FILL_GAPS:
                fill_gaps(d, title, authors, isbn, index, skip=name, min_score=min_score)
            return d
    return None


def candidates(title, authors, query=None, index=None, source: str | None = None) -> list[dict]:
    """Candidates from every chosen source (or just `source`), best first; each carries "source"/"source_label"."""
    names = [source] if source in SOURCES else enabled()

    def run(name):
        try:
            out = SOURCES[name].candidates(title, authors, query, index=index)
        except Exception as e:
            log.info("%s candidates failed: %s", name, e)
            return []
        for c in out:
            c["source"] = name
            c["source_label"] = LABELS[name]
        return out
    with ThreadPoolExecutor(max_workers=len(names)) as ex:
        lists = list(ex.map(run, names))
    rank = {n: i for i, n in enumerate(names)}
    merged = [c for lst in lists for c in lst]
    # best score first; same score → the source higher on the list
    merged.sort(key=lambda c: (-round(c.get("score") or 0, 2), rank.get(c["source"], 9)))
    return merged[:30]
