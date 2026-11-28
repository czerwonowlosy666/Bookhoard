"""Cover candidates from several sources, so a book can get a sharp cover.

lubimyczytac only serves covers up to 352×500 px, which looks soft on an e-reader. Google Books
and Open Library often have the same edition (matched by ISBN) in much higher resolution.
All three are queried; the cover dialog shows each image's real size so you can pick the best.
"""
from __future__ import annotations

import io
import logging
import re
from urllib.parse import quote, urlencode

from . import http
from .config import config

log = logging.getLogger("bookhoard.covers")
GB_API = "https://www.googleapis.com/books/v1/volumes"
OL_COVER = "https://covers.openlibrary.org/b"
OL_SEARCH = "https://openlibrary.org/search.json"


def _isbn(b: dict) -> str:
    return re.sub(r"[^0-9Xx]", "", b.get("isbn") or "")


def _json(url: str) -> dict:
    return http.get(url, timeout=15, headers={"Accept": "application/json"}).json()


# ------------------------------------------------------------------ Google Books

def _gb_best_link(links: dict) -> str | None:
    for k in ("extraLarge", "large", "medium", "small", "thumbnail"):
        if links.get(k):
            u = links[k].replace("http://", "https://").replace("&edge=curl", "")
            if k in ("thumbnail", "small"):
                u = re.sub(r"zoom=\d", "zoom=0", u)  # zoom=0 asks for the largest scan Google has
            return u
    return None


def google_books(b: dict, query: str | None = None, limit: int = 4) -> list[dict]:
    isbn = _isbn(b)
    if query:
        q = query
    elif isbn:
        q = f"isbn:{isbn}"
    else:
        q = " ".join(filter(None, [f'intitle:{b.get("title") or ""}',
                                   f'inauthor:{(b.get("authors") or [""])[0]}' if b.get("authors") else ""]))
    try:
        data = _json(f"{GB_API}?{urlencode({'q': q, 'maxResults': limit, 'printType': 'books'})}")
    except Exception as e:
        log.info("Google Books search failed: %s", e)
        return []
    out = []
    for it in (data.get("items") or [])[:limit]:
        vi = it.get("volumeInfo") or {}
        links = vi.get("imageLinks") or {}
        if not links:
            continue
        try:  # the single-volume endpoint lists the large sizes, the search doesn't
            full = _json(f"{GB_API}/{quote(it['id'])}")
            links = (full.get("volumeInfo") or {}).get("imageLinks") or links
        except Exception:
            pass
        url = _gb_best_link(links)
        if url:
            out.append({"source": "google", "label": "Google Books", "cover_url": url,
                        "title": vi.get("title") or "", "authors": vi.get("authors") or [],
                        "year": (vi.get("publishedDate") or "")[:4]})
    return out


# ------------------------------------------------------------------ Open Library

def open_library(b: dict, query: str | None = None, limit: int = 4) -> list[dict]:
    out = []
    isbn = _isbn(b)
    if isbn and not query:
        out.append({"source": "openlibrary", "label": "Open Library", "title": b.get("title") or "",
                    "authors": b.get("authors") or [], "year": "",
                    "cover_url": f"{OL_COVER}/isbn/{isbn}-L.jpg?default=false"})
    params = {"q": query} if query else {"title": b.get("title") or "", "author": (b.get("authors") or [""])[0]}
    params.update(limit=limit, fields="title,author_name,cover_i,first_publish_year")
    try:
        data = _json(f"{OL_SEARCH}?{urlencode(params)}")
    except Exception as e:
        log.info("Open Library search failed: %s", e)
        return out
    for d in data.get("docs") or []:
        if d.get("cover_i"):
            out.append({"source": "openlibrary", "label": "Open Library", "title": d.get("title") or "",
                        "authors": d.get("author_name") or [], "year": str(d.get("first_publish_year") or ""),
                        "cover_url": f"{OL_COVER}/id/{d['cover_i']}-L.jpg?default=false"})
    return out[:limit + 1]


# ------------------------------------------------------------------ sizes & choosing

def image_size(data: bytes) -> tuple[int, int] | None:
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:
        return None


def by_isbn(b: dict) -> list[str]:
    """High-resolution cover URLs for this exact edition (needs an ISBN)."""
    isbn = _isbn(b)
    if not isbn:
        return []
    urls = [c["cover_url"] for c in google_books(b, limit=1)]
    urls.append(f"{OL_COVER}/isbn/{isbn}-L.jpg?default=false")
    return urls


def fetch(url: str) -> bytes | None:
    try:
        r = http.get(url, timeout=25, headers={"Referer": "https://lubimyczytac.pl/",
                                               "Accept": "image/avif,image/webp,image/jpeg,image/png,image/*;q=0.8"})
    except Exception:
        return None
    data = r.content
    size = image_size(data)
    if not size or min(size) < 60:  # placeholders (1×1 gifs, "no cover" icons)
        return None
    return data


def best_image(urls: list[str]) -> tuple[bytes | None, str | None]:
    """Download the candidates and keep the one with the most pixels."""
    best, best_url, best_px = None, None, 0
    for u in urls:
        if not u:
            continue
        data = fetch(u)
        if not data:
            continue
        w, h = image_size(data)
        if w * h > best_px:
            best, best_url, best_px = data, u, w * h
    return best, best_url
