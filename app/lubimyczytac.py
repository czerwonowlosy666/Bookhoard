"""Metadata provider for lubimyczytac.pl (the "Polish Goodreads").

The site has no API, so this parses HTML. It relies mostly on stable hooks
(Open Graph / books:* meta tags, JSON-LD, URL patterns, Polish field labels)
rather than CSS class names, so it survives cosmetic redesigns.
"""
import json
import logging
import re
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from . import http
from .config import config

log = logging.getLogger(__name__)

BASE = "https://lubimyczytac.pl"
_rate_lock = threading.Lock()
_last_request = 0.0


def _get(url: str) -> BeautifulSoup:
    _wait()
    r = http.get(url, timeout=25)
    return BeautifulSoup(r.text, "lxml")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("ł", "l")
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _sim(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    # "Wiedźmin" vs "Wiedźmin. Ostatnie życzenie": reward prefix matches
    if b.startswith(a) or a.startswith(b):
        ratio = max(ratio, 0.85)
    return ratio


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ------------------------------------------------------------------ search

def _book_ids(el) -> set[str]:
    ids = set()
    for x in el.select('a[href*="/ksiazka/"]'):
        m = re.search(r"/ksiazka/(\d+)", x.get("href", ""))
        if m:
            ids.add(m.group(1))
    return ids


def _result_card(a, container):
    """Largest ancestor of `a` that still contains only this one book."""
    card = a
    for _ in range(8):
        parent = card.parent
        if parent is None or parent is container or len(_book_ids(parent)) > 1:
            break
        card = parent
    return card


def _get_json(url: str):
    global _last_request
    with _rate_lock:
        wait = config.LC_REQUEST_DELAY - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
    r = http.get(url, timeout=20, headers={"Accept": "application/json",
                                           "X-Requested-With": "XMLHttpRequest"})
    return r.json()


def _suggestion_items(data, kind: str) -> list[dict]:
    """Items of one kind ("books", "authors") from /searcher/getsuggestions.

    Current format (2026): {"items": {"books": {"results": [...]}, "authors": {...}}};
    older one: a flat list of {"category": "book"|"author", ...}."""
    if isinstance(data, dict):
        group = ((data.get("items") or {}).get(kind) or {})
        return [x for x in group.get("results") or [] if isinstance(x, dict)]
    if isinstance(data, list):
        cat = kind.rstrip("s")
        return [x for x in data if isinstance(x, dict) and x.get("category", "book") == cat]
    return []


def parse_suggestions(data, limit: int = 12) -> list[dict]:
    """Parse the JSON from /searcher/getsuggestions (the site's own autocomplete). Books only –
    audiobook entries (/audiobook/… pages) are skipped."""
    results = []
    for item in _suggestion_items(data, "books"):
        url = item.get("url") or ""
        if item.get("bookFormat") not in (None, "ksiazka", "ebook") or "/audiobook/" in url:
            continue
        m = re.search(r"/ksiazka/(\d+)", url)
        book_id = str(item.get("id") or (m.group(1) if m else ""))
        title = _clean(item.get("title"))
        if not book_id or not title:
            continue
        people = item.get("authors") or ([item["author"]] if isinstance(item.get("author"), dict) else [])
        authors = [_clean(a.get("fullname")) for a in people if isinstance(a, dict) and a.get("fullname")]
        cover = item.get("cover")
        isbn = re.sub(r"[^0-9X]", "", str(item.get("isbn") or "").upper()) or None
        results.append({
            "id": book_id,
            "title": title,
            "authors": authors,
            "url": urljoin(BASE, url) if url else f"{BASE}/ksiazka/{book_id}",
            "cover_url": urljoin(BASE, cover) if cover else None,
            "series": None,
            "isbn": isbn,
            "rating": None,  # the suggestion "rating" field has an undocumented scale
        })
        if len(results) >= limit:
            break
    return results


def suggest(query: str, limit: int = 12) -> list[dict]:
    """The site's autocomplete – best for a plain title (adding the author name confuses it)."""
    return parse_suggestions(_get_json(f"{BASE}/searcher/getsuggestions?phrase={quote_plus(query)}"), limit)


def search(query: str, limit: int = 12) -> list[dict]:
    # 1) JSON autocomplete endpoint – cheap and stable when it works
    try:
        found = suggest(query, limit)
        if found:
            return found
    except Exception:
        pass
    # 2) fall back to parsing the HTML search results page
    return search_html(query, limit)


def parse_cards(container, limit: int = 12) -> list[dict]:
    """Book cards as lubimyczytac lists them (search results, series pages, tag pages)."""
    results, seen = [], set()
    for a in container.select('a[href*="/ksiazka/"]'):
        href = a.get("href", "")
        m = re.search(r"/ksiazka/(\d+)", href)
        if not m or m.group(1) in seen:
            continue
        title = _clean(a.get_text()) or _clean(a.get("title"))
        if not title:
            continue  # cover link – the title link with text comes next
        seen.add(m.group(1))
        card = _result_card(a, container)
        authors = []
        for au in card.select('a[href*="/autor/"]'):
            name = _clean(au.get_text())
            if name and name not in authors:
                authors.append(name)
        img = card.find("img")
        cover = None
        if img is not None:
            cover = img.get("data-src") or img.get("src")
            if cover and cover.startswith("data:"):
                cover = None
        series = None
        cyc = card.find(string=re.compile(r"Cykl:"))
        if cyc:
            series = _clean(cyc.parent.get_text() if cyc.parent else cyc).replace("Cykl:", "").strip()
        cyc_a = card.select_one('a[href*="/cykl/"]')
        rating = None
        rt = card.find(string=re.compile(r"^\s*\d+,\d\s*$"))
        if rt:
            rating = float(rt.strip().replace(",", "."))
        results.append({
            "id": m.group(1),
            "title": title,
            "authors": authors,
            "url": urljoin(BASE, href),
            "cover_url": urljoin(BASE, cover) if cover else None,
            "series": series or None,
            "series_url": urljoin(BASE, cyc_a["href"]) if cyc_a is not None and cyc_a.get("href") else None,
            "rating": rating,
        })
        if len(results) >= limit:
            break
    return results


def search_html(query: str, limit: int = 12) -> list[dict]:
    soup = _get(f"{BASE}/szukaj/ksiazki?phrase={quote_plus(query)}")
    return parse_cards(soup.find(id="ksiazki") or soup, limit)


def _wait() -> None:
    global _last_request
    with _rate_lock:  # be polite: serialise and space out requests
        wait = config.LC_REQUEST_DELAY - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()


def _search_page(phrase: str, page: int) -> BeautifulSoup:
    """Result page N of the book search. Page 1 is the normal page; the following ones come from the
    same endpoint the site's own "Następne" button calls (a plain GET with &page= returns page 1 again)."""
    if page == 1:
        return _get(f"{BASE}/szukaj/ksiazki?phrase={quote_plus(phrase)}")
    _wait()
    r = http.session().post(f"{BASE}/searcher/getNextResults/ksiazki", timeout=25,
                            data={"page": page, "listId": "ksiazki", "phrase": phrase, "paginatorType": "Standard"},
                            headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE}/szukaj/ksiazki"})
    r.raise_for_status()
    try:
        html = ((r.json() or {}).get("data") or {}).get("content") or ""
    except ValueError:
        html = r.text
    return BeautifulSoup(html, "lxml")


def _max_page(soup: BeautifulSoup) -> int:
    el = soup.select_one("[data-maxpage]")
    try:
        return int(el["data-maxpage"]) if el is not None else 1
    except (ValueError, KeyError):
        return 1


def search_author_books(name: str, max_pages: int = 20) -> list[dict]:
    """Books of an author as lubimyczytac's search lists them (all result pages, up to max_pages).

    lubimyczytac asks robots not to crawl its per-author catalogue (/katalog/ksiazki?authors[]=…)
    or the fetchAuthorBooks endpoint, so this uses the public search instead and keeps the cards
    that name this author."""
    out, seen_ids = [], set()
    want = _norm(name)
    last = max_pages
    for page in range(1, max_pages + 1):
        try:
            soup = _search_page(name, page)
        except Exception as e:
            if page == 1:
                raise
            log.warning("lubimyczytac search page %d for %r failed: %s", page, name, e)
            break  # keep what the earlier pages gave
        if page == 1:
            last = min(max_pages, _max_page(soup))
        cards = parse_cards(soup.find(id="ksiazki") or soup, limit=200)
        new = [c for c in cards if c["id"] not in seen_ids]
        if not new:
            break
        for c in new:
            seen_ids.add(c["id"])
            if any(_norm(a) == want for a in c["authors"]):
                out.append(c)
        if page >= last:
            break
    return out


def book_language(url: str) -> str | None:
    """Language of one lubimyczytac book page ("pl", "en", or the label as written)."""
    soup = _get(url)
    txt = (_label_value(soup, "Język:") or "").lower()
    if "pol" in txt:
        return "pl"
    if "ang" in txt:
        return "en"
    return txt[:20] or None


SERIES_TOM = re.compile(r"\(tom\s*([\d.,]+)(?:\s*-\s*([\d.,]+))?\)", re.I)


def parse_series_page(html: str, url: str) -> dict:
    """All volumes of a cycle (/cykl/...): [{"index", "index_to", "title", "authors", "url", "cover_url"}]."""
    soup = BeautifulSoup(html, "lxml")
    name = _clean((soup.find("h1").get_text() if soup.find("h1") else "")) or None
    volumes = []
    m_id = re.search(r"/cykl/(\d+)", url or "")
    cycle_id = m_id.group(1) if m_id else None
    for c in parse_cards(soup, limit=500):
        # the page also shows recommendations, new releases etc.: keep only cards that say they belong
        # to *this* cycle ("Cykl: <name> (tom N)" linking to the same /cykl/<id>/)
        cm = re.search(r"/cykl/(\d+)", c.get("series_url") or "")
        if cm:
            if cycle_id and cm.group(1) != cycle_id:
                continue
        else:  # "Cykl: …" as plain text: compare the cycle name with the page heading
            label = re.sub(r"\s*\(tom[^)]*\)\s*$", "", c.get("series") or "", flags=re.I)
            if not label or not name or _norm(label) != _norm(name):
                continue
        m = SERIES_TOM.search(c.get("series") or "")
        idx = to = None
        if m:
            try:
                idx = float(m.group(1).replace(",", "."))
                to = float(m.group(2).replace(",", ".")) if m.group(2) else None
            except ValueError:
                pass
        volumes.append({"index": idx, "index_to": to, "title": c["title"], "authors": c["authors"],
                        "url": c["url"], "cover_url": c["cover_url"]})
    return {"name": name, "url": url, "volumes": volumes}


def fetch_series(url: str) -> dict:
    soup = _get(url)
    return parse_series_page(str(soup), url)


ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
         "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15}
VOL_WORD = r"(?:tom|t\.|ksi[eę]ga|cz[eę][sś][cć]|cz\.|vol\.?|volume|book|part|#)"
JUNK = re.compile(r"(opracowanie|streszczenie|analiza|interpretacja|\bbryk\b|\bpakiet|\bkomplet|\bzestaw|\bbox\b|"
                  r"kolekcja|materia[lł]y pomocnicze|pomocnik|ćwiczenia|z opracowaniem|powie[sś][cć] graficzna|"
                  r"\bkomiks|do kolorowania|kucharska|i filozofia|adaptacj|na motywach|graphic novel|companion)", re.I)
UNKNOWN_AUTHORS = {"unknown", "nieznany", "autor nieznany", "anonim", "anonymous", "various", "praca zbiorowa"}


def _volume_numbers(title: str) -> tuple[str, set[int]]:
    """("Pan Lodowego Ogrodu - księga II" → ("pan lodowego ogrodu", {2})). Volume markers are cut
    from the title; other numbers stay in it ("Rok 1984", "Odyseja kosmiczna 2010")."""
    t = unicodedata.normalize("NFC", title or "")
    nums: set[int] = set()

    def take(m):
        v = m.group(1).lower()
        n = int(v) if v.isdigit() else ROMAN.get(v)
        if n is not None and n < 100:
            nums.add(n)
            return " "
        return m.group(0)

    t = re.sub(rf"[\s.,:;–—-]*\(?\b{VOL_WORD}\s*([0-9]{{1,2}}|[ivxIVX]{{1,4}})\b\)?", take, t, flags=re.I)
    t = re.sub(r"\((\d{1,2})\)", take, t)                      # "Opowiem ci o zbrodni (2)"
    t = re.sub(r"(?<=\D)\s+(\d{1,2})\s*$", take, t)            # "Opowiem ci o zbrodni 2"
    t = re.sub(r"[\s.,:;–—-]+([IVX]{1,4})\s*$", take, t)        # "Diuna II" (capitals only)
    return _norm(t), nums


def _name_tokens(name: str) -> list[str]:
    return [x for x in _norm(name).split() if x]


def author_score(ours: list[str], theirs: list[str]) -> float:
    """1.0 same person, ~0.9 same surname, low for other people. Word order and initials don't matter
    ("Sapkowski Andrzej", "J.R.R. Tolkien" = "John Ronald Reuel Tolkien")."""
    best = 0.0
    for a in ours:
        ta = _name_tokens(a)
        for b in theirs:
            tb = _name_tokens(b)
            if not ta or not tb:
                continue
            if sorted(ta) == sorted(tb):
                return 1.0
            long_a = {x for x in ta if len(x) > 2}
            long_b = {x for x in tb if len(x) > 2}
            common = long_a & long_b
            surnames = {ta[-1], ta[0], tb[-1], tb[0]}
            if common & surnames and (len(common) > 1 or common - {ta[0], tb[0]} or ta[0] == tb[-1] or tb[0] == ta[-1]):
                # same surname – are the first names compatible (equal, or matching initials)?
                rest_a = [x for x in ta if x not in common]
                rest_b = [x for x in tb if x not in common]
                ok = not rest_a or not rest_b or rest_a[0][0] == rest_b[0][0]
                best = max(best, 0.95 if ok else 0.35)  # same surname, other first name: another person
            else:
                # spelling variants ("Dostojewski"/"Dostoevsky"): only a near-identical whole name counts
                r = SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
                best = max(best, r if r >= 0.85 else r * 0.4)
    return best


def _title_sim(a: str, b: str) -> float:
    """1.0 for the same title; a title that only *starts* the other one ("Hobbit" / "Hobbit, czyli tam
    i z powrotem", but also "Solaris" / "Solaris. Niezwyciężony") is a weak match."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = SequenceMatcher(None, a, b).ratio()
    if b.startswith(a + " ") or a.startswith(b + " "):
        r = max(r, 0.7)
    return r


def title_score(ours: str, theirs: str, index: float | None = None) -> float:
    base_a, nums_a = _volume_numbers(ours)
    base_b, nums_b = _volume_numbers(theirs)
    t = _title_sim(base_a, base_b)
    if not nums_a and index is not None and float(index).is_integer():
        nums_a_known = {int(index)} if nums_b else set()
    else:
        nums_a_known = nums_a
    if nums_a_known and nums_b:
        if nums_a_known != nums_b:
            t *= 0.5                      # another volume of the same series
    elif nums_a_known and not nums_b:
        t *= 0.75 if t < 1 or 1 not in nums_a_known else 0.95
    elif nums_b and not nums_a:
        t *= 0.85
    if JUNK.search(theirs or "") and not JUNK.search(ours or ""):
        t *= 0.6                          # study guides, box sets
    return t


def _known_authors(authors: list[str]) -> list[str]:
    return [a for a in authors or [] if a and _norm(a) not in UNKNOWN_AUTHORS]


def score(candidate: dict, title: str, authors: list[str], index: float | None = None) -> float:
    t = title_score(title, candidate.get("title") or "", index)
    authors = _known_authors(authors)
    if authors and candidate.get("authors"):
        a = author_score(authors, candidate["authors"])
        s = 0.6 * t + 0.4 * a
        if a < 0.5:
            s = min(s, 0.6)  # somebody else's book – never good enough to apply automatically
        if t < 0.65:
            s = min(s, 0.6)  # same author, but another book
        return s
    return t * 0.7  # no author to compare: only a suggestion, never applied automatically


def _search_title(title: str) -> str:
    """Title for searching: without "(2)", "tom 3" and the like."""
    t = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", title or "")
    t = re.sub(rf"[\s.,:;–—-]*\b{VOL_WORD}\s*([0-9]{{1,2}}|[ivxIVX]{{1,4}})\b", " ", t, flags=re.I)
    return _clean(t) or _clean(title)


def _gather(queries: list[tuple[str, str]], title: str, authors: list[str], index=None) -> list[dict]:
    """Run searches ("suggest" | "html", query) and score the merged candidates."""
    uniq: dict[str, dict] = {}
    done = set()
    for kind, q in queries:
        if not q or (kind, q) in done:
            continue
        done.add((kind, q))
        try:
            found = suggest(q) if kind == "suggest" else author_catalogue(q) if kind == "author" else search_html(q)
        except Exception as e:
            log.info("lubimyczytac %s search for %r failed: %s", kind, q, e)
            continue
        for c in found:
            c["score"] = round(score(c, title, authors, index), 3)
            old = uniq.get(c["id"])
            if old is None or c["score"] > old["score"] or (len(c.get("authors") or []) > len(old.get("authors") or [])):
                if old is not None:  # keep the richer data (series from HTML, all authors)
                    c = {**old, **{k: v for k, v in c.items() if v not in (None, [], "")}}
                    c["score"] = round(score(c, title, authors, index), 3)
                uniq[c["id"]] = c
    return sorted(uniq.values(), key=lambda c: c["score"], reverse=True)


def _surname(name: str) -> str:
    if "," in name:  # "King, Stephen"
        return _clean(name.split(",")[0])
    parts = _clean(name).split()
    return parts[-1] if parts else ""


def _surnames(name: str) -> list[str]:
    """Likely surname(s): "Stephen King" → King; "King Stephen" (as some files have it) can't be told
    apart, so both words are tried there – the last one first."""
    if "," in name:
        return [_surname(name)]
    parts = [p for p in _clean(name).split() if len(p.strip(".")) > 2]
    if not parts:
        return []
    return [parts[-1]] if len(parts) == 1 else [parts[-1], parts[0]]


def author_catalogue(name: str) -> list[dict]:
    """Every book lubimyczytac lists for an author (all search pages), cached for a week.
    Finds books whose title alone is too common for the search ("Misery", "Podpalaczka")."""
    from . import author_books
    out = []
    for b in author_books.books(name) or []:
        m = re.search(r"/ksiazka/(\d+)", b.get("url") or "")
        if m:
            out.append({"id": m.group(1), "title": b["title"], "authors": b.get("authors") or [], "url": b["url"],
                        "cover_url": b.get("cover_url"), "series": None, "rating": b.get("rating")})
    return out


EXACT = 0.97  # same title and same author


def best_match(title: str, authors: list[str], isbn: str | None = None, index: float | None = None) -> dict | None:
    """Best lubimyczytac candidate for a book: title AND author must agree.

    Searches go from cheap to thorough and stop as soon as the same title by the same author turns up:
      1. the site's autocomplete with the bare title (best for distinctive titles),
      2. autocomplete with "title surname" (common-word titles: "Misery King"),
      3. the author's whole catalogue on lubimyczytac (cached; finds the rest),
      4. the full search with the title, then with "title author".
    An ISBN only adds candidates – it is never trusted on its own.
    """
    st = _search_title(title)
    authors = _known_authors(authors)
    steps: list[list[tuple[str, str]]] = [[("suggest", st)]]
    if authors:
        steps.append([("suggest", f"{st} {x}") for x in _surnames(authors[0])])
        steps.append([("author", authors[0])])
    steps.append([("html", st)] + ([("html", f"{st} {authors[0]}")] if authors else []))
    ranked: list[dict] = []
    digits = re.sub(r"[^0-9X]", "", (isbn or "").upper())
    if len(digits) in (10, 13) and authors:
        # the same ISBN *and* the same author: the right book even when our title is in another
        # language ("The Shining" for "Lśnienie") – verify() checks the ISBN on the book page again
        try:
            for c in search_html(digits, limit=5):
                if author_score(authors, c.get("authors") or []) >= 0.9:
                    c["score"] = max(round(score(c, title, authors, index), 3), 0.9)
                    c["by_isbn"] = True
                    ranked.append(c)
        except Exception as e:
            log.info("lubimyczytac ISBN search failed: %s", e)
    for queries in steps:
        ranked = _merge(ranked, _gather(queries, title, authors, index))
        if ranked and ranked[0]["score"] >= EXACT:
            break
    if digits and ranked:
        for c in ranked:  # same ISBN *and* a plausible title/author: a small nudge
            if c.get("isbn") and c["isbn"] == digits and c["score"] >= 0.6:
                c["score"] = round(min(1.0, c["score"] + 0.1), 3)
        ranked.sort(key=lambda c: c["score"], reverse=True)
    return ranked[0] if ranked else None


def _merge(a: list[dict], b: list[dict]) -> list[dict]:
    uniq = {c["id"]: c for c in a}
    for c in b:
        if c["id"] not in uniq or c["score"] > uniq[c["id"]]["score"]:
            uniq[c["id"]] = c
    return sorted(uniq.values(), key=lambda c: c["score"], reverse=True)


def verify(details: dict, title: str, authors: list[str], isbn: str | None = None,
           index: float | None = None) -> float:
    """How well a fetched book page matches our book (0..1). Same scale as score()."""
    cand = {"title": details.get("title") or "", "authors": details.get("authors") or []}
    s = score(cand, title, authors, index)
    if details.get("series") and details.get("series_index") is not None and index is not None:
        if float(details["series_index"]) != float(index) and _sim(_search_title(title), details["title"]) < 1:
            s *= 0.8  # the book page says it's another volume
    if isbn and details.get("isbn") and re.sub(r"[^0-9X]", "", isbn.upper()) == details["isbn"].upper():
        if author_score(_known_authors(authors), cand["authors"]) >= 0.9:
            s = max(s, 0.9)  # same ISBN, same author: the title may just be in another language
        else:
            s = min(1.0, s + 0.15)  # a matching ISBN helps, but can't rescue a wrong author
    return round(s, 3)


def match(title: str, authors: list[str], isbn: str | None = None,
          min_score: float | None = None, index: float | None = None) -> dict | None:
    """Find, fetch and *verify* the lubimyczytac page for a book. None when not confident."""
    min_score = config.LC_MIN_SCORE if min_score is None else min_score
    best = best_match(title, authors, isbn, index)
    if not best or best["score"] < min_score:
        return None
    details = fetch_book(best["url"])
    if verify(details, title, authors, isbn, index) < min_score:
        return None
    return details


def candidates(title: str, authors: list[str], query: str | None = None, index: float | None = None) -> list[dict]:
    """Candidates for the "Match with lubimyczytac" dialog, best first."""
    if query:
        queries = [("suggest", query), ("html", query)]
    else:
        st = _search_title(title)
        queries = [("suggest", st)]
        known = _known_authors(authors)
        if known:
            queries += [("suggest", f"{st} {x}") for x in _surnames(known[0])] + [("author", known[0])]
        queries.append(("html", st))
    found = _gather(queries, title, authors, index)
    if query:
        return found[:20]
    # the author's catalogue adds many of their other books: keep the ones that resemble ours
    close = [c for c in found if c["score"] >= 0.45]
    return (close or found)[:20]


# ------------------------------------------------------------------ book page

def _meta(soup: BeautifulSoup, prop: str) -> str | None:
    el = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
    return el.get("content") if el and el.get("content") else None


def _label_value(soup: BeautifulSoup, label: str) -> str | None:
    """Find a value that follows a Polish label like 'Wydawnictwo:' (dt/dd or span pairs)."""
    node = soup.find(string=re.compile(r"^\s*" + re.escape(label) + r"\s*$"))
    if node is None:
        node = soup.find(string=re.compile(re.escape(label)))
    if node is None:
        return None
    el = node.parent
    # "Label: <a>Value</a>" inside the same element
    txt = _clean(el.get_text()).replace(label, "", 1).strip(" :")
    if txt:
        return txt
    # <dt>Label</dt><dd>Value</dd>
    sib = el.find_next_sibling()
    if sib is not None and sib.name in ("dd", "span", "div", "a") and _clean(sib.get_text()):
        return _clean(sib.get_text())
    return None


def _jsonld(soup: BeautifulSoup) -> dict:
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except (ValueError, TypeError):
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and item.get("@type") in ("Book", ["Book"]):
                return item
    return {}


def parse_book(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    ld = _jsonld(soup)

    title = _clean((soup.find("h1").get_text() if soup.find("h1") else "")) or \
        _clean(ld.get("name")) or _clean(_meta(soup, "og:title"))

    # Authors come from three places, each of which can be incomplete on its own (the JSON-LD often
    # names only the first author): the author links next to the title, the books:author meta tag
    # ("Neil Gaiman,  Terry Pratchett") and the JSON-LD. They are merged, in the order shown on the page.
    author_urls: dict[str, str] = {}
    h1 = soup.find("h1")
    header = None
    if h1 is not None:
        node = h1
        for _ in range(6):  # the smallest block around the title that holds the author links
            node = node.parent
            if node is None:
                break
            links = node.select('a[href*="/autor/"]')
            if links:
                header = node if len(links) <= 15 else None  # reached a page-wide block: don't trust it
                break
    scope = header or soup.find(class_=re.compile("author")) or soup
    for a in scope.select('a[href*="/autor/"]'):
        n = _clean(a.get_text())
        if n and n not in author_urls and len(author_urls) < 12:
            author_urls[n] = urljoin(BASE, a["href"])
    meta_names = [_clean(x) for x in re.split(r",", (_meta(soup, "books:author") or "").replace("\xa0", " ")) if _clean(x)]
    ld_names: list[str] = []
    ld_auth = ld.get("author")
    if isinstance(ld_auth, dict):
        ld_auth = [ld_auth]
    for a in ld_auth or []:
        if isinstance(a, dict) and a.get("name"):
            ld_names.append(_clean(a["name"]))
    authors: list[str] = []
    seen = set()
    for n in [*author_urls, *meta_names, *ld_names]:
        k = _norm(n)
        if n and k not in seen:
            seen.add(k)
            authors.append(n)
    authors = authors[:12]
    author_urls = {k: v for k, v in author_urls.items() if k in authors}

    description = ""
    desc_el = soup.find(id=re.compile(r"book-description|bookDescription|sBookDescriptionLong")) or \
        soup.find(class_=re.compile(r"collapse-content"))
    if desc_el is not None:
        for br in desc_el.find_all("br"):
            br.replace_with("\n")
        paragraphs = [_clean(p.get_text()) for p in desc_el.find_all("p")] or [desc_el.get_text()]
        description = "\n\n".join(p.strip() for p in paragraphs if p and p.strip())
    if not description:
        description = _clean(ld.get("description")) or _clean(_meta(soup, "og:description"))

    series, series_index = None, None
    series_url = None
    cyc_a = soup.select_one('a[href*="/cykl/"]')
    if cyc_a is not None:
        series_url = urljoin(BASE, cyc_a.get("href", ""))
    cyc = _label_value(soup, "Cykl:")
    if cyc:
        m = re.match(r"(.*?)\s*\(tom\s*([\d.,]+)(?:\s*-\s*[\d.,]+)?\)", cyc)
        if m:
            series = m.group(1).strip()
            try:
                series_index = float(m.group(2).replace(",", "."))
            except ValueError:
                pass
        else:
            series = cyc

    rating = None
    rv = _meta(soup, "books:rating:value")
    if rv:
        try:
            rating = round(float(rv.replace(",", ".")), 1)
        except ValueError:
            pass

    isbn = _meta(soup, "books:isbn") or ld.get("isbn")
    isbn = re.sub(r"[^0-9Xx]", "", isbn) if isbn else None

    # categories (/ksiazki/k/) are lubimyczytac's genres, e.g. "fantasy, science fiction";
    # tags (/ksiazki/t/) are free-form reader labels. Categories are split into one tag per genre.
    categories: list[str] = []
    for a in soup.select('a[href*="/ksiazki/k/"]'):
        for t in _clean(a.get_text()).split(","):
            t = t.strip()
            if t and t.lower() not in (x.lower() for x in categories) and len(t) < 40:
                categories.append(t)
    keywords: list[str] = []
    for a in soup.select('a[href*="/ksiazki/t/"]'):
        t = _clean(a.get_text())
        if t and t.lower() not in (x.lower() for x in categories + keywords) and len(t) < 40:
            keywords.append(t)
    tags = categories if config.LC_TAG_SOURCE == "categories" else categories + keywords
    from .genres import only_genres
    tags = only_genres(tags)

    language = None
    lang_txt = (_label_value(soup, "Język:") or "").lower()
    if "pol" in lang_txt:
        language = "pl"
    elif "ang" in lang_txt:
        language = "en"
    elif lang_txt:
        language = lang_txt[:20]

    pages = ld.get("numberOfPages")
    try:
        pages = int(pages) if pages else None
    except (TypeError, ValueError):
        pages = None
    if not pages:
        lp = _label_value(soup, "Liczba stron:")
        if lp and re.search(r"\d+", lp):
            pages = int(re.search(r"\d+", lp).group())

    published = _meta(soup, "books:release_date") or \
        _label_value(soup, "Data wydania:") or _label_value(soup, "Data 1. wyd. pol.:") or \
        _label_value(soup, "Data 1. wydania:")
    if published:
        m = re.search(r"\d{4}-\d{2}-\d{2}|\d{4}", published)
        published = m.group() if m else None

    cover = _meta(soup, "og:image")
    if cover and "nocover" in cover:
        cover = None

    return {
        "title": title,
        "authors": authors,
        "description": description,
        "publisher": _label_value(soup, "Wydawnictwo:"),
        "series": series,
        "series_index": series_index,
        "series_url": series_url,
        "translator": _label_value(soup, "Tłumacz:"),
        "rating": rating,
        "isbn": isbn,
        "tags": tags[:12],
        "categories": categories,
        "keywords": keywords,
        "language": language,
        "pages": pages,
        "published": published,
        "cover_url": cover,
        "lc_url": url,
        "author_urls": author_urls,
    }


def fetch_book(url: str) -> dict:
    if not url.startswith("http"):
        url = urljoin(BASE, url)
    soup = _get(url)
    return parse_book(str(soup), url)


# ------------------------------------------------------------------ authors

def find_author(name: str) -> dict | None:
    """Best-matching author page for a name: {'name', 'url', 'score'}."""
    candidates: list[dict] = []
    try:
        data = _get_json(f"{BASE}/searcher/getsuggestions?phrase={quote_plus(name)}")
        for item in _suggestion_items(data, "authors"):
            if item.get("url") and "/autor/" in item["url"]:
                candidates.append({"name": _clean(item.get("fullname") or item.get("title")),
                                   "url": urljoin(BASE, item["url"])})
    except Exception:
        pass
    if not candidates:
        soup = _get(f"{BASE}/szukaj/autorzy?phrase={quote_plus(name)}")
        for a in soup.select('a[href*="/autor/"]'):
            n = _clean(a.get_text())
            if n and not any(c["url"] == urljoin(BASE, a["href"]) for c in candidates):
                candidates.append({"name": n, "url": urljoin(BASE, a["href"])})
    best = None
    for c in candidates:
        sc = max(_sim(name, c["name"]),
                 _sim(" ".join(sorted(_norm(name).split())), " ".join(sorted(_norm(c["name"]).split()))))
        if best is None or sc > best["score"]:
            best = {**c, "score": round(sc, 3)}
    return best


def parse_author(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    person = {}
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "")
        except (ValueError, TypeError):
            continue
        for item in (data if isinstance(data, list) else data.get("@graph", [data])):
            if isinstance(item, dict) and item.get("@type") in ("Person", ["Person"]):
                person = item
                break
    name = _clean(soup.find("h1").get_text() if soup.find("h1") else "") or _clean(person.get("name"))
    photo = person.get("image") if isinstance(person.get("image"), str) else None
    photo = photo or _meta(soup, "og:image")
    if photo and re.search(r"no-?(photo|avatar|image)|default|placeholder", photo, re.I):
        photo = None
    bio = ""
    el = soup.find(id=re.compile(r"author-?description|authorDescription|about", re.I)) or \
        soup.find(class_=re.compile(r"author-?description|author__description|collapse-content"))
    if el is not None:
        for br in el.find_all("br"):
            br.replace_with("\n")
        bio = "\n\n".join(p for p in (_clean(x.get_text()) for x in (el.find_all("p") or [el])) if p)
    bio = bio or _clean(person.get("description")) or _clean(_meta(soup, "og:description"))

    def date_of(key, *labels):
        v = person.get(key)
        if not v:
            for lab in labels:
                v = _label_value(soup, lab)
                if v:
                    break
        m = re.search(r"\d{4}-\d{2}-\d{2}|\d{4}", v or "")
        return m.group() if m else None

    return {"name": name, "url": url, "photo_url": urljoin(BASE, photo) if photo else None,
            "bio": bio[:4000], "born": date_of("birthDate", "Urodzony:", "Data urodzenia:"),
            "died": date_of("deathDate", "Zmarły:", "Data śmierci:")}


def fetch_author(url: str) -> dict:
    soup = _get(url)
    return parse_author(str(soup), url)
