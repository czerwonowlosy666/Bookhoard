"""Shared bits for the metadata sources (Open Library, Google Books, Hardcover).

Every source returns the same shapes as lubimyczytac.py:
- candidates: {"id", "title", "authors", "url", "cover_url", "isbn", "series", "year", "rating", "score", "source"}
- details:    {"title", "authors", "description", "publisher", "series", "series_index", "translator", "rating"
               (0–10 like lubimyczytac), "isbn", "tags", "language", "pages", "published", "cover_url",
               "lc_url" (the book's page at the source – stored as the book's source link), "source"}
"""
from __future__ import annotations

import re
import threading
import time

from . import http

USER_AGENT = "Bookhoard/1.0 (self-hosted e-book library; https://github.com/czerwonowlosy666/Bookhoard)"


class RateLimit:
    """At most one request every `interval` seconds (per source, across threads)."""

    def __init__(self, interval: float):
        self.interval = interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


def get_json(url: str, limiter: RateLimit, params: dict | None = None, headers: dict | None = None,
             timeout: int = 20):
    limiter.wait()
    r = http.session().get(url, params=params, timeout=timeout,
                           headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})
    r.raise_for_status()
    return r.json()


def clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def strip_html(s: str | None) -> str:
    s = re.sub(r"<\s*(br|/p|/div|/li)\s*/?>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&nbsp;", " ", s)
    import html
    return re.sub(r"\n{3,}", "\n\n", html.unescape(s)).strip()


def isbn(*values) -> str | None:
    """The first ISBN-13 among values, else the first ISBN-10."""
    found = [re.sub(r"[^0-9Xx]", "", str(v or "")).upper() for v in values]
    for d in found:
        if len(d) == 13:
            return d
    for d in found:
        if len(d) == 10:
            return d
    return None


def year(s) -> str | None:
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(s or ""))
    return m.group(1) if m else None


def rating10(avg) -> float | None:
    """5-star average → lubimyczytac's 0–10 scale."""
    try:
        v = float(avg)
    except (TypeError, ValueError):
        return None
    return round(v * 2, 1) if v > 0 else None


def series_from_text(s: str | None) -> tuple[str | None, float | None]:
    """"The Dark Tower ; 1", "Harry Potter, #3", "Saga (Book 2)" → (name, index)."""
    s = clean(s)
    if not s:
        return None, None
    m = re.match(r"^(.*?)[\s,;:#(-]*(?:book|vol\.?|volume|tom|nr\.?|no\.?|#)?\s*(\d+(?:\.\d+)?)\)?\s*$", s, re.I)
    if m and m.group(1).strip(" ,;:#(-"):
        idx = float(m.group(2))
        return m.group(1).strip(" ,;:#(-"), int(idx) if idx.is_integer() else idx
    return s, None


def rank(cands: list[dict], title: str, authors: list[str], index=None) -> list[dict]:
    from .lubimyczytac import score
    for c in cands:
        alt = c.pop("alt_titles", None) or []
        c["score"] = round(max([score(c, title, authors, index)] +
                               [score({**c, "title": t}, title, authors, index) for t in alt]), 3)
        best_alt = max(alt, key=lambda t: score({**c, "title": t}, title, authors, index), default=None)
        if best_alt and score({**c, "title": best_alt}, title, authors, index) > score(c, title, authors, index):
            c["title_match"] = best_alt  # e.g. the Polish edition's title
    return sorted(cands, key=lambda c: c["score"], reverse=True)


def verify_any(details: dict, titles, title: str, authors: list[str], isbn_: str | None, index=None) -> float:
    """verify() against the details and any other title the book is known by (original / translated)."""
    from .lubimyczytac import verify
    return max([verify(details, title, authors, isbn_, index)] +
               [verify({**details, "title": t}, title, authors, isbn_, index) for t in titles if t])
