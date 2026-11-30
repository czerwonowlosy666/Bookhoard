"""Author portraits (and a short bio) from open sources, for authors lubimyczytac has no photo of.

Order: Wikidata's portrait (P18, a Wikimedia Commons image) → Open Library's author photo.
Wikidata is only used for an entity that is a human with a writing occupation (or notable
works) and whose name matches, so a namesake footballer doesn't end up on your author page.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from urllib.parse import quote, urlencode

import requests

log = logging.getLogger("bookhoard.portraits")
UA = "Bookhoard/1.0 (self-hosted e-book library; https://github.com/czerwonowlosy666/Bookhoard)"
WD_API = "https://www.wikidata.org/w/api.php"
HUMAN = "Q5"
# writer, novelist, poet, author, screenwriter, journalist, essayist, playwright, translator,
# science-fiction/children's/short-story/prose writer, historian, philosopher, literary critic,
# comics writer/artist, columnist, biographer, crime/fantasy writer, reporter, publicist
WRITING = {"Q36180", "Q6625963", "Q49757", "Q482980", "Q28389", "Q1930187", "Q11774202", "Q214917",
           "Q333634", "Q18844224", "Q4853732", "Q15949613", "Q12144794", "Q201788", "Q4964182",
           "Q4263842", "Q1985", "Q715301", "Q1086863", "Q864380", "Q10297252", "Q20669622",
           "Q42909", "Q1607826", "Q3589290", "Q18939491"}

_session: requests.Session | None = None


def _s() -> requests.Session:
    global _session
    if _session is None:
        from .config import config
        _session = requests.Session()
        _session.headers.update({"User-Agent": UA, "Accept-Language": "pl,en;q=0.8"})
        if config.HTTP_PROXY:
            _session.proxies = {"http": config.HTTP_PROXY, "https": config.HTTP_PROXY}
    return _session


def _get(url: str, **kw) -> requests.Response:
    r = _s().get(url, timeout=kw.pop("timeout", 20), **kw)
    r.raise_for_status()
    return r


def fold(name: str) -> str:
    n = unicodedata.normalize("NFKD", name or "").casefold().replace("ł", "l")
    n = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def _names_match(a: str, b: str) -> bool:
    fa, fb = fold(a), fold(b)
    if fa == fb:
        return True
    # "J.R.R. Tolkien" vs "John Ronald Reuel Tolkien": same surname and initials agree
    ta, tb = fa.split(), fb.split()
    if not ta or not tb or ta[-1] != tb[-1]:
        return False
    ia, ib = [t[0] for t in ta[:-1]], [t[0] for t in tb[:-1]]
    return bool(ia) and bool(ib) and (ia == ib[:len(ia)] or ib == ia[:len(ib)])


def _claims(ent: dict, prop: str) -> list:
    out = []
    for c in (ent.get("claims") or {}).get(prop, []):
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and "id" in v:
            out.append(v["id"])
        elif v is not None:
            out.append(v)
    return out


def wikidata(name: str) -> dict | None:
    """Best Wikidata match for an author: {"qid", "image", "page", "title", "lang"} or None."""
    found: list[str] = []
    for lang in ("pl", "en"):
        try:
            r = _get(WD_API + "?" + urlencode({"action": "wbsearchentities", "search": name, "language": lang,
                                                "uselang": lang, "type": "item", "limit": 7, "format": "json"}))
        except Exception as e:
            log.info("Wikidata search failed for %s: %s", name, e)
            return None
        for hit in r.json().get("search") or []:
            labels = [hit.get("label") or ""] + [hit.get("match", {}).get("text") or ""] + (hit.get("aliases") or [])
            if any(_names_match(name, x) for x in labels if x) and hit["id"] not in found:
                found.append(hit["id"])
        if found:
            break
    if not found:
        return None
    try:
        r = _get(WD_API + "?" + urlencode({"action": "wbgetentities", "ids": "|".join(found[:7]),
                                            "props": "claims|sitelinks", "format": "json"}))
    except Exception as e:
        log.info("Wikidata lookup failed for %s: %s", name, e)
        return None
    ents = r.json().get("entities") or {}
    best = None
    for qid in found:
        e = ents.get(qid) or {}
        if HUMAN not in _claims(e, "P31"):
            continue
        writes = bool(set(_claims(e, "P106")) & WRITING) or bool(_claims(e, "P800"))
        if not writes:
            continue
        links = e.get("sitelinks") or {}
        site = "plwiki" if "plwiki" in links else "enwiki" if "enwiki" in links else None
        cand = {"qid": qid, "image": (_claims(e, "P18") or [None])[0],
                "title": links[site]["title"] if site else None, "lang": site[:2] if site else None,
                "page": f"https://www.wikidata.org/wiki/{qid}",
                "pseudonyms": [x for x in _claims(e, "P742") if isinstance(x, str)]}
        if best is None or (cand["image"] and not best["image"]):
            best = cand
        if best["image"]:
            break
    return best


def commons_url(filename: str, width: int = 600) -> str:
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(filename.replace(' ', '_'))}?width={width}"


def wikipedia_summary(title: str, lang: str = "pl") -> str | None:
    try:
        r = _get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}")
        txt = (r.json().get("extract") or "").strip()
        return txt or None
    except Exception:
        return None


def open_library(name: str) -> str | None:
    try:
        r = _get("https://openlibrary.org/search/authors.json?" + urlencode({"q": name, "limit": 5}))
    except Exception as e:
        log.info("Open Library author search failed for %s: %s", name, e)
        return None
    for d in r.json().get("docs") or []:
        if d.get("key") and _names_match(name, d.get("name") or ""):
            key = d["key"].rsplit("/", 1)[-1]
            return f"https://covers.openlibrary.org/a/olid/{key}-L.jpg?default=false"
    return None


def download(url: str) -> bytes | None:
    """Fetch an image; None for errors, non-images and tiny placeholders."""
    from .covers import image_size
    try:
        data = _get(url, timeout=25).content
    except Exception:
        return None
    size = image_size(data)
    if not size or min(size) < 80:
        return None
    return data


def find(name: str, want_bio: bool = False) -> dict:
    """Look for a portrait (and optionally a bio). Returns {"data", "source", "page", "bio", "bio_source"}."""
    out: dict = {}
    wd = wikidata(name)
    if wd:
        if wd.get("image"):
            data = download(commons_url(wd["image"]))
            if data:
                out.update(data=data, source="Wikimedia Commons",
                           page=f"https://commons.wikimedia.org/wiki/File:{quote(wd['image'].replace(' ', '_'))}")
        if want_bio and wd.get("title"):
            bio = wikipedia_summary(wd["title"], wd["lang"])
            if bio:
                out.update(bio=bio, bio_source=f"https://{wd['lang']}.wikipedia.org/wiki/{quote(wd['title'].replace(' ', '_'))}")
    if "data" not in out:
        url = open_library(name)
        data = download(url) if url else None
        if data:
            out.update(data=data, source="Open Library", page=url.split("?")[0])
    return out
