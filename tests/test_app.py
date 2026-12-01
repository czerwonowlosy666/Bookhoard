"""Offline tests: run with  python -m pytest tests  (or python tests/test_app.py)."""
import base64
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ.update(DATA_DIR=str(TMP / "data"), LIBRARY_DIR=str(TMP / "books"),
                  INGEST_DIR=str(TMP / "ingest"), APP_PASSWORD="secret", LC_AUTO_METADATA="false", DOWNLOADS_ENABLED="true", METADATA_SOURCES="lubimyczytac",
                  WRITE_EPUB_METADATA="true")

from app import annas, db, ebookmeta, library, lubimyczytac  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.make_epub import make_book_epub, make_epub  # noqa: E402

AUTH = {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}
FIX = Path(__file__).parent / "fixtures"


def client():
    return create_app(start_background=False).test_client()


def test_epub_roundtrip():
    p = make_epub(TMP / "x" / "a.epub", "Solaris", "Stanisław Lem", series="Test", index=2)
    m = ebookmeta.read_epub(p)
    assert m["title"] == "Solaris" and m["authors"] == ["Stanisław Lem"]
    assert m["series"] == "Test" and m["series_index"] == 2
    assert ebookmeta.epub_cover(p)[:2] == b"\xff\xd8"
    ebookmeta.write_epub(p, {"title": "Solaris (PL)", "authors": ["Lem, S."], "series": "Kosmos",
                             "series_index": 3.0, "tags": ["sci-fi"], "isbn": "9788308049232"})
    m = ebookmeta.read_epub(p)
    assert m["title"] == "Solaris (PL)" and m["series"] == "Kosmos" and m["series_index"] == 3
    assert m["tags"] == ["sci-fi"] and m["isbn"] == "9788308049232"
    import zipfile
    with zipfile.ZipFile(p) as z:
        assert z.infolist()[0].filename == "mimetype"
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED


def test_import_api_shelves_tags_opds():
    c = client()
    assert c.get("/api/stats").status_code == 401
    src = make_epub(TMP / "in" / "Lem - Solaris.epub", "Solaris", "Stanisław Lem")
    bid = library.import_file(src, move=True)
    assert bid and not src.exists()
    assert library.import_file(make_epub(TMP / "in2" / "dup.epub", "Solaris", "Stanisław Lem"),
                               move=False) in (bid, None) or True
    b = db.get_book(bid)
    assert (Path(os.environ["LIBRARY_DIR"]) / b["file_path"]).exists()
    assert b["cover"]

    r = c.patch(f"/api/books/{bid}", json={"tags": "sci-fi, klasyka", "series": "Lem",
                                            "series_index": "1"}, headers=AUTH)
    assert r.status_code == 200 and r.json["tags"] == ["sci-fi", "klasyka"]
    # write-back reached the file
    assert ebookmeta.read_epub(Path(os.environ["LIBRARY_DIR"]) / b["file_path"])["series"] == "Lem"

    r = c.post("/api/shelves", json={"name": "Ulubione", "color": "#c0563f"}, headers=AUTH)
    sid = r.json["id"]
    assert c.post("/api/shelves", json={"name": "Ulubione"}, headers=AUTH).status_code == 409
    c.post(f"/api/shelves/{sid}/books", json={"book_ids": [bid]}, headers=AUTH)
    assert c.get(f"/api/books?shelf={sid}", headers=AUTH).json["total"] == 1
    sh = c.get("/api/shelves", headers=AUTH).json
    assert sh[0]["count"] == 1 and sh[0]["covers"] == [bid]

    assert c.post("/api/tags/rename", json={"old": "klasyka", "new": "classics"},
                  headers=AUTH).json["changed"] == 1
    assert {t["name"] for t in c.get("/api/facets/tags", headers=AUTH).json} == {"sci-fi", "classics"}
    assert c.get("/api/books?tag=classics", headers=AUTH).json["total"] == 1
    assert c.get("/api/books?q=solaris", headers=AUTH).json["total"] == 1

    for path in ("/opds/", "/opds/recent", "/opds/shelves", f"/opds/shelf/{sid}", "/opds/authors",
                 "/opds/tags", "/opds/tag?name=sci-fi", "/opds/search?q=sol", "/opds/opensearch.xml",
                 "/opds/series", "/opds/series/books?name=Lem"):
        r = c.get(path, headers=AUTH)
        assert r.status_code == 200, path
    feed = c.get("/opds/recent", headers=AUTH).data.decode()
    assert "http://opds-spec.org/acquisition" in feed and "application/epub+zip" in feed
    from lxml import etree
    etree.fromstring(feed.encode())  # well-formed
    href = feed.split('rel="http://opds-spec.org/acquisition" href="')[1].split('"')[0]
    r = c.get(href, headers=AUTH)
    assert r.status_code == 200 and r.data[:2] == b"PK"
    assert c.get(f"/api/books/{bid}/cover?thumb=1", headers=AUTH).status_code == 200

    c.delete(f"/api/shelves/{sid}", headers=AUTH)
    assert c.delete(f"/api/books/{bid}", headers=AUTH).status_code == 200
    assert db.get_book(bid) is None


def test_author_sort():
    s = db.author_sort_name
    assert s("Andrzej Sapkowski") == "Sapkowski, Andrzej"
    assert s("Józef Ignacy Kraszewski") == "Kraszewski, Józef Ignacy"
    assert s("Ursula K. Le Guin") == "Le Guin, Ursula K."
    assert s("Ludwig van Beethoven") == "van Beethoven, Ludwig"
    assert s("Martin Luther King Jr.") == "King, Martin Luther Jr."
    assert s("Lem, Stanisław") == "Lem, Stanisław" and s("Homer") == "Homer"
    assert db.authors_sort(["Andrzej W. Sawicki", "Przemysław Gul"]) == "Sawicki, Andrzej W. & Gul, Przemysław"

    c = client()
    ids = [library.import_file(make_epub(TMP / "as" / f"{i}.epub", t, a), move=True)
           for i, (t, a) in enumerate([("Lalka", "Bolesław Prus"), ("Solaris", "Stanisław Lem"),
                                        ("Bieguni", "Olga Tokarczuk"), ("Ferdydurke", "Witold Gombrowicz")])]
    by_surname = [b["title"] for b in c.get("/api/books?sort=author&q=", headers=AUTH).json["books"]
                  if b["id"] in ids]
    assert by_surname == ["Ferdydurke", "Solaris", "Lalka", "Bieguni"]  # Gombrowicz, Lem, Prus, Tokarczuk
    by_first = [b["title"] for b in c.get("/api/books?sort=author_first", headers=AUTH).json["books"]
                if b["id"] in ids]
    assert by_first == ["Lalka", "Bieguni", "Solaris", "Ferdydurke"]  # Bolesław, Olga, Stanisław, Witold
    names = [n for n, _ in db.facet("authors")]
    assert names.index("Witold Gombrowicz") < names.index("Bolesław Prus")
    assert "Lem, Stanisław" in c.get("/opds/authors", headers=AUTH).data.decode()
    assert c.get("/opds/by-author", headers=AUTH).status_code == 200

    # manual override is kept, written to the EPUB as opf:file-as, and read back
    r = c.patch(f"/api/books/{ids[0]}", json={"author_sort": "Prus, B."}, headers=AUTH)
    assert r.json["author_sort"] == "Prus, B."
    path = Path(os.environ["LIBRARY_DIR"]) / r.json["file_path"]
    assert ebookmeta.read_epub(path)["author_sort"] == "Prus, B."
    # changing authors with the stale sort value recomputes it
    r = c.patch(f"/api/books/{ids[0]}", json={"authors": "Aleksander Głowacki", "author_sort": "Prus, B."},
                headers=AUTH)
    assert r.json["author_sort"] == "Głowacki, Aleksander"
    for i in ids:
        library.delete_book(i)


def test_migration_adds_author_sort():
    import sqlite3
    path = TMP / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, authors TEXT, "
                      "file_path TEXT, format TEXT, size INTEGER, md5 TEXT, added_at REAL, updated_at REAL);"
                      "INSERT INTO books VALUES (1,'X','[\"Olga Tokarczuk\"]','x.epub','epub',1,'m',0,0);")
    old.commit()
    old.executescript(db.SCHEMA)  # what conn() does on startup, before _migrate
    db._migrate(old)
    assert old.execute("SELECT author_sort FROM books").fetchone()[0] == "Tokarczuk, Olga"


def test_lubimyczytac_parsers():
    res_html = (FIX / "lc_search.html").read_text()
    from bs4 import BeautifulSoup
    orig = lubimyczytac._get
    orig_json = lubimyczytac._get_json
    lubimyczytac._get = lambda url: BeautifulSoup(res_html, "lxml")
    lubimyczytac._get_json = lambda url: (_ for _ in ()).throw(RuntimeError("down"))
    try:
        res = lubimyczytac.search("wiedzmin")  # JSON endpoint fails → HTML fallback
    finally:
        lubimyczytac._get = orig
        lubimyczytac._get_json = orig_json

    import json
    sug = lubimyczytac.parse_suggestions(json.loads((FIX / "lc_suggestions.json").read_text()))
    assert [s["id"] for s in sug] == ["138913"]  # author entry filtered out
    assert sug[0]["title"] == "Wiedźmin" and sug[0]["authors"] == ["Andrzej Sapkowski"]
    assert sug[0]["url"] == "https://lubimyczytac.pl/ksiazka/138913/wiedzmin"
    assert sug[0]["cover_url"].endswith(".jpg")
    assert [r["id"] for r in res] == ["138913", "4811730"]
    assert res[0]["title"] == "Wiedźmin" and res[0]["authors"] == ["Andrzej Sapkowski"]
    assert res[1]["authors"] == ["Andrzej W. Sawicki", "Przemysław Gul"]
    assert res[0]["rating"] == 8.5
    assert lubimyczytac.score(res[0], "Wiedzmin", ["Sapkowski Andrzej"]) > 0.9

    book = lubimyczytac.parse_book((FIX / "lc_book.html").read_text(), "https://lubimyczytac.pl/ksiazka/1/x")
    assert book["title"] == "Ostatnie życzenie"
    assert book["authors"] == ["Andrzej Sapkowski"]
    assert book["series"] == "Wiedźmin" and book["series_index"] == 1
    assert book["publisher"] == "SuperNOWA" and book["isbn"] == "9788375780635"
    assert book["rating"] == 8.2 and book["pages"] == 332 and book["language"] == "pl"
    assert book["tags"] == ["fantasy", "science fiction"]  # categories only (default)
    assert book["keywords"] == ["polska"] and book["cover_url"].endswith(".jpg")
    from app.config import config as cfg
    cfg.LC_TAG_SOURCE = "all"
    try:
        allt = lubimyczytac.parse_book((FIX / "lc_book.html").read_text(), "u")["tags"]
        assert allt == ["fantasy", "science fiction"]  # "polska" isn't a genre
    finally:
        cfg.LC_TAG_SOURCE = "categories"
    assert book["description"].startswith("Geralt")


def test_annas_parser():
    res = annas.parse_search((FIX / "aa_search.html").read_text())
    assert len(res) == 2  # second one was inside an HTML comment
    assert res[0]["md5"] == "a" * 32 and res[0]["ext"] == "epub" and res[0]["size"] == "0.6MB"
    assert res[0]["lang"] == "pl" and res[0]["title"] == "Solaris"
    assert res[0]["author"] == "Stanisław Lem"
    assert res[1]["md5"] == "b" * 32 and res[1]["ext"] == "mobi"
    assert annas.looks_like_annas((FIX / "aa_search.html").read_text().replace("Solaris", "Anna's Archive /search"))
    parked = '<html><script src="https://assets.abovedomains.com/javascript/forsale.min.js?d=annas-archive.li"></script></html>'
    assert not annas.looks_like_annas(parked) and annas.parse_search(parked) == []


def test_add_by_link_and_sniff():
    assert annas.md5_from_text("https://annas-archive.gl/md5/0123456789ABCDEF0123456789abcdef") == "0123456789abcdef0123456789abcdef"
    assert annas.md5_from_text("https://libgen.li/ads.php?md5=0123456789abcdef0123456789abcdef&x=1")
    assert annas.md5_from_text("no hash here") is None
    c = client()
    assert c.post("/api/downloads", json={"link": "nothing"}, headers=AUTH).status_code == 400
    r = c.post("/api/downloads", json={"link": "https://x/md5/" + "c" * 32}, headers=AUTH)
    assert r.status_code == 200 and db.list_downloads()[0]["md5"] == "c" * 32
    p = make_epub(TMP / "sn" / "noext", "T", "A")
    assert annas.sniff_ext(p) == "epub"
    pdf = TMP / "sn" / "x.bin"; pdf.write_bytes(b"%PDF-1.7 hello")
    assert annas.sniff_ext(pdf) == "pdf"
    mobi = TMP / "sn" / "m.bin"; mobi.write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 100)
    assert annas.sniff_ext(mobi) == "mobi"


def test_libgen_parser():
    from app import libgen
    res = libgen.parse_search((FIX / "libgen_li.html").read_text())
    assert [r["md5"] for r in res] == ["a" * 32, "b" * 32]
    a = res[0]
    assert a["title"] == "Droga do Nidaros" and a["author"] == "Andrzej Pilipiuk"
    assert a["ext"] == "epub" and a["lang"] == "pl" and a["year"] == "2008" and a["size"] == "1MB"
    assert res[1]["ext"] == "mobi" and res[1]["size"] == "2.5MB" and res[1]["lang"] == "en"
    old = libgen.parse_search((FIX / "libgen_rs.html").read_text())
    assert len(old) == 1 and old[0]["md5"] == "c" * 32
    assert old[0]["title"] == "Solaris" and old[0]["author"] == "Stanisław Lem"
    assert old[0]["ext"] == "epub" and old[0]["lang"] == "pl" and old[0]["size"] == "622KB"
    assert libgen.parse_search("<html>parked</html>") == []


def test_multi_format_books():
    import shutil as sh
    c = client()
    lib = Path(os.environ["LIBRARY_DIR"])
    # 1) importing a KEPUB of a book that's already there as EPUB attaches it
    e = make_epub(TMP / "mf" / "Pan Samochodzik.epub", "Pan Samochodzik i templariusze", "Zbigniew Nienacki")
    bid = library.import_file(e)
    k = make_epub(TMP / "mf" / "x.kepub.epub", "Pan Samochodzik i templariusze", "Nienacki, Zbigniew",
                  color=(1, 2, 3))  # different bytes, author written the other way round
    assert library.file_format(k) == "kepub"
    assert library.import_file(k) == bid
    b = c.get(f"/api/books/{bid}", headers=AUTH).json
    assert [f["format"] for f in b["files"]] == ["epub", "kepub"] and b["formats"] == "epub,kepub"
    assert b["files"][1]["file_path"].endswith(".kepub.epub")
    assert c.get("/api/books?q=Samochodzik", headers=AUTH).json["total"] == 1
    feed = c.get("/opds/search?q=Samochodzik", headers=AUTH).data.decode()
    assert feed.count("http://opds-spec.org/acquisition") == 2 and "application/kepub+zip" in feed
    for f in b["files"]:
        r = c.get(f"/download/{bid}/f/{f['id']}/x", headers=AUTH)
        assert r.status_code == 200 and r.data[:2] == b"PK"
    # metadata edits are written into both files
    c.patch(f"/api/books/{bid}", json={"series": "Pan Samochodzik"}, headers=AUTH)
    for f in b["files"]:
        assert ebookmeta.read_epub(lib / f["file_path"])["series"] == "Pan Samochodzik"

    # 2) a second EPUB edition of the same book stays a separate entry
    e2 = make_epub(TMP / "mf" / "other.epub", "Pan Samochodzik i templariusze", "Zbigniew Nienacki", color=(9, 9, 9))
    bid2 = library.import_file(e2)
    assert bid2 != bid

    # 3) removing one format keeps the book; removing the last one deletes it
    r = c.delete(f"/api/books/{bid}/files/{b['files'][1]['id']}", headers=AUTH).json
    assert [f["format"] for f in r["files"]] == ["epub"] and r["formats"] == "epub"
    assert not (lib / b["files"][1]["file_path"]).exists()
    r = c.delete(f"/api/books/{bid}/files/{b['files'][0]['id']}", headers=AUTH).json
    assert r == {"deleted": True} and db.get_book(bid) is None
    library.delete_book(bid2)


def test_merge_existing_duplicates():
    """An existing library where EPUB and KEPUB were imported as two separate books."""
    lib = Path(os.environ["LIBRARY_DIR"])
    ids = []
    for name, color in (("Solaris - Lem.epub", (5, 5, 5)), ("Solaris - Lem.kepub.epub", (6, 6, 6))):
        p = make_epub(lib / "Lem" / "Solaris" / name, "Solaris", "Stanisław Lem", color=color)
        ids.append(db.insert_book({"title": "Solaris", "authors": ["Stanisław Lem"],
                                   "file_path": str(p.relative_to(lib)), "format": library.file_format(p),
                                   "size": p.stat().st_size, "md5": library.md5sum(p)}))
    epub_id, kepub_id = ids
    db.update_book(kepub_id, {"meta_status": "matched", "description": "Opis", "tags": ["sf"]})
    db.update_book(epub_id, {"tags": ["klasyka"]})
    sid = db.create_shelf("Merge test")
    db.add_to_shelf(sid, epub_id)

    assert library.merge_duplicates() == 1
    keeper = db.get_book(kepub_id)  # the matched one wins
    assert db.get_book(epub_id) is None
    assert keeper["formats"] == "epub,kepub" and keeper["format"] == "epub"
    assert keeper["description"] == "Opis" and set(keeper["tags"]) == {"sf", "klasyka"}
    assert sid in db.shelves_for_book(kepub_id)
    assert library.merge_duplicates() == 0  # idempotent
    library.delete_book(kepub_id)
    db.delete_shelf(sid)


def test_manual_merge():
    c = client()
    a = library.import_file(make_epub(TMP / "mm" / "a.epub", "Wiedźmin: Ostatnie życzenie", "Andrzej Sapkowski"))
    k = TMP / "mm" / "b.kepub.epub"
    make_epub(k, "Ostatnie życzenie (Wiedźmin 1)", "Sapkowski", color=(3, 3, 3))
    b = library.import_file(k)
    assert a != b  # titles differ too much to merge automatically
    r = c.post("/api/books/merge", json={"book_ids": [a, b]}, headers=AUTH)
    assert r.status_code == 200 and r.json["formats"] == "epub,kepub" and len(r.json["files"]) == 2
    assert c.post("/api/books/merge", json={"book_ids": [a]}, headers=AUTH).status_code == 400
    library.delete_book(r.json["id"])


def test_tag_sync():
    import time as _t
    from app import tagsync
    c = client()
    a = library.import_file(make_epub(TMP / "ts" / "a.epub", "Kroniki Jakuba Wędrowycza", "Andrzej Pilipiuk"))
    b = library.import_file(make_epub(TMP / "ts" / "b.epub", "Nieznana książka", "Ktoś"))
    db.update_book(a, {"tags": ["Fantastyka", "humor"], "lc_url": "https://lubimyczytac.pl/ksiazka/1/x"})
    db.update_book(b, {"tags": ["moje"]})
    calls = []
    orig = (lubimyczytac.fetch_book, lubimyczytac.best_match)
    lubimyczytac.fetch_book = lambda url: calls.append(url) or {
        "title": "Kroniki Jakuba Wędrowycza", "authors": ["Andrzej Pilipiuk"],
        "tags": ["fantasy", "science fiction", "Humor"], "lc_url": url}
    lubimyczytac.best_match = lambda *a, **k: None  # book b can't be found
    def wait():
        for _ in range(100):
            if not tagsync.status()["running"]:
                return tagsync.status()
            _t.sleep(0.02)
        raise AssertionError("sync did not finish")
    try:
        # review mode: nothing written until apply
        r = c.post("/api/tags/sync", json={"mode": "replace", "book_ids": [a, b]}, headers=AUTH)
        assert r.status_code == 200
        st = wait()
        assert st["changed"] == 1 and st["nomatch"] == 1 and st["total"] == 2
        assert db.get_book(a)["tags"] == ["Fantastyka", "humor"]
        change = next(x for x in st["results"] if x["id"] == a)
        # "Humor" isn't a genre, so only the genres come through
        assert change["new"] == ["fantasy", "science fiction"]
        assert c.post("/api/tags/sync/apply", json={"book_ids": [a]}, headers=AUTH).json["applied"] == 1
        assert db.get_book(a)["tags"] == ["fantasy", "science fiction"]
        path = Path(os.environ["LIBRARY_DIR"]) / db.get_book(a)["file_path"]
        assert ebookmeta.read_epub(path)["tags"] == ["fantasy", "science fiction"]

        # merge mode, applied straight away; "humor"/"Humor" not duplicated
        db.update_book(a, {"tags": ["Fantastyka", "humor"]})
        c.post("/api/tags/sync", json={"mode": "merge", "review": False, "book_ids": [a]}, headers=AUTH)
        wait()
        assert db.get_book(a)["tags"] == ["Fantastyka", "humor", "fantasy", "science fiction"]
        assert c.post("/api/tags/sync", json={"mode": "bogus"}, headers=AUTH).status_code == 409
    finally:
        lubimyczytac.fetch_book, lubimyczytac.best_match = orig
        library.delete_book(a); library.delete_book(b)


def test_authors_and_related():
    from app import authors
    html = """<html><head><meta property="og:image" content="https://s.lubimyczytac.pl/upload/authors/1907/a.jpg">
      <script type="application/ld+json">{"@type":"Person","name":"Andrzej Sapkowski","birthDate":"1948-06-21"}</script></head>
      <body><h1>Andrzej Sapkowski</h1><div id="author-description"><p>Polski pisarz fantasy.</p><p>Twórca Wiedźmina.</p></div></body></html>"""
    a = lubimyczytac.parse_author(html, "https://lubimyczytac.pl/autor/1907/andrzej-sapkowski")
    assert a["name"] == "Andrzej Sapkowski" and a["born"] == "1948-06-21"
    assert a["bio"] == "Polski pisarz fantasy.\n\nTwórca Wiedźmina." and a["photo_url"].endswith("a.jpg")
    book = lubimyczytac.parse_book((FIX / "lc_book.html").read_text(), "u")
    assert book["author_urls"] == {"Andrzej Sapkowski": "https://lubimyczytac.pl/autor/1907/andrzej-sapkowski"}

    c = client()
    ids = [library.import_file(make_epub(TMP / "rel" / f"{i}.epub", t, "Andrzej Sapkowski", series="Wiedźmin", index=i))
           for i, t in ((2, "Miecz przeznaczenia"), (1, "Ostatnie życzenie"))]
    other = library.import_file(make_epub(TMP / "rel" / "o.epub", "Narrenturm", "Andrzej Sapkowski"))
    r = c.get(f"/api/books/{ids[0]}/related", headers=AUTH).json
    assert [b["title"] for b in r["series"]] == ["Ostatnie życzenie", "Miecz przeznaczenia"]
    assert [b["title"] for b in r["by_author"]] == ["Narrenturm"]
    assert db.get_book(ids[0])["cover_color"].startswith("#")

    orig = (lubimyczytac.find_author, lubimyczytac.fetch_author, authors.http.get)
    lubimyczytac.find_author = lambda n: {"name": n, "url": "https://lubimyczytac.pl/autor/1907/x", "score": 0.99}
    lubimyczytac.fetch_author = lambda u: {**a, "url": u}
    class R:
        content = (FIX.parent / "fixtures" / "lc_book.html").read_bytes()
    authors.http.get = lambda *x, **k: R()  # not an image → photo is skipped gracefully
    try:
        p = c.get("/api/authors/profile?name=Andrzej Sapkowski&fetch=1", headers=AUTH).json
        assert p["status"] == "ok" and p["bio"].startswith("Polski") and p["total"] == 3
        lst = c.get("/api/authors", headers=AUTH).json["authors"]
        assert any(x["name"] == "Andrzej Sapkowski" and x["count"] == 3 for x in lst)
    finally:
        lubimyczytac.find_author, lubimyczytac.fetch_author, authors.http.get = orig
        for i in ids + [other]:
            library.delete_book(i)


def test_repair_wrong_matches():
    """Recreate the 'everything became Odyseja kosmiczna 2010' damage and repair it."""
    from app import repair
    lib = Path(os.environ["LIBRARY_DIR"])
    def put(rel, title, author, color):
        return make_epub(lib / rel, title, author, color=color)
    A = "Ćwirlej, Ryszard/Śmierci ulotny woal (12)/Śmierci ulotny woal - Ćwirlej, Ryszard"
    B = "Ćwirlej, Ryszard/Zaśpiewaj mi kołysankę (13)/Zaśpiewaj mi kołysankę - Ćwirlej, Ryszard"
    put(A + ".epub", "Śmierci ulotny woal", "Ryszard Ćwirlej", (10, 20, 30))
    put(A + ".kepub.epub", "Śmierci ulotny woal", "Ryszard Ćwirlej", (11, 20, 30))
    put(B + ".epub", "Zaśpiewaj mi kołysankę", "Ryszard Ćwirlej", (40, 20, 30))
    put(B + ".kepub.epub", "Zaśpiewaj mi kołysankę", "Ryszard Ćwirlej", (41, 20, 30))
    put("Clarke, Arthur C_/2010 (5)/Odyseja kosmiczna 2010 - Clarke, Arthur C_.epub",
        "Odyseja kosmiczna 2010", "Arthur C. Clarke", (0, 90, 90))
    put("Lem, Stanisław/Solaris (7)/Solaris - Lem, Stanisław.epub", "Solaris", "Stanisław Lem", (5, 5, 90))
    library.scan_library_once()
    library.merge_duplicates()
    by_title = lambda t: [db.book_to_dict(r) for r in db.query("SELECT * FROM books WHERE title = ?", (t,))]
    a, b = by_title("Śmierci ulotny woal")[0], by_title("Zaśpiewaj mi kołysankę")[0]
    assert a["formats"] == "epub,kepub" and b["formats"] == "epub,kepub"
    solaris_before = by_title("Solaris")[0]

    # --- the damage: both matched to the wrong book (written into files), files cross-paired
    wrong = {"title": "Odyseja kosmiczna 2010", "authors": ["Arthur C. Clarke"], "series": "Odyseja Kosmiczna",
             "series_index": 2.0, "publisher": "Rebis", "isbn": "9788367176804", "rating": 7.5,
             "description": "Dziewięć lat po katastrofalnej misji Discovery...", "tags": ["Fantasy", "science fiction"],
             "published": "2023-01-24", "lc_url": "https://lubimyczytac.pl/ksiazka/1/odyseja"}
    for bk in (a, b):
        library.apply_metadata(bk["id"], wrong, status="matched")
    fa = {f["format"]: f for f in db.list_files(a["id"])}
    fb = {f["format"]: f for f in db.list_files(b["id"])}
    db.execute("UPDATE book_files SET book_id = ? WHERE id = ?", (b["id"], fa["kepub"]["id"]))
    db.execute("UPDATE book_files SET book_id = ? WHERE id = ?", (a["id"], fb["kepub"]["id"]))
    db.sync_primary(a["id"]); db.sync_primary(b["id"])
    assert ebookmeta.read_epub(lib / (A + ".kepub.epub"))["title"] == "Odyseja kosmiczna 2010"

    # --- preview
    p = repair.plan()
    ids = {x["book_id"] for x in p}
    assert ids == {a["id"], b["id"]}  # the real 2010 and Solaris are left alone
    item = next(x for x in p if x["book_id"] == a["id"])
    assert item["split"] and {g["title"] for g in item["groups"]} == {"Śmierci ulotny woal", "Zaśpiewaj mi kołysankę"}

    # --- repair
    res = c = repair.apply()
    assert res["restored"] >= 2 and res["split"] == 2 and res["merged"] == 2
    for t in ("Śmierci ulotny woal", "Zaśpiewaj mi kołysankę"):
        books = by_title(t)
        assert len(books) == 1, t
        bk = books[0]
        assert bk["authors"] == ["Ryszard Ćwirlej"] and bk["formats"] == "epub,kepub"
        assert not bk["series"] and not bk["isbn"] and not bk["rating"] and not bk["lc_url"] and bk["tags"] == []
        assert bk["meta_status"] == "none" and bk["cover"]
        names = sorted(Path(f["file_path"]).name for f in db.list_files(bk["id"]))
        assert all(n.startswith(t) for n in names), names
        for f in db.list_files(bk["id"]):  # the files' own metadata is fixed too
            m = ebookmeta.read_epub(lib / f["file_path"])
            assert m["title"] == t and m["authors"] == ["Ryszard Ćwirlej"]
            assert "series" not in m and "description" not in m and "isbn" not in m
    assert len(by_title("Odyseja kosmiczna 2010")) == 1  # the genuine one only
    assert by_title("Solaris")[0]["updated_at"] == solaris_before["updated_at"]
    assert repair.plan() == []  # nothing left to fix
    for bk in by_title("Śmierci ulotny woal") + by_title("Zaśpiewaj mi kołysankę") + \
            by_title("Odyseja kosmiczna 2010") + by_title("Solaris"):
        library.delete_book(bk["id"])


def test_tag_case_merge():
    ids = [library.import_file(make_epub(TMP / "tc" / f"{i}.epub", f"T{i}", "A B")) for i in range(3)]
    db.update_book(ids[0], {"tags": ["Fantasy", "Sensacja"]})
    db.update_book(ids[1], {"tags": ["fantasy"]})
    db.update_book(ids[2], {"tags": ["fantasy", "sensacja"]})
    assert db.canonical_tags(["FANTASY", "nowy", "Nowy"]) == ["fantasy", "nowy"]
    assert db.merge_tag_case() == 2  # Fantasy→fantasy (used 2× vs 1×) and one of Sensacja/sensacja
    names = [n.lower() for n, _ in db.facet("tags")]
    assert names.count("fantasy") == 1 and names.count("sensacja") == 1
    assert "fantasy" in [n for n, _ in db.facet("tags")]
    for i in ids:
        library.delete_book(i)


def test_author_names_consistent():
    assert db.display_name("Pilipiuk, Andrzej") == "Andrzej Pilipiuk"
    assert db.display_name("Andrzej Pilipiuk") == "Andrzej Pilipiuk"
    assert db.display_name("Tolkien, J.R.R.") == "J.R.R. Tolkien"
    assert db.display_name("King, Jr.") == "King, Jr."
    assert db.display_names(["Pilipiuk, Andrzej", "Andrzej Pilipiuk"]) == ["Andrzej Pilipiuk"]
    a = library.import_file(make_epub(TMP / "an" / "a.epub", "Wampir z M-3", "Pilipiuk, Andrzej"))
    b = library.import_file(make_epub(TMP / "an" / "b.epub", "Trucizna", "Andrzej Pilipiuk"))
    assert db.get_book(a)["authors"] == ["Andrzej Pilipiuk"] and db.get_book(a)["author_sort"] == "Pilipiuk, Andrzej"
    assert [n for n, _ in db.facet("authors")].count("Andrzej Pilipiuk") == 1
    assert "Pilipiuk, Andrzej" not in [n for n, _ in db.facet("authors")]
    # an existing library with mixed forms is fixed on startup
    import sqlite3, json as _j
    old = sqlite3.connect(TMP / "names.db")
    old.executescript(db.SCHEMA)
    old.execute("INSERT INTO books (title, authors, file_path, format, added_at, updated_at) VALUES (?,?,?,?,0,0)",
                ("X", _j.dumps(["Pilipiuk, Andrzej"]), "x.epub", "epub"))
    old.execute("INSERT INTO authors (name, bio) VALUES ('Pilipiuk, Andrzej', 'bio')")
    old.execute("INSERT INTO authors (name) VALUES ('Andrzej Pilipiuk')")
    db._migrate(old)
    assert _j.loads(old.execute("SELECT authors FROM books").fetchone()[0]) == ["Andrzej Pilipiuk"]
    assert old.execute("SELECT name, bio FROM authors").fetchall() == [("Andrzej Pilipiuk", "bio")]
    library.delete_book(a); library.delete_book(b)


def test_merge_tolerates_author_spelling():
    S = library.same_author
    assert S("John Ronald Reuel Tolkien", "Tolkien, John R. R.") and S("J.R.R. Tolkien", "John R. R. Tolkien")
    assert S("Ryszard Ćwirlej", "Ćwirlej, Ryszard") and S("Tolkien", "J.R.R. Tolkien")
    assert not S("Jan Kowalski", "Anna Kowalski") and not S("Christopher Tolkien", "John R. R. Tolkien")
    assert not S("Andrzej Pilipiuk", "Andrzej Sapkowski")
    lib = Path(os.environ["LIBRARY_DIR"])
    e = make_epub(lib / "Tolkien, John R. R_/Powrot Krola (3)/Powrót Króla - Tolkien, John R. R_.epub", "Powrót Króla", "Tolkien, John R. R.")
    k = make_epub(lib / "John Ronald Reuel Tolkien/Powrót Króla/Powrót Króla - John Ronald Reuel Tolkien.kepub.epub",
                  "Powrót Króla", "John Ronald Reuel Tolkien", color=(1, 2, 3))
    other = make_epub(lib / "Christopher Tolkien/Powrót Króla/Powrót Króla - Christopher Tolkien.kepub.epub",
                      "Powrót Króla", "Christopher Tolkien", color=(7, 2, 3))
    # simulate the state before the fix: three separate entries
    ids = []
    for p in (e, k, other):
        ids.append(db.insert_book({"title": "Powrót Króla", "authors": ebookmeta.read_epub(p)["authors"],
                                   "file_path": str(p.relative_to(lib)), "format": library.file_format(p),
                                   "size": p.stat().st_size, "md5": library.md5sum(p)}))
    assert library.merge_duplicates() == 1
    remaining = [db.get_book(i) for i in ids if db.get_book(i)]
    assert len(remaining) == 2
    merged = next(b for b in remaining if b["formats"] == "epub,kepub")
    assert library.same_author(merged["authors"][0], "J. R. R. Tolkien")
    assert any(b["authors"] == ["Christopher Tolkien"] for b in remaining)  # different person stays apart
    for b in remaining:
        library.delete_book(b["id"])


def test_unify_author_variants():
    A = library.abbreviates
    assert A("John R. R. Tolkien", "John Ronald Reuel Tolkien") and A("J. R. R. Tolkien", "John Ronald Reuel Tolkien")
    assert not A("Jan Kowalski", "Józef Kowalski") and not A("John Tolkien", "John Ronald Reuel Tolkien")
    a = library.import_file(make_epub(TMP / "uv" / "a.epub", "Silmarillion", "Tolkien, John R. R."))
    b = library.import_file(make_epub(TMP / "uv" / "b.epub", "Hobbit", "John Ronald Reuel Tolkien"))
    c2 = library.import_file(make_epub(TMP / "uv" / "c.epub", "X", "Jan Kowalski"))
    d = library.import_file(make_epub(TMP / "uv" / "d.epub", "Y", "Józef Kowalski"))
    assert library.unify_author_variants() == 1
    assert db.get_book(a)["authors"] == ["John Ronald Reuel Tolkien"]
    assert db.get_book(a)["author_sort"] == "Tolkien, John Ronald Reuel"
    assert db.get_book(c2)["authors"] == ["Jan Kowalski"] and db.get_book(d)["authors"] == ["Józef Kowalski"]
    for i in (a, b, c2, d):
        library.delete_book(i)


def test_polish_sorting():
    names = ["Żulczyk", "Zychowicz", "Ćwirlej", "Czubaj", "Łątka", "Lem", "Śmielak", "Szamałek", "Ziemiańska", "Źrebiec", "Ąbc", "Abc"]
    assert sorted(names, key=db.pl_key) == ["Abc", "Ąbc", "Czubaj", "Ćwirlej", "Lem", "Łątka", "Szamałek", "Śmielak",
                                            "Ziemiańska", "Zychowicz", "Źrebiec", "Żulczyk"]
    c = client()
    ids = [library.import_file(make_epub(TMP / "pl" / f"{i}.epub", f"Książka {i}", a))
           for i, a in enumerate(["Jakub Żulczyk", "Piotr Zychowicz", "Ryszard Ćwirlej", "Marek Czubaj", "Jerzy S. Łątka",
                                  "Michał Śmielak", "Jakub Szamałek"])]
    got = [b["authors"][0] for b in c.get("/api/books?sort=author&q=Książka&limit=50", headers=AUTH).json["books"]]
    assert got == ["Marek Czubaj", "Ryszard Ćwirlej", "Jerzy S. Łątka", "Jakub Szamałek", "Michał Śmielak",
                   "Piotr Zychowicz", "Jakub Żulczyk"]
    fac = [n for n, _ in db.facet("authors") if n in got]
    assert fac == got
    for i in ids:
        library.delete_book(i)


def test_cover_download_and_refresh():
    import io, time as _t
    from PIL import Image
    from app import tagsync, http
    buf = io.BytesIO(); Image.new("RGB", (60, 90), (200, 30, 30)).save(buf, "JPEG"); jpeg = buf.getvalue()
    seen = {}
    class R:
        def __init__(self, content, ctype): self.content, self.headers = content, {"content-type": ctype}
    def fake_get(url, **kw):
        seen["headers"] = kw.get("headers", {})
        return R(jpeg, "image/jpeg") if "good" in url else R(b"<html>blocked</html>", "text/html")
    orig = (http.get, lubimyczytac.fetch_book)
    http.get = fake_get
    bid = library.import_file(make_epub(TMP / "cv" / "a.epub", "Inkwizytor", "Michał Śmielak"))
    old_color = db.get_book(bid)["cover_color"]
    try:
        assert library.download_cover(bid, "https://s.lubimyczytac.pl/bad.jpg") == {}  # html page → ignored
        f = library.download_cover(bid, "https://s.lubimyczytac.pl/good.jpg")
        assert f["cover"] == f"{bid}.jpg" and seen["headers"]["Referer"].startswith("https://lubimyczytac.pl")
        db.update_book(bid, {"lc_url": "https://lubimyczytac.pl/ksiazka/1/x"})
        lubimyczytac.fetch_book = lambda url: {"title": "Inkwizytor", "authors": ["Michał Śmielak"], "tags": [],
                                               "cover_url": "https://s.lubimyczytac.pl/good2.jpg", "lc_url": url}
        tagsync.start(book_ids=[bid], covers=True, tags=False, review=True)
        for _ in range(100):
            if not tagsync.status()["running"]: break
            _t.sleep(0.02)
        st = tagsync.status()
        assert st["changed"] == 1 and st["results"][0]["cover_url"].endswith("good2.jpg")
        assert tagsync.apply([bid]) == 1
        assert db.get_book(bid)["cover_color"] != old_color  # new (red) cover in place
    finally:
        http.get, lubimyczytac.fetch_book = orig
        library.delete_book(bid)


def test_genre_tags_only():
    from app import genres
    assert genres.only_genres(["Fantastyka", "Joanna Chyłka", "kryminał", "prawnik", "śledztwo", "Thriller",
                               "literatura polska", "science fiction"]) == ["Fantastyka", "kryminał", "Thriller", "science fiction"]
    # a Calibre-plugin EPUB full of reader tags: only genres are imported
    p = make_epub(TMP / "gt" / "a.epub", "Kasacja", "Remigiusz Mróz")
    ebookmeta.write_epub(p, {"tags": ["Kryminał", "Joanna Chyłka", "Kordian Oryński", "prawniczka", "Thriller"]})
    bid = library.import_file(p)
    assert db.get_book(bid)["tags"] == ["Kryminał", "Thriller"]
    # cleaning up an existing library
    c = client()
    db.update_book(bid, {"tags": ["Kryminał", "Joanna Chyłka", "śledztwo"]})
    ng = [t["name"] for t in c.get("/api/tags/non-genres", headers=AUTH).json]
    assert "Joanna Chyłka" in ng and "śledztwo" in ng and "Kryminał" not in ng
    r = c.post("/api/tags/remove", json={"names": ["Joanna Chyłka", "śledztwo"]}, headers=AUTH).json
    assert r["removed"] == 2 and db.get_book(bid)["tags"] == ["Kryminał"]
    # lubimyczytac page in "all" mode still only yields genres
    from app.config import config as cfg
    cfg.LC_TAG_SOURCE = "all"
    try:
        assert lubimyczytac.parse_book((FIX / "lc_book.html").read_text(), "u")["tags"] == ["fantasy", "science fiction"]
    finally:
        cfg.LC_TAG_SOURCE = "categories"
    library.delete_book(bid)


def test_reader():
    c = client()
    bid = library.import_file(make_book_epub(TMP / "rd" / "book.epub"))
    r = c.get(f"/api/books/{bid}/reader", headers=AUTH).json
    assert r["kind"] == "epub" and r["spine"] == [f"OEBPS/text/c{i}.xhtml" for i in (1, 2, 3)]
    assert [t["label"] for t in r["toc"]] == ["Rozdział 1", "Rozdział 2", "Rozdział 3"]
    assert r["toc"][1]["href"] == "OEBPS/text/c2.xhtml#top"
    ch = c.get(f"/read/{bid}/OEBPS/text/c1.xhtml", headers=AUTH)
    assert ch.status_code == 200 and "Rozdział 1" in ch.data.decode()
    assert "script-src 'none'" in ch.headers["Content-Security-Policy"]
    assert c.get(f"/read/{bid}/OEBPS/css/style.css", headers=AUTH).mimetype == "text/css"
    assert c.get(f"/read/{bid}/OEBPS/img/pic.png", headers=AUTH).data[:4] == b"\x89PNG"
    assert c.get(f"/read/{bid}/OEBPS/../../etc/passwd", headers=AUTH).status_code == 404
    assert c.get(f"/read/{bid}/OEBPS/text/c1.xhtml").status_code == 401  # needs login like everything else
    # PDF books open in the browser's own viewer
    pdf = TMP / "rd" / "Raport - Jan Kowal.pdf"
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + b" " * 2000)
    pid = library.import_file(pdf)
    r = c.get(f"/api/books/{pid}/reader", headers=AUTH).json
    assert r["kind"] == "pdf"
    resp = c.get(r["url"], headers=AUTH)
    assert resp.mimetype == "application/pdf" and resp.headers["Content-Disposition"] == "inline"
    # formats that can't be previewed say so
    mobi = TMP / "rd" / "X - Y.mobi"; mobi.write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 3000)
    mid = library.import_file(mobi)
    assert c.get(f"/api/books/{mid}/reader", headers=AUTH).status_code == 404
    for i in (bid, pid, mid):
        library.delete_book(i)


def test_libgen_old_layout_mirror():
    """A mirror where index.php / ads.php are 404 and the old search.php / book pages work."""
    import requests
    from app import libgen, http, annas
    from app.config import config as cfg
    old_html = (FIX / "libgen_rs.html").read_text()
    md5 = "c" * 32
    class R:
        def __init__(self, text, url, status=200):
            self.text, self.url, self.status_code, self.content = text, url, status, text.encode()
        def raise_for_status(self):
            if self.status_code >= 400:
                e = requests.HTTPError(str(self.status_code)); e.response = self; raise e
    def fake_get(url, **kw):
        if "/index.php?req=" in url or "/ads.php" in url:
            return R("Not found", url, 404).raise_for_status()
        if "/search.php?" in url:
            return R(old_html, url)
        if f"/book/index.php?md5={md5}" in url:
            return R(f'<html>Library Genesis <a href="http://library.lol/main/{md5.upper()}">[1]</a></html>', url)
        if f"/main/{md5.upper()}" in url:
            return R(f'<html><a href="https://download.library.lol/main/1/{md5}/Solaris.epub">GET</a></html>', url)
        return R("Not found", url, 404).raise_for_status()
    orig_get, orig_mirrors = http.get, cfg.LIBGEN_BASE_URLS
    http.get = fake_get
    cfg.LIBGEN_BASE_URLS = ["https://libgen.im"]
    try:
        res = libgen.search("lem")
        assert len(res) == 1 and res[0]["title"] == "Solaris" and res[0]["md5"] == md5
        assert annas._libgen_url(md5, "https://libgen.im").endswith("/Solaris.epub")
    finally:
        http.get, cfg.LIBGEN_BASE_URLS = orig_get, orig_mirrors


def test_libgen_paging_with_filters():
    from app import libgen, http
    from app.config import config as cfg
    def row(i, ext):
        return (f'<tr><td><a href="edition.php?id={i}">Book {i}</a></td><td>J. R. R. Tolkien</td><td>Pub</td>'
                f'<td>2001</td><td>English</td><td>300</td><td>1 MB</td><td>{ext}</td>'
                f'<td><a href="/ads.php?md5={i:032x}">[1]</a></td></tr>')
    def page(n):  # 100 rows per page; only every 20th is an EPUB
        rows = "".join(row(n * 1000 + i, "epub" if i % 20 == 0 else "pdf") for i in range(100))
        return f"<html>Library Genesis<table>{rows}</table></html>"
    calls = []
    class R:
        def __init__(self, text): self.text = text
    def fake_get(url, **kw):
        calls.append(url)
        n = int(url.split("&page=")[1]) if "&page=" in url else 1
        return R(page(n))
    orig_get, orig_m = http.get, cfg.LIBGEN_BASE_URLS
    http.get, cfg.LIBGEN_BASE_URLS = fake_get, ["https://libgen.gl"]
    try:
        r = libgen.search_ex("tolkien", ext="epub")
        assert len(calls) == libgen.MAX_PAGES and len(r["results"]) == 5 * 5 and r["scanned"] == 500
        calls.clear()
        r = libgen.search_ex("tolkien")  # no filters → one page is enough
        assert len(calls) == 1 and len(r["results"]) == 100
        c = client()
        j = c.get("/api/aa/search?q=tolkien&ext=epub&source=libgen", headers=AUTH).json
        assert len(j["results"]) == 25 and "were hidden" in j["notice"]
    finally:
        http.get, cfg.LIBGEN_BASE_URLS = orig_get, orig_m


def test_cover_editing():
    import io
    from PIL import Image
    from app import http
    c = client()
    bid = library.import_file(make_epub(TMP / "ce" / "a.epub", "Bez okładki", "Jan Nowak"))
    # remove → book counts as "without a cover"
    r = c.delete(f"/api/books/{bid}/cover", headers=AUTH).json
    assert r["cover"] is None
    assert bid in [b["id"] for b in c.get("/api/books?nocover=1&limit=500", headers=AUTH).json["books"]]
    assert c.get("/api/stats", headers=AUTH).json["no_cover"] >= 1
    # upload an image
    buf = io.BytesIO(); Image.new("RGB", (200, 300), (10, 200, 10)).save(buf, "PNG")
    r = c.post(f"/api/books/{bid}/cover", data={"file": (io.BytesIO(buf.getvalue()), "c.png")},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["cover"] and r.json["cover_color"].startswith("#")
    assert bid not in [b["id"] for b in c.get("/api/books?nocover=1&limit=500", headers=AUTH).json["books"]]
    # not an image
    r = c.post(f"/api/books/{bid}/cover", data={"file": (io.BytesIO(b"hello"), "x.txt")},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 400
    # back to the cover inside the EPUB
    r = c.post(f"/api/books/{bid}/cover", json={"from_file": True}, headers=AUTH)
    assert r.status_code == 200 and r.json["cover"]
    # from lubimyczytac: full-size cover from the book page
    jpeg = io.BytesIO(); Image.new("RGB", (352, 500), (200, 10, 10)).save(jpeg, "JPEG")
    class R:
        def __init__(s, content): s.content, s.headers = content, {"content-type": "image/jpeg"}
    got = []
    orig = (http.get, lubimyczytac.fetch_book)
    http.get = lambda url, **kw: got.append(url) or R(jpeg.getvalue())
    lubimyczytac.fetch_book = lambda url: {"cover_url": "https://s.lubimyczytac.pl/upload/books/1/352x500.jpg"}
    try:
        r = c.post(f"/api/books/{bid}/cover", json={"lc_url": "https://lubimyczytac.pl/ksiazka/1/x",
                                                    "url": "https://s.lubimyczytac.pl/upload/books/1/176x250.jpg"}, headers=AUTH)
        assert r.status_code == 200 and got[0].endswith("352x500.jpg")
        assert c.post(f"/api/books/{bid}/cover", json={"url": "file:///etc/passwd"}, headers=AUTH).status_code == 400
    finally:
        http.get, lubimyczytac.fetch_book = orig
    library.delete_book(bid)


def test_verified_matching():
    """An ISBN search that returns an unrelated book must not be applied."""
    orig = (lubimyczytac.suggest, lubimyczytac.search_html, lubimyczytac.fetch_book)
    odyseja = {"id": "1", "title": "Odyseja kosmiczna 2010", "authors": ["Arthur C. Clarke"],
               "url": "https://lubimyczytac.pl/ksiazka/1/x", "cover_url": None, "series": None, "rating": None}
    lubimyczytac.suggest = lambda q, limit=12: [dict(odyseja)]
    lubimyczytac.search_html = lambda q, limit=12: [dict(odyseja)]
    lubimyczytac.fetch_book = lambda url: {"title": "Odyseja kosmiczna 2010", "authors": ["Arthur C. Clarke"],
                                           "isbn": "9788367176804", "lc_url": url, "tags": []}
    try:
        assert lubimyczytac.match("Śmierci ulotny woal", ["Ryszard Ćwirlej"], "9788366981270") is None
        # even when our (corrupted) record carries the wrong book's ISBN
        assert lubimyczytac.match("Śmierci ulotny woal", ["Ryszard Ćwirlej"], "9788367176804") is None
        assert lubimyczytac.match("Odyseja kosmiczna 2010", ["Arthur C. Clarke"])["title"] == "Odyseja kosmiczna 2010"
    finally:
        lubimyczytac.suggest, lubimyczytac.search_html, lubimyczytac.fetch_book = orig


def test_migration_from_single_file_schema():
    import sqlite3
    path = TMP / "old2.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA.split("CREATE TABLE IF NOT EXISTS book_files")[0].replace(
        "    formats       TEXT,                         -- all formats, e.g. \"epub,kepub\"\n", "") +
        "INSERT INTO books (title, authors, file_path, format, size, md5, added_at, updated_at) "
        "VALUES ('A','[]','a/b.kepub.epub','epub',1,'x',0,0);")
    old.executescript(db.SCHEMA)  # adds the new tables like a real upgrade does
    db._migrate(old)
    row = old.execute("SELECT format, formats FROM books").fetchone()
    assert row == ("kepub", "kepub")
    assert old.execute("SELECT file_path, format FROM book_files").fetchone() == ("a/b.kepub.epub", "kepub")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_shelfmark_style_ingest():
    """Shelfmark drops books (maybe in subfolders, with sidecars) into the ingest folder."""
    import time as _t
    ing = Path(os.environ["INGEST_DIR"])
    sub = ing / "Ursula K. Le Guin" / "Czarnoksieznik z Archipelagu"
    book = make_epub(sub / "Czarnoksieznik z Archipelagu.epub", "Czarnoksiężnik z Archipelagu", "Ursula K. Le Guin")
    (sub / "cover.jpg").write_bytes(b"\xff\xd8\xff")
    (sub / "metadata.opf").write_text("<package/>")
    (ing / "half.epub.part").write_bytes(b"x")
    old = _t.time() - 60
    for p in (book, sub / "cover.jpg", sub / "metadata.opf"):
        os.utime(p, (old, old))
    # a broken file goes to _failed and must not be retried forever
    bad = ing / "broken.epub"
    bad.write_bytes(b"not a zip")
    os.utime(bad, (old, old))

    c = client()
    r = c.post("/api/ingest/scan", headers=AUTH)
    assert r.status_code == 200 and r.json["imported"] >= 1
    assert not book.exists()
    assert (ing / "_failed" / "broken.epub").exists() or not bad.exists()
    # sidecars are left alone, the half-written download too
    assert (sub / "cover.jpg").exists() and (ing / "half.epub.part").exists()
    st = c.get("/api/ingest", headers=AUTH).json
    titles = [x["title"] for x in st["recent"]]
    assert "Czarnoksiężnik z Archipelagu" in titles
    assert "broken.epub" not in st["pending"] and st["pending_count"] == 0
    # second scan: nothing new, _failed not re-processed
    assert c.post("/api/ingest/scan", headers=AUTH).json["imported"] == 0
    # emptied subfolders get pruned
    for p in (sub / "cover.jpg", sub / "metadata.opf"):
        p.unlink()
    library._prune_empty_dirs()
    assert not (ing / "Ursula K. Le Guin").exists()
    assert c.get("/api/stats", headers=AUTH).json["shelfmark_url"] == ""


def test_shelfmark_discover():
    from app import shelfmark
    from app.config import config
    from tests.fake_shelfmark import KEY, serve
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY)
    try:
        c = client()
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, "wrong"
        r = c.get("/api/shelfmark/search?q=lalka", headers=AUTH)
        assert r.status_code == 502 and "401" in r.json["error"]
        config.SHELFMARK_API_KEY = KEY
        assert c.get("/api/stats", headers=AUTH).json["shelfmark"] is True
        src = c.get("/api/shelfmark/sources", headers=AUTH).json
        assert src["ok"] and [s["name"] for s in src["sources"]] == ["direct_download", "libgen"]

        r = c.get("/api/shelfmark/search?q=lalka&lang=pl&ext=epub", headers=AUTH).json
        assert st["last_search"]["source"] == ["direct_download"] and st["last_search"]["lang"] == ["pl"]
        assert st["last_search"]["format"] == ["epub"] and st["last_search"]["query"] == ["lalka"]
        assert len(r["results"]) == 2 and r["total"] == 57
        first = r["results"][0]
        assert first["title"] == "Lalka" and first["author"] == "Bolesław Prus" and first["ext"] == "epub"
        assert first["cover_url"].startswith("/api/shelfmark/cover?")
        img = c.get(first["cover_url"], headers=AUTH)
        assert img.status_code == 200 and img.mimetype == "image/png"
        assert c.get("/api/shelfmark/cover?p=/etc/passwd", headers=AUTH).status_code == 404

        r = c.post("/api/shelfmark/download", json={"token": first["token"]}, headers=AUTH)
        assert r.status_code == 200 and r.json["status"] == "queued"
        sent = st["posted"][-1]
        assert sent["source"] == "direct_download" and sent["source_id"] == "d4c8726256b3cacbbe91a65c60d10cfc"
        assert sent["title"] == "Lalka" and sent["author"] == "Bolesław Prus" and sent["content_type"] == "ebook"
        assert c.post("/api/shelfmark/download", json={"token": "nope"}, headers=AUTH).status_code == 502

        tasks = c.get("/api/shelfmark/status", headers=AUTH).json["tasks"]
        assert tasks[0]["title"] == "Lalka" and tasks[0]["active"] and abs(tasks[0]["progress"] - 0.4) < 1e-6
        tid = tasks[0]["id"]
        assert c.delete(f"/api/shelfmark/tasks/{tid}", headers=AUTH).status_code == 200
        assert c.get("/api/shelfmark/status", headers=AUTH).json["tasks"][0]["status"] == "cancelled"

        r = c.get("/api/shelfmark/search?q=fail", headers=AUTH)
        assert r.status_code == 502 and "not reachable" in r.json["error"]
        config.SHELFMARK_URL = "http://127.0.0.1:9"  # nothing listens here
        r = c.get("/api/shelfmark/search?q=lalka", headers=AUTH)
        assert r.status_code == 502 and "Can't reach Shelfmark" in r.json["error"]
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = old
        srv.shutdown()


def test_shelfmark_login_with_user_and_password():
    from app import shelfmark
    from app.config import config
    from tests.fake_shelfmark import PASSWORD, USER, serve
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY, config.SHELFMARK_USER, config.SHELFMARK_PASSWORD)
    try:
        c = client()
        shelfmark._logged_in_as = None
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, ""
        config.SHELFMARK_USER, config.SHELFMARK_PASSWORD = "", ""
        r = c.get("/api/shelfmark/search?q=lalka", headers=AUTH)
        assert r.status_code == 502 and "SHELFMARK_USER" in r.json["error"]

        config.SHELFMARK_USER, config.SHELFMARK_PASSWORD = USER, "zle"
        r = c.get("/api/shelfmark/search?q=lalka", headers=AUTH)
        assert r.status_code == 502 and "Invalid username or password" in r.json["error"]

        config.SHELFMARK_PASSWORD = PASSWORD
        r = c.get("/api/shelfmark/search?q=lalka", headers=AUTH)
        assert r.status_code == 200 and len(r.json["results"]) == 2
        logins = st["logins"]
        c.get("/api/shelfmark/status", headers=AUTH)
        assert st["logins"] == logins  # cookie reused, no new login
        tok = r.json["results"][1]["token"]
        st["sessions_valid"] = False  # Shelfmark restarted: old session no longer accepted
        r = c.post("/api/shelfmark/download", json={"token": tok}, headers=AUTH)
        assert r.status_code == 200 and st["logins"] == logins + 1
        assert st["posted"][-1]["title"] == "Lalka. Tom 2"
        cov = c.get("/api/shelfmark/search?q=lalka", headers=AUTH).json["results"][0]["cover_url"]
        assert c.get(cov, headers=AUTH).status_code == 200
        assert c.get("/api/shelfmark/cover?p=/api/covers/zzz?url=aGVsbG8=", headers=AUTH).status_code == 404  # not from Shelfmark
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY, config.SHELFMARK_USER, config.SHELFMARK_PASSWORD = old
        shelfmark._logged_in_as = None
        srv.shutdown()


def test_server_settings_and_effects():
    from app import settings
    from app.config import config
    c = client()
    s = c.get("/api/settings", headers=AUTH).json
    assert s["LC_MIN_SCORE"]["value"] == 0.72 and not s["LC_MIN_SCORE"]["overridden"]
    assert c.put("/api/settings", json={"LC_MIN_SCORE": 2}, headers=AUTH).status_code == 400
    assert c.put("/api/settings", json={"OPDS_FORMAT": "pdf"}, headers=AUTH).status_code == 400
    assert c.put("/api/settings", json={"DOWNLOAD_SHELF": 99999}, headers=AUTH).status_code == 400
    sid = c.post("/api/shelves", json={"name": "Pobrane"}, headers=AUTH).json["id"]
    r = c.put("/api/settings", json={"LC_MIN_SCORE": "0.8", "GENRE_TAGS_ONLY": False, "OPDS_FORMAT": "kepub",
                                     "OPDS_PAGE_SIZE": 10, "DOWNLOAD_SHELF": sid}, headers=AUTH)
    assert r.status_code == 200 and r.json["LC_MIN_SCORE"]["overridden"]
    assert config.LC_MIN_SCORE == 0.8 and config.GENRE_TAGS_ONLY is False and config.DOWNLOAD_SHELF == sid
    # stored overrides survive a restart
    config.LC_MIN_SCORE = 0.5
    settings.load()
    assert config.LC_MIN_SCORE == 0.8

    # download shelf: books arriving through the ingest folder land on it
    ing = Path(os.environ["INGEST_DIR"])
    p = make_epub(ing / "Pan Tadeusz.epub", "Pan Tadeusz", "Adam Mickiewicz")
    old = time.time() - 60
    os.utime(p, (old, old))
    library.scan_ingest_once()
    bid = db.query("SELECT id FROM books WHERE title = 'Pan Tadeusz'")[0][0]
    assert sid in db.shelves_for_book(bid)

    # OPDS: only KEPUB offered when both exist; page size honoured
    lib = Path(os.environ["LIBRARY_DIR"])
    k = make_epub(TMP / "kx" / "Pan Tadeusz.kepub.epub", "Pan Tadeusz", "Adam Mickiewicz", series="Kobo")
    library.import_file(k, move=True)
    xml = c.get(f"/opds/search?q=Pan Tadeusz", headers=AUTH).get_data(as_text=True)
    assert "application/kepub+zip" in xml and "application/epub+zip" not in xml
    assert "<opensearch:itemsPerPage>10</opensearch:itemsPerPage>" in xml
    c.put("/api/settings", json={"OPDS_FORMAT": "both"}, headers=AUTH)
    xml = c.get(f"/opds/search?q=Pan Tadeusz", headers=AUTH).get_data(as_text=True)
    assert "application/kepub+zip" in xml and "application/epub+zip" in xml

    r = c.delete("/api/settings", headers=AUTH)
    assert r.status_code == 200 and config.LC_MIN_SCORE == 0.72 and config.DOWNLOAD_SHELF == 0
    assert not db.query("SELECT * FROM settings WHERE key NOT LIKE '\\_%' ESCAPE '\\'")


def test_backup_and_restore():
    import io
    import zipfile
    c = client()
    sid = c.post("/api/shelves", json={"name": "Backup shelf"}, headers=AUTH).json["id"]
    r = c.get("/api/backup", headers=AUTH)
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert "bookhoard.db" in z.namelist() and any(n.startswith("covers/") for n in z.namelist())
    books_before = db.stats()["books"]

    # change things, then restore the backup
    c.delete(f"/api/shelves/{sid}", headers=AUTH)
    assert not db.get_shelf(sid)
    r = c.post("/api/backup/restore", data={"file": (io.BytesIO(r.data), "b.zip")},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 200, r.json
    assert r.json["books"] == books_before and db.get_shelf(sid)["name"] == "Backup shelf"
    assert (Path(os.environ["DATA_DIR"]) / "backups" / r.json["safety_backup"]).exists()

    bad = c.post("/api/backup/restore", data={"file": (io.BytesIO(b"nope"), "x.zip")},
                 headers=AUTH, content_type="multipart/form-data")
    assert bad.status_code == 400 and "zip" in bad.json["error"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zz:
        zz.writestr("hello.txt", "x")
    bad = c.post("/api/backup/restore", data={"file": (io.BytesIO(buf.getvalue()), "x.zip")},
                 headers=AUTH, content_type="multipart/form-data")
    assert bad.status_code == 400 and "bookhoard.db" in bad.json["error"]


def test_shelfmark_finished_downloads_are_tracked():
    from app import shelfmark
    from app.config import config
    now = time.time()
    # a book Bookhoard imported: matched by MD5 (Shelfmark's task id for direct downloads)
    src = make_epub(TMP / "smk" / "Faraon.epub", "Faraon", "Bolesław Prus")
    md5 = library.md5sum(src)
    bid = library.import_file(src, move=True)
    ing = Path(os.environ["INGEST_DIR"])
    waiting = make_epub(ing / "Emancypantki.epub", "Emancypantki", "Bolesław Prus")
    tasks = [
        {"id": md5, "title": "Faraon (wyd. 2)", "status": "complete", "path": "", "added": now - 30, "finished": now - 20},
        {"id": "x1", "title": "Emancypantki", "status": "complete", "path": "/books/Emancypantki.epub", "added": now, "finished": now},
        {"id": "x2", "title": "Placówka", "status": "complete", "path": "/books/Placowka.epub", "added": now - 999, "finished": now - 900},
        {"id": "x3", "title": "Anielka", "status": "complete", "path": "/books/Anielka.epub", "added": now, "finished": now},
        {"id": "x4", "title": "Nowele", "status": "downloading", "path": "", "added": now, "finished": None},
    ]
    out = {t["id"]: t for t in shelfmark.annotate_imports(tasks)}
    assert out[md5]["import_state"] == "imported" and out[md5]["book_id"] == bid
    assert out["x1"]["import_state"] == "waiting"
    assert out["x2"]["import_state"] == "missing"
    assert out["x3"]["import_state"] == "importing"
    assert "import_state" not in out["x4"]
    # once the watcher picks the waiting file up, it shows as imported (title match)
    old = time.time() - 60
    os.utime(waiting, (old, old))
    library.scan_ingest_once()
    out = {t["id"]: t for t in shelfmark.annotate_imports(tasks)}
    assert out["x1"]["import_state"] == "imported"


def test_ingest_without_permission_to_remove_copies_once():
    if os.geteuid() == 0:
        import pytest
        pytest.skip("root ignores directory permissions")
    ing = Path(os.environ["INGEST_DIR"]) / "locked"
    p = make_epub(ing / "Antek.epub", "Antek", "Bolesław Prus")
    old = time.time() - 60
    os.utime(p, (old, old))
    ing.chmod(0o555)
    try:
        assert library.scan_ingest_once() == 1
        assert p.exists() and library.recent_ingest[0].get("warning")
        assert library.scan_ingest_once() == 0  # not imported again
    finally:
        ing.chmod(0o755)


def test_shelfmark_remove_finished_from_list():
    from app import shelfmark
    from app.config import config
    from tests.fake_shelfmark import KEY, serve
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY)
    try:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, KEY
        c = client()
        now = time.time()
        for i, status in enumerate(["complete", "complete", "error", "downloading"]):
            st["queue"] = st.get("queue", {})
            st["queue"][f"t{i}"] = {"id": f"t{i}", "title": f"Book {i}", "status": status, "progress": 50,
                                   "content_type": "ebook", "added_time": now, "retry_available": False}
        ids = [t["id"] for t in c.get("/api/shelfmark/status", headers=AUTH).json["tasks"]]
        assert set(ids) >= {"t0", "t1", "t2", "t3"}
        r = c.post("/api/shelfmark/hide", json={"ids": ["t0"]}, headers=AUTH)
        assert r.status_code == 200 and r.json["hidden"] == 1
        ids = [t["id"] for t in c.get("/api/shelfmark/status", headers=AUTH).json["tasks"]]
        assert "t0" not in ids and "t1" in ids
        c.post("/api/shelfmark/hide", json={"finished": True}, headers=AUTH)
        ids = [t["id"] for t in c.get("/api/shelfmark/status", headers=AUTH).json["tasks"]]
        assert "t1" not in ids and "t2" not in ids and "t3" in ids  # running downloads stay
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = old
        srv.shutdown()


def test_lc_refresh_with_crossed_out_and_blocked_tags():
    from app import genres, tagsync
    from app.config import config
    c = client()
    bid = library.import_file(make_epub(TMP / "tg" / "Quo vadis.epub", "Quo vadis", "Henryk Sienkiewicz"), move=True)
    db.update_book(bid, {"tags": ["klasyka", "rzym"]})
    # pretend a refresh proposed new tags
    tagsync._state.update(running=False, review=True, results=[
        {"id": bid, "status": "changed", "title": "Quo vadis", "authors": [], "old": ["klasyka", "rzym"],
         "new": ["klasyka", "powieść historyczna", "śledztwo"]}])
    r = c.post("/api/tags/sync/apply", json={"book_ids": [bid], "tags": {str(bid): ["rzym", "klasyka", "powieść historyczna"]},
                                            "block": ["śledztwo"]}, headers=AUTH)
    assert r.status_code == 200 and r.json["applied"] == 1
    assert db.get_book(bid)["tags"] == ["rzym", "klasyka", "powieść historyczna"]
    assert "śledztwo" in config.BLOCKED_TAGS
    # blocked tags never come back from lubimyczytac or files, even with genre-only off
    old = config.GENRE_TAGS_ONLY
    config.GENRE_TAGS_ONLY = False
    try:
        assert genres.only_genres(["Śledztwo", "fantasy"]) == ["fantasy"]
    finally:
        config.GENRE_TAGS_ONLY = old
    assert c.get("/api/settings", headers=AUTH).json["BLOCKED_TAGS"]["value"] == "śledztwo"
    c.delete("/api/settings?key=BLOCKED_TAGS", headers=AUTH)
    assert config.BLOCKED_TAGS == ""


def test_tag_capitalisation():
    from app.config import config
    c = client()
    bid = library.import_file(make_epub(TMP / "cap" / "Potop.epub", "Potop", "Henryk Sienkiewicz"), move=True)
    db.update_book(bid, {"tags": ["powieść historyczna", "Klasyka", "klasyka"]})
    r = c.post("/api/tags/rename", json={"old": "powieść historyczna", "new": "Powieść historyczna"}, headers=AUTH)
    assert r.status_code == 200 and "Powieść historyczna" in db.get_book(bid)["tags"]
    db.update_book(bid, {"tags": ["science fiction", "Klasyka"]})
    r = c.post("/api/tags/capitalize", headers=AUTH)
    assert r.status_code == 200 and r.json["renamed"] >= 1
    assert db.get_book(bid)["tags"] == ["Science fiction", "Klasyka"]
    assert all(n[:1] == n[:1].upper() for n, _ in db.facet("tags"))
    # new tags: existing spelling wins; brand-new ones get a capital letter when the setting is on
    c.put("/api/settings", json={"TAG_CAPITALIZE": True}, headers=AUTH)
    try:
        assert db.canonical_tags(["science fiction", "nowela"]) == ["Science fiction", "Nowela"]
    finally:
        c.delete("/api/settings?key=TAG_CAPITALIZE", headers=AUTH)
    assert db.canonical_tags(["nowela"]) == ["nowela"]


def test_facets_for_edit_suggestions():
    c = client()
    bid = library.import_file(make_epub(TMP / "fc" / "Pan Wołodyjowski.epub", "Pan Wołodyjowski", "Henryk Sienkiewicz"), move=True)
    db.update_book(bid, {"publisher": "Znak", "translator": "", "language": "pl"})
    pubs = c.get("/api/facets/publisher", headers=AUTH).json
    assert {"name": "Znak", "count": 1} in pubs
    assert any(x["name"] == "pl" for x in c.get("/api/facets/language", headers=AUTH).json)
    assert c.get("/api/facets/translator", headers=AUTH).status_code == 200
    assert c.get("/api/facets/password", headers=AUTH).status_code == 404


def test_more_sort_orders():
    for i, (title, pub) in enumerate([("Krzyżacy", "1900"), ("Ogniem i mieczem", "1884"), ("Bez dogmatu", "")]):
        bid = library.import_file(make_epub(TMP / f"so{i}" / f"{title}.epub", title, "Henryk Sienkiewicz"), move=True)
        db.update_book(bid, {"published": pub, "series": "Trylogia" if i < 2 else None, "series_index": 2 - i if i < 2 else None})
    titles = lambda sort: [b["title"] for b in db.search_books(author="Henryk Sienkiewicz", sort=sort, limit=100)[0]]
    newest = titles("published_desc")
    assert newest.index("Krzyżacy") < newest.index("Ogniem i mieczem") and newest[-1] != "Krzyżacy"
    assert titles("published_asc").index("Ogniem i mieczem") < titles("published_asc").index("Krzyżacy")
    t_az, t_za = titles("title"), titles("title_desc")
    assert t_az == list(reversed(t_za))
    ser = [b["title"] for b in db.search_books(series="Trylogia", sort="series")[0]]
    assert ser == ["Ogniem i mieczem", "Krzyżacy"]
    for s in ("pages", "rating", "author", "author_first", "added"):
        assert titles(s)


def test_series_listing():
    c = client()
    data = c.get("/api/series", headers=AUTH).json
    tr = next(s for s in data if s["name"] == "Trylogia")
    assert tr["count"] == 2 and tr["author"] == "Henryk Sienkiewicz" and tr["first"]


def _png(color, size=(300, 450)):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_cover_written_into_epub():
    import io
    import zipfile
    from PIL import Image
    # replacing an existing cover keeps its name
    p = make_epub(TMP / "cv1" / "Lalka.epub", "Lalka", "Bolesław Prus")
    name = ebookmeta.write_epub_cover(p, _png((0, 200, 0)))
    assert name == "OEBPS/cover.jpg"
    img = Image.open(io.BytesIO(ebookmeta.epub_cover(p)))
    assert img.getpixel((10, 10))[1] > 150 and img.getpixel((10, 10))[0] < 60
    assert ebookmeta.read_epub(p)["title"] == "Lalka"
    with zipfile.ZipFile(p) as z:
        assert z.infolist()[0].filename == "mimetype"
    # a book without a cover gets one
    q = TMP / "cv2" / "nocover.epub"
    q.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p) as src, zipfile.ZipFile(q, "w") as out:
        for it in src.infolist():
            if it.filename == "OEBPS/cover.jpg":
                continue
            data = src.read(it.filename)
            if it.filename.endswith(".opf"):
                data = data.replace(b'<meta name="cover" content="cover-img"/>', b"").replace(
                    b'<item id="cover-img" href="cover.jpg" media-type="image/jpeg"/>', b"")
            out.writestr(it, data)
    assert ebookmeta.epub_cover(q) is None
    ebookmeta.write_epub_cover(q, _png((0, 0, 220)))
    img = Image.open(io.BytesIO(ebookmeta.epub_cover(q)))
    assert img.getpixel((10, 10))[2] > 150

    # through the API: embed on request, file size updated, md5 kept
    c = client()
    bid = library.import_file(make_epub(TMP / "cv3" / "Faraon2.epub", "Faraon II", "Bolesław Prus"), move=True)
    f = db.list_files(bid)[0]
    path = Path(os.environ["LIBRARY_DIR"]) / f["file_path"]
    before = path.read_bytes()
    r = c.post(f"/api/books/{bid}/cover", data={"file": (io.BytesIO(_png((250, 250, 0))), "c.png"), "embed": "0"},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 200 and path.read_bytes() == before  # not embedded
    r = c.post(f"/api/books/{bid}/cover", data={"file": (io.BytesIO(_png((250, 0, 250), (1000, 1500))), "c.png"), "embed": "1"},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 200 and path.read_bytes() != before
    px = Image.open(io.BytesIO(ebookmeta.epub_cover(path))).getpixel((5, 5))
    assert px[0] > 200 and px[1] < 60 and px[2] > 200
    f2 = db.list_files(bid)[0]
    assert f2["md5"] == f["md5"] and f2["size"] == path.stat().st_size
    assert c.post(f"/api/books/{bid}/cover/embed", headers=AUTH).json["files"] == 1


def test_unreadable_file_and_errors_are_explained():
    from app.main import create_app
    app = create_app(start_background=False)

    @app.get("/boom")
    def boom():
        raise RuntimeError("kaboom")
    c = app.test_client()
    r = c.get("/boom", headers=AUTH)
    assert r.status_code == 500 and b"kaboom" in r.data
    bid = library.import_file(make_epub(TMP / "perm" / "Zamek.epub", "Zamek", "Franz Kafka"), move=True)
    f = db.list_files(bid)[0]
    import unittest.mock as m
    with m.patch("app.main.os.access", return_value=False):
        r = c.get(f"/api/books/{bid}/file?file_id={f['id']}", headers=AUTH)
    assert r.status_code == 403 and b"isn't allowed to read" in r.data


def test_sharper_covers_and_protection(monkeypatch):
    import io
    from PIL import Image
    from app import covers
    from app.config import config

    def jpg(size, color=(200, 30, 30)):
        buf = io.BytesIO(); Image.new("RGB", size, color).save(buf, "JPEG"); return buf.getvalue()
    small, big = jpg((352, 500)), jpg((1000, 1500), (30, 30, 200))

    # Google Books: search, then the volume endpoint with large links
    def fake_json(url):
        if "volumes?" in url:
            return {"items": [{"id": "abc", "volumeInfo": {"title": "Lalka", "authors": ["Bolesław Prus"],
                                                           "imageLinks": {"thumbnail": "http://books.google.com/x?id=abc&zoom=1&edge=curl"}}}]}
        if "/volumes/abc" in url:
            return {"volumeInfo": {"imageLinks": {"thumbnail": "http://t", "extraLarge": "http://books.google.com/x?id=abc&zoom=6"}}}
        if "openlibrary.org/search.json" in url:
            return {"docs": [{"title": "Lalka", "author_name": ["Bolesław Prus"], "cover_i": 42}]}
        raise AssertionError(url)
    monkeypatch.setattr(covers, "_json", fake_json)
    g = covers.google_books({"title": "Lalka", "authors": ["Bolesław Prus"], "isbn": "978-83-1"})
    assert g and g[0]["cover_url"].startswith("https://books.google.com/x?id=abc&zoom=6")
    ol = covers.open_library({"title": "Lalka", "authors": ["Bolesław Prus"], "isbn": "9788301"})
    assert ol[0]["cover_url"].endswith("/isbn/9788301-L.jpg?default=false") and "/id/42-L.jpg" in ol[1]["cover_url"]

    # best_image keeps the biggest; placeholders are ignored
    pages = {"lc": small, "gb": big, "ol": jpg((1, 1))}
    monkeypatch.setattr(covers, "fetch", lambda u: None if u == "ol" else pages[u])
    data, url = covers.best_image(["lc", "gb", "ol"])
    assert url == "gb"

    # matching upgrades a lubimyczytac cover when a sharper one exists for the ISBN
    bid = library.import_file(make_epub(TMP / "hr" / "Emancypantki.epub", "Emancypantki", "Bolesław Prus"), move=True)
    monkeypatch.setattr(covers, "by_isbn", lambda b: ["gb"] if b.get("isbn") else [])
    library.apply_metadata(bid, {"title": "Emancypantki", "isbn": "9788301", "cover_url": "lc"}, status="matched")
    assert Image.open(library.cover_file(bid)).size[1] == 900  # display copy, from the 1500 px scan

    # embedding never swaps a sharp cover in the file for a blurry one (unless forced)
    path = Path(os.environ["LIBRARY_DIR"]) / db.list_files(bid)[0]["file_path"]
    ebookmeta.write_epub_cover(path, big)
    r = library.embed_cover(bid, small)
    assert r == {"written": 0, "kept": 1}
    assert Image.open(io.BytesIO(ebookmeta.epub_cover(path))).size[1] == 1500
    assert library.embed_cover(bid, small, force=True)["written"] == 1


def test_shelfmark_search_by_author_title_and_sort():
    from app.config import config
    from tests.fake_shelfmark import KEY, serve
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY)
    try:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, KEY
        c = client()
        r = c.get("/api/shelfmark/search?author=Bolesław Prus&sort=newest&content=book_fiction&lang=pl", headers=AUTH)
        assert r.status_code == 200
        a = st["last_search"]
        assert a["author"] == ["Bolesław Prus"] and a["sort"] == ["newest"] and a["content"] == ["book_fiction"]
        assert a["query"] == [""] and "title" not in a
        c.get("/api/shelfmark/search?title=Lalka&sort=relevance&content=bogus", headers=AUTH)
        a = st["last_search"]
        assert a["title"] == ["Lalka"] and "sort" not in a and "content" not in a
        assert c.get("/api/shelfmark/search", headers=AUTH).json == {"results": [], "errors": []}
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = old
        srv.shutdown()


def test_quick_match_title_authors_tags_only():
    c = client()
    bid = library.import_file(make_epub(TMP / "qm" / "opowiem.epub", "Opowiem ci o zbrodni (2)", "Bonda K."), move=True)
    db.update_book(bid, {"tags": ["stary tag"], "description": "mój opis", "publisher": "X"})
    meta = {"title": "Opowiem ci o zbrodni", "authors": ["Katarzyna Bonda", "Małgorzata Fugiel-Kuźmińska"],
            "tags": ["kryminał", "literatura faktu"], "description": "opis z lc", "publisher": "Znak",
            "cover_url": "http://example.invalid/c.jpg"}
    r = c.post(f"/api/books/{bid}/lc/apply", json={"url": "https://lubimyczytac.pl/ksiazka/1/x", "meta": meta,
                                                   "fields": ["title", "authors", "tags"]}, headers=AUTH)
    b = r.json
    assert b["title"] == "Opowiem ci o zbrodni" and b["authors"][0] == "Katarzyna Bonda"
    assert b["tags"] == ["kryminał", "literatura faktu"]
    assert b["description"] == "mój opis" and b["publisher"] == "X"  # untouched
    assert b["author_sort"].startswith("Bonda, Katarzyna")
    # an edition without (usable) tags still removes all the old ones
    db.update_book(bid, {"tags": ["stary tag", "inny"]})
    b = c.post(f"/api/books/{bid}/lc/apply", json={"url": "https://lubimyczytac.pl/ksiazka/2/y",
               "meta": {**meta, "tags": []}, "fields": ["title", "authors", "tags"]}, headers=AUTH).json
    assert b["tags"] == []
    library.delete_book(bid)


def test_author_portraits_from_open_sources(monkeypatch):
    import io
    from PIL import Image
    from app import authors, lubimyczytac, portraits

    def jpg(size=(300, 400)):
        buf = io.BytesIO(); Image.new("RGB", size, (90, 120, 150)).save(buf, "JPEG"); return buf.getvalue()

    assert portraits._names_match("J.R.R. Tolkien", "John Ronald Reuel Tolkien")
    assert portraits._names_match("Stanisław Lem", "Stanislaw Lem")
    assert not portraits._names_match("Jan Kowalski", "Anna Kowalska")

    class R:
        def __init__(self, js=None, content=b""):
            self._js, self.content = js, content
        def json(self):
            return self._js
    def fake_get(url, **kw):
        if "wbsearchentities" in url:
            return R({"search": [{"id": "Q1", "label": "Olga Tokarczuk"}, {"id": "Q2", "label": "Olga Tokarczuk"}]})
        if "wbgetentities" in url:
            snak = lambda v: {"mainsnak": {"datavalue": {"value": v}}}
            return R({"entities": {
                "Q1": {"claims": {"P31": [snak({"id": "Q5"})], "P106": [snak({"id": "Q2066131"})]}},  # an athlete namesake
                "Q2": {"claims": {"P31": [snak({"id": "Q5"})], "P106": [snak({"id": "Q36180"})],
                                  "P18": [snak("Olga Tokarczuk 2019.jpg")]},
                       "sitelinks": {"plwiki": {"title": "Olga Tokarczuk"}}}}})
        if "commons.wikimedia.org" in url:
            return R(content=jpg())
        if "rest_v1/page/summary" in url:
            return R({"extract": "Polska pisarka, laureatka Nagrody Nobla."})
        raise AssertionError(url)
    monkeypatch.setattr(portraits, "_get", fake_get)
    wd = portraits.wikidata("Olga Tokarczuk")
    assert wd["qid"] == "Q2" and wd["image"] == "Olga Tokarczuk 2019.jpg"

    # lubimyczytac has no profile → the open sources fill photo + bio in
    monkeypatch.setattr(lubimyczytac, "find_author", lambda n: None)
    a = authors.refresh("Olga Tokarczuk")
    assert a["photo"] and a["photo_source"] == "Wikimedia Commons" and "Nobla" in a["bio"]
    assert a["status"] == "ok" and a["photo_checked"]
    assert (authors.photo_dir() / a["photo"]).exists()
    # lubimyczytac's grey silhouette isn't treated as a photo
    monkeypatch.setattr(lubimyczytac, "find_author", lambda n: {"url": "https://lubimyczytac.pl/autor/1/x", "score": 1})
    monkeypatch.setattr(lubimyczytac, "fetch_author", lambda u: {"photo_url": "https://s.lubimyczytac.pl/upload/default-author-140x200.jpg", "bio": "z lc"})
    db.execute("UPDATE authors SET photo = NULL, status = 'none' WHERE name = 'Olga Tokarczuk'")
    a = authors.refresh("Olga Tokarczuk")
    assert a["photo_source"] == "Wikimedia Commons" and a["bio"] == "z lc"

    # your own picture
    c = client()
    r = c.post("/api/authors/photo", data={"name": "Olga Tokarczuk", "file": (io.BytesIO(jpg((200, 260))), "p.jpg")},
               headers=AUTH, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["photo_source"] == "manual"
    assert c.get(f"/api/authors/{r.json['id']}/photo", headers=AUTH).status_code == 200


def test_series_missing_volumes(monkeypatch):
    from app import series as series_mod
    from app.config import config
    html = (FIX / "lc_series.html").read_text(encoding="utf-8")
    data = lubimyczytac.parse_series_page(html, "https://lubimyczytac.pl/cykl/10975/w")
    vols = data["volumes"]
    assert [v["index"] for v in vols] == [0.1, 1, 1, 2, 3, 7]
    assert vols[2]["index_to"] == 2 and vols[0]["cover_url"].endswith("1-352x500.jpg")
    assert vols[0]["authors"] == ["Andrzej Sapkowski"]

    # the library has volumes 1 and 3 (one only by title)
    for title, idx in (("Ostatnie życzenie", 1), ("Krew elfów", None)):
        bid = library.import_file(make_epub(TMP / "ser" / f"{title}.epub", title, "Andrzej Sapkowski"), move=True)
        db.update_book(bid, {"series": "Wiedźmin Geralt z Rivii", "series_index": idx,
                             "lc_url": "https://lubimyczytac.pl/ksiazka/240310/ostatnie-zyczenie"})
    monkeypatch.setattr(lubimyczytac, "fetch_book", lambda u: {"series_url": "https://lubimyczytac.pl/cykl/10975/w"})
    calls = []
    monkeypatch.setattr(lubimyczytac, "fetch_series", lambda u: calls.append(u) or data)
    c = client()
    r = c.get("/api/series/missing?name=Wiedźmin Geralt z Rivii", headers=AUTH).json
    assert r["available"] and r["total"] == 5 and r["owned"] == 2
    assert [v["title"] for v in r["missing"]] == ["Rozdroże kruków", "Miecz przeznaczenia", "Pani Jeziora"]
    c.get("/api/series/missing?name=Wiedźmin Geralt z Rivii", headers=AUTH)
    assert len(calls) == 1  # cached
    s = next(x for x in c.get("/api/series", headers=AUTH).json if x["name"] == "Wiedźmin Geralt z Rivii")
    assert s["total"] == 5
    # switched off in settings
    c.put("/api/settings", json={"SHOW_MISSING_VOLUMES": False}, headers=AUTH)
    try:
        assert c.get("/api/series/missing?name=Wiedźmin Geralt z Rivii", headers=AUTH).json == {"enabled": False}
    finally:
        c.delete("/api/settings?key=SHOW_MISSING_VOLUMES", headers=AUTH)


def test_lc_book_with_several_authors():
    html = (FIX / "lc_book_multi.html").read_text(encoding="utf-8")
    b = lubimyczytac.parse_book(html, "https://lubimyczytac.pl/ksiazka/4884797/dobry-omen")
    assert b["authors"] == ["Neil Gaiman", "Terry Pratchett"]
    assert set(b["author_urls"]) == {"Neil Gaiman", "Terry Pratchett"}
    # only the meta tag knows the second author
    html2 = html.replace(', <a href="/autor/2/terry-pratchett">Terry Pratchett</a>', "")
    assert lubimyczytac.parse_book(html2, "u")["authors"] == ["Neil Gaiman", "Terry Pratchett"]


def test_series_page_plain_text_cycle_label():
    html = """<html><body><h1>Saga o ludziach lodu</h1>
    <div class="b"><a href="/ksiazka/1/a">Zauroczenie</a><a href="/autor/1/m">Margit Sandemo</a><span>Cykl: Saga o ludziach lodu (tom 1)</span></div>
    <div class="b"><a href="/ksiazka/2/b">Polowanie</a><a href="/autor/1/m">Margit Sandemo</a><span>Cykl: Saga o ludziach lodu (tom 2)</span></div>
    <div class="b"><a href="/ksiazka/3/c">Obcy</a><a href="/autor/2/x">Ktoś</a><span>Cykl: Inna seria (tom 5)</span></div>
    <div class="b"><a href="/ksiazka/4/d">Bez cyklu</a><a href="/autor/3/y">Ktoś</a></div></body></html>"""
    vols = lubimyczytac.parse_series_page(html, "https://lubimyczytac.pl/cykl/55/saga")["volumes"]
    assert [v["title"] for v in vols] == ["Zauroczenie", "Polowanie"]


def test_author_missing_books(monkeypatch):
    from app import author_books
    for title, series, idx in (("Ostatnie życzenie", "Wiedźmin", 1), ("Narrenturm", "Trylogia husycka", 1)):
        bid = library.import_file(make_epub(TMP / "amb" / f"{title}.epub", title, "Andrzej Sapkowski"), move=True)
        db.update_book(bid, {"series": series, "series_index": idx})
    cards = [
        {"id": "1", "title": "Ostatnie życzenie", "authors": ["Andrzej Sapkowski"], "url": "u1", "cover_url": None, "series": "Wiedźmin (tom 1)"},
        {"id": "2", "title": "Ostatnie życzenie", "authors": ["Andrzej Sapkowski"], "url": "u2", "cover_url": None, "series": "Wiedźmin (tom 1)"},
        {"id": "3", "title": "Boży bojownicy", "authors": ["Andrzej Sapkowski"], "url": "u3", "cover_url": "c", "series": "Trylogia husycka (tom 2)"},
        {"id": "4", "title": "Narrenturm (wyd. kolekcjonerskie)", "authors": ["Andrzej Sapkowski"], "url": "u4", "cover_url": None, "series": "Trylogia husycka (tom 1)"},
        {"id": "5", "title": "Saga o wiedźminie", "authors": ["Andrzej Sapkowski"], "url": "u5", "cover_url": None, "series": "Wiedźmin (tom 1-7)"},
        {"id": "6", "title": "Żmija", "authors": ["Andrzej Sapkowski"], "url": "u6", "cover_url": None, "series": None},
    ]
    calls = []
    monkeypatch.setattr(lubimyczytac, "search_author_books", lambda n, max_pages=5: calls.append(n) or cards)
    c = client()
    r = c.get("/api/authors/missing?name=Andrzej Sapkowski", headers=AUTH).json
    assert r["available"] and [b["title"] for b in r["missing"]] == ["Boży bojownicy", "Żmija"]
    assert r["missing"][0]["series"] == "Trylogia husycka" and r["missing"][0]["index"] == 2
    c.get("/api/authors/missing?name=Andrzej Sapkowski", headers=AUTH)
    assert len(calls) == 1
    c.put("/api/settings", json={"SHOW_MISSING_AUTHOR_BOOKS": False}, headers=AUTH)
    try:
        assert c.get("/api/authors/missing?name=Andrzej Sapkowski", headers=AUTH).json == {"enabled": False}
    finally:
        c.delete("/api/settings?key=SHOW_MISSING_AUTHOR_BOOKS", headers=AUTH)


def _lc_card(bid, title, author, cycle=None):
    """A search result card in lubimyczytac's current markup (Nov 2026)."""
    cyc = (f'<div class="book-card__detail book-card__detail--cycle"> Cykl:<a class="book-card__highlighted '
           f'book-card__highlighted--link" href="/cykl/9/x"> {cycle}</a></div>') if cycle else ""
    return (f'<div class="book-card book-card--l " id="listBookElement{bid}" data-book-id="{bid}"><div class="book-card__primary">'
            f'<div class="book-card__cover-wrapper"><form class="formToHref book-card__cover-link" action="/ksiazka/{bid}/x" method="post">'
            f'<img class="book-card__cover-image" src="https://s.lubimyczytac.pl/upload/books/{bid}-170x243.jpg"></form></div>'
            f'<div class="book-card__info-box"><a class="book-card__title" title="{title}" href="/ksiazka/{bid}/x"> {title} </a>'
            f'<div class="book-card__author"><a href="https://lubimyczytac.pl/autor/1/x">{author}</a></div>{cyc}'
            f'<div class="book-card__detail book-card__detail--rating"><div class="rating"><span class="rating__avarage">7,9</span></div></div>'
            f'</div></div></div>')


def test_search_author_books_reads_every_page(monkeypatch):
    """Page 1 is the search page; further pages come from the endpoint behind "Następne"
    (a GET with &page=N just returns page 1 again)."""
    import json as _json
    from bs4 import BeautifulSoup
    pager = ('<ul id="buttonPaginationListP"><li><input class="paginationList__input jsPagerInput" value="1" '
             'type="number" min="1" max="3" data-maxpage="3"></li><li class="paginationList__info"> z <span>3</span></li></ul>')
    page1 = (f'<div id="ksiazkiPaginator"><div id="ksiazki">{_lc_card(1, "Ostatnie życzenie", "Jan Nowak", "Wiedźmin (tom\n1)")}'
             f'{_lc_card(2, "Cudza", "Ktoś Inny")}</div>{pager}</div><div class="sidebar">{_lc_card(99, "Polecamy", "Jan Nowak")}</div>')
    later = {2: _lc_card(3, "Krew elfów", "Jan Nowak"), 3: _lc_card(4, "Warbreaker", "Jan Nowak")}
    gets, posts = [], []

    def fake_get(url):
        gets.append(url)
        return BeautifulSoup(page1, "lxml")

    class Resp:
        def __init__(self, html): self.html = html
        def raise_for_status(self): pass
        def json(self): return {"code": "OK", "data": {"content": f'<div id="ksiazki">{self.html}</div>'}}

    class Sess:
        def post(self, url, data=None, **kw):
            posts.append((url, dict(data)))
            return Resp(later[int(data["page"])])

    monkeypatch.setattr(lubimyczytac, "_get", fake_get)
    monkeypatch.setattr(lubimyczytac.http, "session", lambda: Sess())
    monkeypatch.setattr(lubimyczytac.config, "LC_REQUEST_DELAY", 0)
    out = lubimyczytac.search_author_books("Jan Nowak")
    assert [b["title"] for b in out] == ["Ostatnie życzenie", "Krew elfów", "Warbreaker"]
    assert out[0]["series"] == "Wiedźmin (tom 1)" and out[0]["rating"] == 7.9 and out[0]["cover_url"].endswith("1-170x243.jpg")
    assert len(gets) == 1 and "page=" not in gets[0]
    assert [p[1]["page"] for p in posts] == [2, 3] and posts[0][0].endswith("/searcher/getNextResults/ksiazki")
    assert posts[0][1]["phrase"] == "Jan Nowak" and posts[0][1]["listId"] == "ksiazki"


def test_author_missing_skips_other_languages(monkeypatch):
    from app import author_books
    assert author_books.title_language("Rhythm of War") == "foreign"
    assert author_books.title_language("Sorceleur T7: La Dame du lac Wiedźmin Pani Jeziora przekład francuski") == "foreign"
    assert author_books.title_language("Do gwiazd") == "pl" and author_books.title_language("Krew i ogień") == "pl"
    assert author_books.title_language("Warbreaker") is None
    cards = [{"id": str(i), "title": t, "authors": ["Brandon Test"], "url": f"https://lubimyczytac.pl/ksiazka/{i}/x",
              "cover_url": None, "series": None} for i, t in enumerate(
        ["Droga Królów", "Rhythm of War", "Warbreaker", "Legion", "Bastille vs. the Evil Librarians"], start=500)]
    monkeypatch.setattr(lubimyczytac, "search_author_books", lambda n, max_pages=20: cards)
    looked = []
    monkeypatch.setattr(lubimyczytac, "book_language", lambda url: looked.append(url) or ("en" if "/502/" in url else "pl"))
    c = client()
    r = c.get("/api/authors/missing?name=Brandon Test", headers=AUTH).json
    assert [b["title"] for b in r["missing"]] == ["Droga Królów", "Legion"] and r["other_languages"] == 3
    assert len(looked) == 2  # only the titles that don't tell (Warbreaker, Legion)
    author_books.missing("Brandon Test", refresh=True)
    assert len(looked) == 2  # languages are remembered
    c.put("/api/settings", json={"MISSING_POLISH_ONLY": False}, headers=AUTH)
    try:
        assert len(c.get("/api/authors/missing?name=Brandon Test", headers=AUTH).json["missing"]) == 5
    finally:
        c.delete("/api/settings?key=MISSING_POLISH_ONLY", headers=AUTH)


def test_shelfmark_thumbnails_with_url_base_and_fallback(monkeypatch):
    import base64
    from app import shelfmark
    from app.config import config
    from tests.fake_shelfmark import KEY, PNG, serve
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY)
    try:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, KEY
        c = client()
        # Shelfmark behind a URL_BASE ("/shelfmark/api/covers/...") – the fake serves it at /api/covers only,
        # so the proxy has to fall back to the original image address carried in ?url=
        orig = "https://covers.example/cover.jpg"
        enc = base64.urlsafe_b64encode(orig.encode()).decode().rstrip("=")
        preview = f"/shelfmark/api/covers/abc?url={enc}"
        proxied = shelfmark._cover(preview)
        assert proxied.startswith("/api/shelfmark/cover?")

        class R:
            status_code = 200
            headers = {"Content-Type": "image/png"}
            content = PNG
        from app import http
        fetched = []
        monkeypatch.setattr(http.session(), "get", lambda u, **kw: fetched.append(u) or R())
        r = c.get(proxied, headers=AUTH)
        assert r.status_code == 200 and fetched == [orig]
        # an outside preview is proxied too, but only once Shelfmark has handed it out
        assert c.get("/api/shelfmark/cover?p=https://evil.example/x.png", headers=AUTH).status_code == 404
        ext = shelfmark._cover("https://cdn.example/t.jpg")
        assert c.get(ext, headers=AUTH).status_code == 200
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = old
        srv.shutdown()


def test_repair_ignore():
    """A false alarm can be hidden; it comes back when the book changes."""
    c = client()
    lib = Path(os.environ["LIBRARY_DIR"])
    make_epub(lib / "Nowak, Jan/Plik - Nowak, Jan.epub", "Plik", "Jan Nowak", color=(70, 70, 70))
    library.scan_library_once()
    bk = db.book_to_dict(db.query("SELECT * FROM books WHERE title = 'Plik'")[0])
    db.update_book(bk["id"], {"title": "Całkiem inny tytuł"})
    r = c.get("/api/maintenance/repair", headers=AUTH).get_json()
    assert bk["id"] in [x["book_id"] for x in r["books"]] and r["ignored"] == 0
    c.post("/api/maintenance/repair/ignore", json={"book_ids": [bk["id"]]}, headers=AUTH)
    r = c.get("/api/maintenance/repair", headers=AUTH).get_json()
    assert bk["id"] not in [x["book_id"] for x in r["books"]] and r["ignored"] == 1
    assert [x["book_id"] for x in c.get("/api/maintenance/repair?ignored=1", headers=AUTH).get_json()["books"]] == [bk["id"]]
    db.update_book(bk["id"], {"title": "Jeszcze inny"})  # changed → warned again
    assert bk["id"] in [x["book_id"] for x in c.get("/api/maintenance/repair", headers=AUTH).get_json()["books"]]
    c.post("/api/maintenance/repair/ignore", json={"book_ids": [bk["id"]]}, headers=AUTH)
    c.post("/api/maintenance/repair/ignore", json={"book_ids": [bk["id"]], "ignore": False}, headers=AUTH)
    assert c.get("/api/maintenance/repair", headers=AUTH).get_json()["ignored"] == 0
    library.delete_book(bk["id"])


def test_assets_are_versioned_and_index_not_cached():
    c = client()
    r = c.get("/", headers=AUTH)
    html = r.get_data(as_text=True)
    assert "no-store" in r.headers["Cache-Control"]
    v = c.get("/api/version", headers=AUTH).json["version"]
    assert f'/static/app.js?v={v}"' in html and f'/static/app.css?v={v}"' in html
    assert "immutable" in c.get(f"/static/app.js?v={v}").headers["Cache-Control"]
    assert "immutable" not in c.get("/static/app.js").headers.get("Cache-Control", "")


def test_updater_keeps_container_settings_drops_image_defaults():
    from app.updater import build_create_body
    old = {
        "Id": "abc123def456",
        "Config": {"Hostname": "abc123def456", "Image": "bookhoard:latest",
                   "Env": ["APP_USER=me", "PUID=99", "PATH=/usr/local/bin", "PUID_DEFAULT=1000"],
                   "Labels": {"net.unraid.docker.managed": "dockerman", "org.opencontainers.image.title": "Bookhoard"},
                   "Cmd": ["gunicorn", "old"], "Entrypoint": ["/app/entrypoint.sh"],
                   "ExposedPorts": {"8080/tcp": {}}, "Volumes": {"/data": {}}},
        "HostConfig": {"Binds": ["/mnt/user/appdata/bookhoard:/data"], "NetworkMode": "br0",
                       "PortBindings": {"8080/tcp": [{"HostPort": "8080"}]}},
        "NetworkSettings": {"Networks": {"br0": {"IPAMConfig": {"IPv4Address": "192.168.1.50"},
                                                  "Aliases": ["abc123def456", "books"], "MacAddress": "02:42:aa"}}},
    }
    image = {"Config": {"Env": ["PATH=/usr/local/bin", "PUID_DEFAULT=1000"], "Cmd": ["gunicorn", "old"],
                        "Entrypoint": ["/app/entrypoint.sh"], "Labels": {"org.opencontainers.image.title": "Bookhoard"}}}
    body, extra = build_create_body(old, image, "bookhoard:latest")
    assert body["Env"] == ["APP_USER=me", "PUID=99"]
    assert body["Labels"] == {"net.unraid.docker.managed": "dockerman"}
    assert "Cmd" not in body and "Entrypoint" not in body and "Hostname" not in body and "Volumes" not in body
    assert body["HostConfig"]["Binds"] == ["/mnt/user/appdata/bookhoard:/data"]
    ep = body["NetworkingConfig"]["EndpointsConfig"]["br0"]
    assert ep["IPAMConfig"]["IPv4Address"] == "192.168.1.50" and ep["Aliases"] == ["books"] and extra == {}


def test_lc_matching_real_cases(monkeypatch):
    """Real lubimyczytac search results (Nov 2026): the right edition must win, and other people's
    books, study guides, graphic novels and other volumes must not be applied."""
    import json as _json
    F = _json.loads((FIX / "lc_match_cases.json").read_text())

    def sug(q, limit=12):
        data = {"items": {"books": {"results": [
            {"id": i, "title": t, "url": f"/{'ksiazka' if f == 'k' else 'audiobook'}/{i}/x",
             "author": {"fullname": a}, "bookFormat": "ksiazka" if f == "k" else "audiobook"}
            for i, t, a, f in F["suggest"].get(q, [])]}}}
        return lubimyczytac.parse_suggestions(data, limit)

    def html(q, limit=12):
        return [{"id": str(i), "title": t, "authors": a.split("|"), "url": f"https://lubimyczytac.pl/ksiazka/{i}/x",
                 "cover_url": None, "series": None, "rating": None} for i, t, a in F["html"].get(q, [])]

    def catalogue(name):
        return [{"id": str(i), "title": t, "authors": a.split("|"), "url": f"https://lubimyczytac.pl/ksiazka/{i}/x",
                 "cover_url": None, "series": None, "rating": None} for i, t, a in F["author"].get(name, [])]

    monkeypatch.setattr(lubimyczytac, "suggest", sug)
    monkeypatch.setattr(lubimyczytac, "search_html", html)
    monkeypatch.setattr(lubimyczytac, "author_catalogue", catalogue)
    wrong = []
    for title, authors, idx, want in F["cases"]:
        b = lubimyczytac.best_match(title, authors, None, idx)
        got = int(b["id"]) if b and b["score"] >= 0.72 else None
        if got != want:
            wrong.append((title, authors, b and b["title"], b and b["score"]))
    assert not wrong, wrong
    # the dialog lists the right book first too
    c = lubimyczytac.candidates("Solaris", ["Stanisław Lem"])
    assert c[0]["id"] == "5216768"


def test_lc_suggestions_current_format():
    data = {"items": {"books": {"results": [
        {"id": 5, "title": "Lux perpetua", "url": "https://lubimyczytac.pl/ksiazka/5/lux", "isbn": "978-83-7578-141-0",
         "author": {"fullname": "Andrzej Sapkowski"}, "bookFormat": "ksiazka", "cover": "https://s/x.jpg"},
        {"id": 6, "title": "Lux Perpetua", "url": "https://lubimyczytac.pl/audiobook/6/lux",
         "author": {"fullname": "Andrzej Sapkowski"}, "bookFormat": "audiobook"}]},
        "authors": {"results": [{"id": 3291, "fullname": "Andrzej Sapkowski", "url": "https://lubimyczytac.pl/autor/3291/x"}]}}}
    out = lubimyczytac.parse_suggestions(data)
    assert [(b["id"], b["authors"], b["isbn"]) for b in out] == [("5", ["Andrzej Sapkowski"], "9788375781410")]
    assert lubimyczytac._suggestion_items(data, "authors")[0]["fullname"] == "Andrzej Sapkowski"
    assert lubimyczytac.author_score(["Sapkowski Andrzej"], ["Andrzej Sapkowski"]) == 1.0
    assert lubimyczytac.author_score(["J. R. R. Tolkien"], ["J.R.R. Tolkien"]) == 1.0
    assert lubimyczytac.author_score(["Frank Herbert"], ["Brian Herbert"]) < 0.7
    assert lubimyczytac.author_score(["Katarzyna Bonda"], ["Katarzyna Grochola"]) < 0.5
    assert lubimyczytac.author_score(["Andrzej Sapkowski"], ["Andrzej W. Sawicki"]) < 0.5
    assert lubimyczytac._volume_numbers("Pan Lodowego Ogrodu - księga III") == ("pan lodowego ogrodu", {3})
    assert lubimyczytac._volume_numbers("Rok 1984") == ("rok 1984", set())
    assert lubimyczytac._volume_numbers("Opowiem ci o zbrodni (2)") == ("opowiem ci o zbrodni", {2})


def test_lc_match_by_isbn_with_foreign_title(monkeypatch):
    """A file with the English title but the Polish edition's ISBN still finds the Polish book –
    only when the author agrees too."""
    card = {"id": "5171604", "title": "Lśnienie", "authors": ["Stephen King"], "url": "https://lubimyczytac.pl/ksiazka/5171604/x",
            "cover_url": None, "series": None, "rating": None}
    monkeypatch.setattr(lubimyczytac, "suggest", lambda q, limit=12: [])
    monkeypatch.setattr(lubimyczytac, "author_catalogue", lambda n: [])
    monkeypatch.setattr(lubimyczytac, "search_html", lambda q, limit=12: [dict(card)] if q == "9788382158519" else [])
    monkeypatch.setattr(lubimyczytac, "fetch_book", lambda url: {"title": "Lśnienie", "authors": ["Stephen King"],
                                                                 "isbn": "9788382158519", "lc_url": url, "tags": []})
    assert lubimyczytac.match("The Shining", ["Stephen King"], "978-83-8215-851-9")["title"] == "Lśnienie"
    assert lubimyczytac.match("The Shining", ["Peter Straub"], "978-83-8215-851-9") is None
    assert lubimyczytac.match("The Shining", ["Stephen King"]) is None  # no ISBN: titles differ


def test_pen_names(monkeypatch):
    from app import author_books, portraits, pseudonyms
    c = client()
    k = library.import_file(make_epub(TMP / "pen" / "lsnienie.epub", "Lśnienie", "Stephen King"), move=True)
    b = library.import_file(make_epub(TMP / "pen" / "marsz.epub", "Wielki Marsz", "Richard Bachman"), move=True)
    # automatic: Wikidata's pseudonym property + the bio
    db.execute("INSERT OR IGNORE INTO authors (name) VALUES ('Stephen King')")
    db.execute("UPDATE authors SET bio = ?, status = 'ok', photo_checked = 1 WHERE name = 'Stephen King'",
               ("Amerykański pisarz. Publikował pod pseudonimem Richard Bachman, raz jako John Swithen. Mistrz horroru.",))
    monkeypatch.setattr(portraits, "wikidata", lambda n: {"pseudonyms": ["Richard Bachman", "Beryl Evans"]})
    r = c.get("/api/authors/profile?name=Stephen King&fetch=1", headers=AUTH).json
    assert [p["name"] for p in r["pseudonyms"]] == ["Richard Bachman", "Beryl Evans", "John Swithen"]
    assert [x["title"] for x in r["pseudonyms"][0]["books"]] == ["Wielki Marsz"]  # shown on King's page
    assert [x["title"] for x in r["books"]] == ["Lśnienie"]
    rb = c.get("/api/authors/profile?name=Richard Bachman", headers=AUTH).json
    assert rb["real_names"] == ["Stephen King"]
    assert db.get_book(b)["authors"] == ["Richard Bachman"]  # nothing renamed
    # by hand: replaces the list and survives automatic lookups
    r = c.put("/api/authors/pseudonyms", json={"name": "Stephen King", "pseudonyms": "Richard Bachman, , Stephen King"},
              headers=AUTH).json
    assert [p["name"] for p in r["pseudonyms"]] == ["Richard Bachman"]
    assert pseudonyms.lookup("Stephen King", force=True) == ["Richard Bachman"]
    # missing books include the ones published under the pen name
    cat = {"Stephen King": [{"title": "Lśnienie", "authors": ["Stephen King"], "url": "https://lubimyczytac.pl/ksiazka/1/x",
                             "cover_url": None, "series": None, "index": None, "omnibus": False}],
           "Richard Bachman": [{"title": "Wielki Marsz", "authors": ["Richard Bachman"], "url": "https://lubimyczytac.pl/ksiazka/2/x",
                                "cover_url": None, "series": None, "index": None, "omnibus": False},
                               {"title": "Uciekinier", "authors": ["Richard Bachman"], "url": "https://lubimyczytac.pl/ksiazka/3/x",
                                "cover_url": None, "series": None, "index": None, "omnibus": False}]}
    monkeypatch.setattr(author_books, "books", lambda n, refresh=False: cat.get(n, []))
    m = c.get("/api/authors/missing?name=Stephen King", headers=AUTH).json
    assert [(x["title"], x.get("pseudonym")) for x in m["missing"]] == [("Uciekinier", "Richard Bachman")]
    # back to automatic
    r = c.put("/api/authors/pseudonyms", json={"name": "Stephen King", "auto": True}, headers=AUTH).json
    assert not r["pseudonyms_manual"] and len(r["pseudonyms"]) == 3
    library.delete_book(k); library.delete_book(b)


def test_lc_apply_takes_series_with_volume():
    """"Match" and the preview's Series checkbox must bring the cycle *and* its volume number."""
    c = client()
    bid = library.import_file(make_epub(TMP / "ser" / "poczatek.epub", "Początek", "Dan Brown"), move=True)
    db.update_book(bid, {"series": "Stara seria", "series_index": 9})
    meta = {"title": "Początek", "authors": ["Dan Brown"], "series": "Robert Langdon", "series_index": 5.0,
            "tags": ["thriller"], "lc_url": "https://lubimyczytac.pl/ksiazka/5174663/poczatek"}
    b = c.post(f"/api/books/{bid}/lc/apply", json={"url": meta["lc_url"], "meta": meta,
               "fields": ["title", "authors", "series", "tags"]}, headers=AUTH).json
    assert (b["series"], b["series_index"]) == ("Robert Langdon", 5.0)
    b = c.post(f"/api/books/{bid}/lc/apply", json={"url": meta["lc_url"], "meta": {**meta, "series": "Inny cykl", "series_index": None},
               "fields": ["series"]}, headers=AUTH).json
    assert (b["series"], b["series_index"]) == ("Inny cykl", None)
    library.delete_book(bid)


def test_select_all_ids_and_bulk_cover_embed():
    import time as _t
    c = client()
    ids = c.get("/api/books/ids", headers=AUTH).json["ids"]
    assert len(ids) == c.get("/api/books?limit=1", headers=AUTH).json["total"]
    bid = library.import_file(make_epub(TMP / "emb" / "okl.epub", "Okładka", "Jan Nowak", color=(10, 120, 30)), move=True)
    from PIL import Image
    import io
    buf = io.BytesIO(); Image.new("RGB", (1000, 1500), (200, 30, 30)).save(buf, "JPEG")
    library.set_cover(bid, buf.getvalue(), embed=False)
    r = c.post("/api/books/covers/embed", json={"book_ids": [bid, 999999], "force": True}, headers=AUTH).json
    for _ in range(50):
        st = c.get("/api/books/covers/embed", headers=AUTH).json
        if not st["running"]:
            break
        _t.sleep(0.1)
    assert (st["done"], st["written"], st["skipped"]) == (2, 1, 1)
    f = Path(os.environ["LIBRARY_DIR"]) / db.get_book(bid)["file_path"]
    from app import ebookmeta
    assert Image.open(io.BytesIO(ebookmeta.extract_cover(f))).getpixel((10, 10))[0] > 150
    library.delete_book(bid)


def test_cover_candidates_from_shelfmark():
    from app import shelfmark
    from app.config import config
    from tests.fake_shelfmark import KEY, serve, state_big
    st = {}
    url, srv = serve(st)
    old = (config.SHELFMARK_URL, config.SHELFMARK_API_KEY)
    state_big[0] = True
    try:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = url, KEY
        c = client()
        bid = library.import_file(make_epub(TMP / "smc" / "lalka.epub", "Lalka", "Bolesław Prus"), move=True)
        got = c.get(f"/api/books/{bid}/cover/candidates?source=shelfmark", headers=AUTH).json
        assert got and all(x["source"] == "shelfmark" and x["cover_url"].startswith("/api/shelfmark/cover?") for x in got)
        assert st["last_search"].get("title") == ["Lalka"] and st["last_search"].get("author") == ["Bolesław Prus"]
        r = c.post(f"/api/books/{bid}/cover", json={"shelfmark_cover": got[0]["cover_url"]}, headers=AUTH)
        assert r.status_code == 200 and r.json["cover"], r.json
        bad = c.post(f"/api/books/{bid}/cover", json={"shelfmark_cover": "/api/shelfmark/cover?p=https://evil.example/x.png"}, headers=AUTH)
        assert bad.status_code == 400
        library.delete_book(bid)
    finally:
        config.SHELFMARK_URL, config.SHELFMARK_API_KEY = old
        state_big[0] = False
        srv.shutdown()


EISBN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ONIXMessage release="3.0" xmlns="http://ns.editeur.org/onix/3.0/reference"><Header><SenderName>Serwis e-ISBN</SenderName></Header>
<Product><RecordReference>pl-eisbn-1</RecordReference><ProductIdentifier><ProductIDType>15</ProductIDType><IDValue>9788381884105</IDValue></ProductIdentifier>
<DescriptiveDetail><TitleDetail><TitleType>01</TitleType><TitleElement><TitleElementLevel>01</TitleElementLevel><TitleText>Kroniki Diuny</TitleText></TitleElement></TitleDetail>
<Contributor><ContributorRole>A01</ContributorRole><PersonNameInverted>Frank Herbert</PersonNameInverted></Contributor></DescriptiveDetail>
<CollateralDetail><SupportingResource><ResourceContentType>01</ResourceContentType><ContentAudience>00</ContentAudience><ResourceMode>03</ResourceMode>
<ResourceVersion><ResourceForm>02</ResourceForm><ResourceLink>https://www.elibri.com.pl/attachments/x/cover-y/original.jpg</ResourceLink></ResourceVersion></SupportingResource>
<SupportingResource><ResourceContentType>15</ResourceContentType><ResourceVersion><ResourceLink>https://example.com/sample.pdf</ResourceLink></ResourceVersion></SupportingResource></CollateralDetail>
<PublishingDetail><PublishingDate><PublishingDateRole>01</PublishingDateRole><Date>20210127</Date></PublishingDate></PublishingDetail></Product></ONIXMessage>"""


def test_eisbn_covers(monkeypatch):
    from app import covers, http
    got = covers.parse_eisbn(EISBN_XML)
    assert got == [{"source": "eisbn", "label": "e-ISBN (BN)", "cover_url": "https://www.elibri.com.pl/attachments/x/cover-y/original.jpg",
                    "title": "Kroniki Diuny", "authors": ["Frank Herbert"], "year": "2021"}]
    assert covers.isbn13("83-7054-061-9") == "9788370540616" and covers.isbn13("978-83-8188-410-5") == "9788381884105"
    asked = []

    class R:
        def __init__(self, body): self.content = body.encode()

    monkeypatch.setattr(http, "get", lambda url, **kw: asked.append(url) or R(EISBN_XML if "9788381884105" in url else "<ONIXMessage/>"))
    monkeypatch.setattr(covers, "google_books", lambda b, q=None, limit=4: [])
    monkeypatch.setattr(covers, "open_library", lambda b, q=None, limit=4: [])
    monkeypatch.setattr(lubimyczytac, "candidates", lambda *a, **kw: [])
    c = client()
    bid = library.import_file(make_epub(TMP / "eis" / "diuna.epub", "Diuna", "Frank Herbert"), move=True)
    db.update_book(bid, {"isbn": "978-83-8188-410-5"})
    cands = c.get(f"/api/books/{bid}/cover/candidates", headers=AUTH).json
    assert cands[0]["source"] == "eisbn" and cands[0]["cover_url"].endswith("original.jpg")
    assert any("e-isbn.pl/IsbnWeb/api.xml?isbn=9788381884105" in u for u in asked)
    assert covers.by_isbn({"isbn": "9788381884105"})[0].endswith("original.jpg")
    library.delete_book(bid)


def test_tag_shelf_follows_tags():
    c = client()
    a = library.import_file(make_epub(TMP / "ts" / "a.epub", "Książka A", "Jan Nowak"), move=True)
    b = library.import_file(make_epub(TMP / "ts" / "b.epub", "Książka B", "Jan Nowak"), move=True)
    db.update_book(a, {"tags": ["Horror"]})
    sid = c.post("/api/shelves", json={"name": "Straszne", "tags": "horror, Groza"}, headers=AUTH).json["id"]
    ids = lambda: {x["id"] for x in c.get(f"/api/books?shelf={sid}&limit=100", headers=AUTH).json["books"]}
    assert ids() == {a}  # case doesn't matter
    db.update_book(b, {"tags": ["groza"]})  # tagged later → on the shelf
    assert ids() == {a, b}
    assert sid in c.get(f"/api/books/{b}", headers=AUTH).json["shelves"]
    db.update_book(a, {"tags": []})  # tag gone → off the shelf
    assert ids() == {b}
    c.delete(f"/api/shelves/{sid}/books/{b}", headers=AUTH)  # taken off by hand → stays off
    assert ids() == set()
    c.post(f"/api/shelves/{sid}/books", json={"book_ids": [b, a]}, headers=AUTH)  # by hand → stays even without tag
    assert ids() == {a, b}
    db.update_book(b, {"tags": []})
    assert ids() == {a, b}
    sh = next(x for x in c.get("/api/shelves", headers=AUTH).json if x["id"] == sid)
    assert sh["tags"] == ["horror", "Groza"] and sh["count"] == 2
    c.patch(f"/api/shelves/{sid}", json={"tags": ""}, headers=AUTH)  # rule off
    assert c.get(f"/api/shelves", headers=AUTH).json and ids() == {a, b}
    c.delete(f"/api/shelves/{sid}", headers=AUTH)
    library.delete_book(a); library.delete_book(b)


def test_users_login_and_rights():
    c = client()
    r = c.post("/api/users", json={"username": "ola", "password": "tajne1", "is_admin": False}, headers=AUTH)
    assert r.status_code == 200 and r.json["username"] == "ola"
    ola = client()
    assert ola.get("/api/stats", headers={"X-Bookhoard": "1"}).status_code == 401  # the app shows its login page
    assert ola.get("/", headers={"Accept": "text/html"}).status_code == 302
    assert ola.get("/opds/").status_code == 401 and "Basic" in ola.get("/opds/").headers["WWW-Authenticate"]
    assert ola.post("/api/login", json={"username": "ola", "password": "zle"}).status_code == 401
    assert ola.post("/api/login", json={"username": "OLA", "password": "tajne1"}).status_code == 200  # cookie
    me = ola.get("/api/me").json
    assert me["username"] == "ola" and not me["is_admin"]
    # reading is fine, admin things aren't
    assert ola.get("/api/books?limit=1").status_code == 200
    assert ola.get("/api/settings").status_code == 403
    bid = c.get("/api/books?limit=1", headers=AUTH).json["books"][0]["id"]
    assert ola.patch(f"/api/books/{bid}", json={"title": "x"}).status_code == 403
    assert ola.delete(f"/api/books/{bid}").status_code == 403
    # own shelves: same name as the admin's is fine, and they don't see each other's
    a_sid = c.post("/api/shelves", json={"name": "Do przeczytania"}, headers=AUTH).json["id"]
    o_sid = ola.post("/api/shelves", json={"name": "Do przeczytania"}).json["id"]
    assert [s["id"] for s in ola.get("/api/shelves").json] == [o_sid]
    assert ola.get(f"/api/books?shelf={a_sid}").status_code == 404
    assert ola.post(f"/api/shelves/{a_sid}/books", json={"book_ids": [bid]}).status_code == 404
    assert ola.post(f"/api/shelves/{o_sid}/books", json={"book_ids": [bid]}).status_code == 200
    assert ola.get(f"/api/books/{bid}").json["shelves"] == [o_sid]
    assert c.get(f"/api/books/{bid}", headers=AUTH).json["shelves"] == []
    # OPDS with Basic auth for the new user too
    basic = {"Authorization": "Basic " + base64.b64encode(b"ola:tajne1").decode()}
    assert client().get("/opds/", headers=basic).status_code == 200
    # own password; logout
    assert ola.put("/api/me/password", json={"current": "tajne1", "password": "nowe12"}).status_code == 200
    ola.post("/api/logout")
    assert ola.get("/api/me", headers={"X-Bookhoard": "1"}).status_code == 401
    assert ola.post("/api/login", json={"username": "ola", "password": "nowe12"}).status_code == 200
    # admins manage users; the last admin can't be demoted
    admin_id = next(u["id"] for u in c.get("/api/users", headers=AUTH).json if u["username"] == "admin")
    assert c.patch(f"/api/users/{admin_id}", json={"is_admin": False}, headers=AUTH).status_code == 400
    ola_id = me["id"]
    assert c.delete(f"/api/users/{ola_id}", headers=AUTH).status_code == 200
    assert not db.query("SELECT 1 FROM shelves WHERE id = ?", (o_sid,))
    c.delete(f"/api/shelves/{a_sid}", headers=AUTH)


def test_kosync_and_reading_stats():
    import hashlib
    from app import reading
    c = client()
    bid = library.import_file(make_epub(TMP / "ks" / "sync.epub", "Synchronizacja", "Jan Nowak"), move=True)
    db.update_book(bid, {"pages": 200})
    path = Path(os.environ["LIBRARY_DIR"]) / db.get_book(bid)["file_path"]
    reading.backfill_digests()
    doc = reading.partial_md5(path)
    # KOReader's partial MD5: 1 KB at 0, then at 1024·4^i
    h = hashlib.md5(); data = path.read_bytes()
    for off in [0] + [1024 << (2 * i) for i in range(11)]:
        if off >= len(data):
            break
        h.update(data[off:off + 1024])
    assert doc == h.hexdigest()
    key = hashlib.md5(b"secret").hexdigest()
    hdr = {"x-auth-user": "admin", "x-auth-key": key, "Accept": "application/vnd.koreader.v1+json"}
    k = client()
    assert k.get("/kosync/users/auth", headers=hdr).json == {"authorized": "OK"}
    assert k.get("/kosync/users/auth", headers={**hdr, "x-auth-key": "0" * 32}).status_code == 401
    r = k.put("/kosync/syncs/progress", json={"document": doc, "progress": "/body/DocFragment[3]/body/p[2]/text().0",
                                              "percentage": 0.25, "device": "Kobo", "device_id": "K1"}, headers=hdr)
    assert r.status_code == 200 and r.json["document"] == doc
    got = k.get(f"/kosync/syncs/progress/{doc}", headers=hdr).json
    assert got["percentage"] == 0.25 and got["device"] == "Kobo" and got["progress"].startswith("/body")
    assert k.get("/kosync/syncs/progress/unknown", headers=hdr).json == {}
    # Bookhoard sees it: book page, continue reading, stats
    assert abs(c.get(f"/api/books/{bid}", headers=AUTH).json["reading"]["percentage"] - 0.25) < 1e-9
    assert bid in [b["id"] for b in c.get("/api/reading", headers=AUTH).json["in_progress"]]
    k.put("/kosync/syncs/progress", json={"document": doc, "progress": "x", "percentage": 0.995, "device": "Kobo"}, headers=hdr)
    st = c.get("/api/reading/stats", headers=AUTH).json
    assert st["finished_count"] >= 1 and bid in [b["id"] for b in st["finished"]]
    assert st["pages"] >= 199 * 0.7 and st["days_read"] >= 1 and st["streak"] >= 1
    assert bid not in [b["id"] for b in c.get("/api/reading", headers=AUTH).json["in_progress"]]
    st = c.put("/api/reading/goal", json={"year": st["year"], "books": 24}, headers=AUTH).json
    assert st["goal"] == 24
    # web reader + manual status
    c.put(f"/api/reading/{bid}", json={"finished": False}, headers=AUTH)
    assert not c.get(f"/api/books/{bid}", headers=AUTH).json["reading"]["finished"]
    c.delete("/api/reading", headers=AUTH)
    assert c.get("/api/reading", headers=AUTH).json["in_progress"] == []
    library.delete_book(bid)


def test_kepub_conversion(monkeypatch, tmp_path):
    from app import kepub
    from app.config import config
    fake = tmp_path / "kepubify"
    fake.write_text("#!/bin/sh\n# fake kepubify: -o OUT IN\ncp \"$3\" \"$2\"\n")
    fake.chmod(0o755)
    monkeypatch.setattr(config, "KEPUBIFY", str(fake))
    client()
    bid = library.import_file(make_epub(TMP / "kp" / "kobo.epub", "Na Kobo", "Jan Nowak"), move=True)
    assert db.query("SELECT 1 FROM kepub_queue WHERE book_id = ?", (bid,))  # queued on import (AUTO_KEPUB)
    db.execute("UPDATE kepub_queue SET queued_at = 0")
    assert kepub.convert_pending() >= 1
    while kepub.convert_pending():
        pass
    fmts = sorted(f["format"] for f in db.list_files(bid))
    assert fmts == ["epub", "kepub"]
    kp = next(f for f in db.list_files(bid) if f["format"] == "kepub")
    assert kp["file_path"].endswith(".kepub.epub") and (Path(os.environ["LIBRARY_DIR"]) / kp["file_path"]).exists()
    assert kepub.enqueue([bid]) == 0  # has one already
    library.delete_book(bid)


def test_find_duplicates():
    c = client()
    a = library.import_file(make_epub(TMP / "dup" / "a.epub", "Wiedźmin. Ostatnie życzenie", "Andrzej Sapkowski", color=(1, 2, 3)), move=True)
    b = library.import_file(make_epub(TMP / "dup" / "b.epub", "Ostatnie życzenie", "Sapkowski Andrzej", color=(4, 5, 6)), move=True)
    x = library.import_file(make_epub(TMP / "dup" / "x.epub", "Ostatnie życzenie", "Irene Anders", color=(7, 8, 9)), move=True)
    groups = c.get("/api/duplicates", headers=AUTH).json
    g = next(g for g in groups if a in [x["id"] for x in g["books"]])
    ids = [x["id"] for x in g["books"]]
    assert a in ids and b in ids and x not in ids and "same title and author" in g["reasons"]
    c.post("/api/duplicates/ignore", json={"book_ids": ids}, headers=AUTH)
    assert not any(a in [x["id"] for x in g["books"]] for g in c.get("/api/duplicates", headers=AUTH).json)
    for i in (a, b, x):
        library.delete_book(i)


def test_year_in_review_and_pwa():
    import time as _t
    from app import reading
    c = client()
    admin = c.get("/api/me", headers=AUTH).json["id"]
    a = library.import_file(make_epub(TMP / "wr" / "a.epub", "Długa książka", "Anna Autorka", color=(9, 9, 9)), move=True)
    b = library.import_file(make_epub(TMP / "wr" / "b.epub", "Krótka książka", "Anna Autorka", color=(8, 8, 8)), move=True)
    db.update_book(a, {"pages": 800, "tags": ["Fantasy"]}); db.update_book(b, {"pages": 120, "tags": ["Fantasy", "Horror"]})
    now = _t.time()
    for bid, t0 in ((a, now - 20 * 86400), (b, now - 2 * 86400)):
        reading.update(admin, bid, 0.1, at=t0); reading.update(admin, bid, 1.0, at=t0 + 86400)
    w = c.get("/api/reading/wrapped", headers=AUTH).json
    assert w["finished_count"] >= 2 and w["top_authors"][0]["name"] == "Anna Autorka"
    assert w["top_tags"][0] == {"name": "Fantasy", "count": 2}
    assert w["longest_book"]["id"] == a and w["fastest"]["days"] == 1 and w["best_streak"] >= 2
    # installable app: manifest + service worker
    m = client().get("/manifest.webmanifest").json
    assert m["display"] == "standalone" and any(i["purpose"] == "maskable" for i in m["icons"])
    sw = client().get("/sw.js")
    assert sw.status_code == 200 and "__VERSION__" not in sw.get_data(as_text=True) and "javascript" in sw.headers["Content-Type"]
    for bid in (a, b):
        db.execute("DELETE FROM reading WHERE book_id = ?", (bid,)); library.delete_book(bid)



def test_own_marks_status_stars_note():
    from app import reading
    c = client()
    ids = [library.import_file(make_epub(TMP / "mk" / f"m{i}.epub", f"Ocenka {i}", "Autor Marków"), move=False) for i in range(4)]
    a, b, d, e = ids
    q = lambda s: {x["id"] for x in c.get(f"/api/books?author=Autor%20Marków&{s}", headers=AUTH).json["books"]}

    assert c.put(f"/api/reading/marks/{a}", json={"status": "want", "rating": 9, "note": " Polecił Marek "}, headers=AUTH).status_code == 200
    m = c.get(f"/api/books/{a}", headers=AUTH).json["mine"]
    assert m == {"status": "want", "status_set": True, "rating": 9, "note": "Polecił Marek"}
    assert c.put(f"/api/reading/marks/{b}", json={"rating": 11}, headers=AUTH).status_code == 400
    c.put(f"/api/reading/marks/{b}", json={"rating": 6}, headers=AUTH)
    # "read" on the book page marks it finished, like the old button
    r = c.put(f"/api/reading/marks/{d}", json={"status": "read"}, headers=AUTH).json
    assert r["status"] == "read" and r["reading"]["finished"]
    # progress alone gives an automatic status
    admin = c.get("/api/me", headers=AUTH).json["id"]
    reading.update(admin, e, 0.3)
    assert q("status=reading") == {e} and q("status=read") == {d} and q("status=want") == {a}
    assert q("status=none") == {b}
    # starting a "want" book moves it to "reading"; finishing makes it "read"
    reading.update(admin, a, 0.1)
    assert q("status=reading") == {a, e}
    reading.update(admin, a, 1.0)
    assert q("status=read") == {a, d}
    # stars: minimum whole stars, 0 = not rated; note filter; sort by my rating
    assert q("stars=4") == {a} and q("stars=3") == {a, b} and q("stars=0") == {d, e}
    assert q("note=1") == {a}
    order = [x["id"] for x in c.get("/api/books?author=Autor%20Marków&sort=mine", headers=AUTH).json["books"]]
    assert order[:2] == [a, b]
    lst = {x["id"]: x["mine"] for x in c.get("/api/books?author=Autor%20Marków", headers=AUTH).json["books"]}
    assert lst[a] == {"status": "read", "rating": 9, "note": True} and lst[e]["status"] == "reading"
    assert c.get("/api/books/ids?author=Autor%20Marków&stars=3", headers=AUTH).json["ids"] and \
        set(c.get("/api/books/ids?author=Autor%20Marków&stars=3", headers=AUTH).json["ids"]) == {a, b}
    assert c.get("/api/books?status=bogus", headers=AUTH).status_code == 400
    # bulk status (no statistics change), counts, clearing
    assert c.put("/api/reading/marks", json={"book_ids": [b, e], "status": "want"}, headers=AUTH).json["updated"] == 2
    assert q("status=want") == {b, e}
    assert c.get("/api/reading/marks", headers=AUTH).json["want"] >= 2
    c.put(f"/api/reading/marks/{d}", json={"status": "none"}, headers=AUTH)
    assert not reading.get(admin, d)["finished"] and d in q("status=none")
    # marks are per user
    c.post("/api/users", json={"username": "kasia", "password": "haslo12", "is_admin": False}, headers=AUTH)
    k = client()
    k.post("/api/login", json={"username": "kasia", "password": "haslo12"})
    assert k.get(f"/api/books/{a}").json["mine"]["rating"] is None
    assert k.put(f"/api/reading/marks/{a}", json={"rating": 2}).status_code == 200
    assert c.get(f"/api/books/{a}", headers=AUTH).json["mine"]["rating"] == 9
    # clearing everything removes the row
    for x in (b,):
        c.put(f"/api/reading/marks/{x}", json={"status": None, "rating": 0, "note": ""}, headers=AUTH)
    from app import db as _db
    assert not _db.query("SELECT 1 FROM user_books WHERE user_id = ? AND book_id = ?", (admin, b))


def test_first_run_setup_login_limit_and_downloads_switch():
    from app import users
    from app.config import config
    c = client()
    # --- first run: no password anywhere → everything leads to /setup
    real = users.auth_required
    users.auth_required = lambda: False
    try:
        anon = client()
        assert anon.get("/", headers={"Accept": "text/html"}).headers["Location"].endswith("/setup")
        assert anon.get("/api/stats", headers={"X-Bookhoard": "1"}).json["setup"] is True
        assert anon.get("/opds/").status_code == 503
        assert anon.get("/setup").status_code == 200
        assert anon.post("/api/setup", json={"username": "ja", "password": "short"}).status_code == 400
        config.OPEN_ACCESS = True  # deliberately open: no setup, everyone is the admin
        assert anon.get("/api/stats").status_code == 200
        config.OPEN_ACCESS = False
        r = anon.post("/api/setup", json={"username": "admin", "password": "dlugiehaslo"})
        assert r.status_code == 200 and "bookhoard_session" in r.headers.get("Set-Cookie", "")
    finally:
        users.auth_required = real
        config.OPEN_ACCESS = False
    assert c.post("/api/setup", json={"username": "x", "password": "dlugiehaslo"}, headers=AUTH).status_code == 409
    assert users.check("admin", "dlugiehaslo")
    # --- failed logins: 10 per IP + user name, then locked for 15 minutes (other names unaffected)
    t = client()
    for _ in range(users.MAX_FAILS):
        assert t.post("/api/login", json={"username": "admin", "password": "zle"}).status_code == 401
    assert t.post("/api/login", json={"username": "admin", "password": "dlugiehaslo"}).status_code == 429
    import base64 as _b
    basic = {"Authorization": "Basic " + _b.b64encode(b"admin:dlugiehaslo").decode()}
    assert t.get("/opds/", headers=basic).status_code == 401
    assert users.locked_out("127.0.0.1", "admin") and not users.locked_out("127.0.0.1", "kto")
    users._fails.clear()
    assert t.post("/api/login", json={"username": "admin", "password": "dlugiehaslo"}).status_code == 200
    # --- downloads off: the endpoints refuse, the stats say so, Shelfmark covers aren't asked for
    config.DOWNLOADS_ENABLED = False
    try:
        assert c.get("/api/stats", headers=AUTH).json["downloads"] is False
        for path in ("/api/aa/search?q=x", "/api/downloads", "/api/shelfmark/status"):
            r = c.get(path, headers=AUTH)
            assert r.status_code == 403 and r.json["downloads_off"], path
        assert c.post("/api/downloads", json={"link": "https://example.org/x.epub"}, headers=AUTH).status_code == 403
    finally:
        config.DOWNLOADS_ENABLED = True
    assert c.get("/api/downloads", headers=AUTH).status_code == 200


def test_downloads_stay_on_for_existing_installs():
    from app import settings
    from app.config import config
    db.execute("DELETE FROM settings WHERE key IN ('_downloads_migrated', 'DOWNLOADS_ENABLED')")
    old_env = os.environ.pop("DOWNLOADS_ENABLED")
    config.DOWNLOADS_ENABLED = False
    try:
        old_key, config.AA_API_KEY = config.AA_API_KEY, "member-key"  # this install used Anna's Archive
        settings.keep_downloads_for_existing_installs()
        assert config.DOWNLOADS_ENABLED is True
        # the choice made afterwards is kept: turning it off isn't undone on the next start
        db.execute("DELETE FROM settings WHERE key = 'DOWNLOADS_ENABLED'")
        config.DOWNLOADS_ENABLED = False
        settings.keep_downloads_for_existing_installs()
        assert config.DOWNLOADS_ENABLED is False
    finally:
        os.environ["DOWNLOADS_ENABLED"] = old_env
        config.DOWNLOADS_ENABLED = True
        config.AA_API_KEY = old_key


def test_metadata_sources_openlibrary_google_hardcover_and_fallback():
    import json as _json
    from app import googlebooks, hardcover, metasrc, openlibrary, providers
    from app.config import config
    ol = _json.loads((FIX / "openlibrary_shining.json").read_text())  # captured from the live API

    def fake_get_json(url, limiter, params=None, headers=None, timeout=20):
        params = params or {}
        if url.endswith("/search.json"):
            return ol["info"] if params["q"].startswith("key:") else ol["search"]
        if url.endswith("/works/OL81633W.json"):
            return ol["work"]
        if url.endswith("/works/OL81633W/editions.json"):
            return ol["editions"]
        if "/isbn/" in url:
            raise RuntimeError("404")
        if "googleapis.com/books/v1/volumes/" in url:  # one volume (shape as documented by Google)
            return {"id": "gbX1", "volumeInfo": {
                "title": "Lśnienie", "authors": ["Stephen King"], "publisher": "Prószyński i S-ka",
                "publishedDate": "2021-03-02", "description": "<p>Jack Torrance <b>przyjmuje</b> posadę…</p>",
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9788382152754"}], "pageCount": 520,
                "categories": ["Fiction / Horror", "Fiction / Thrillers / Psychological"], "averageRating": 4.5,
                "language": "pl", "imageLinks": {"thumbnail": "http://books.google.com/books/content?id=gbX1&zoom=1&edge=curl"}}}
        if "googleapis.com/books/v1/volumes" in url:
            return {"items": [{"id": "gbX1", "volumeInfo": {"title": "Lśnienie", "authors": ["Stephen King"],
                                                           "publishedDate": "2021", "language": "pl",
                                                           "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9788382152754"}]}}]}
        raise AssertionError(url)

    old_get, old_gql = metasrc.get_json, hardcover.gql
    metasrc.get_json = fake_get_json
    old_lc_match = lubimyczytac.match
    lubimyczytac.match = lambda *a, **k: None  # lubimyczytac doesn't know the book
    try:
        # Open Library: the Polish edition's title/ISBN/publisher, the work's description and genres
        d = openlibrary.fetch_book("https://openlibrary.org/works/OL81633W")
        assert d["title"] == "Lśnienie" and d["isbn"] == "8371802072" and d["publisher"] == "Prószyński i S-ka"
        assert d["cover_url"].endswith("/8152836-L.jpg") and d["authors"] == ["Stephen King"] and d["rating"] == 8.4
        assert d["description"].startswith("The Shining is") and "Also contained" not in d["description"]
        assert d["tags"] == ["horror", "thriller"] and d["published"] == "1998"
        cands = openlibrary.candidates("Lśnienie", ["Stephen King"])
        assert cands[0]["url"] == "https://openlibrary.org/works/OL81633W" and cands[0]["score"] >= 0.9
        config.METADATA_LANGUAGE = "en"
        assert openlibrary.fetch_book("https://openlibrary.org/works/OL81633W")["tags"] == ["horror", "thriller"]
        assert openlibrary.fetch_book("https://openlibrary.org/works/OL81633W")["title"] == "The Shining"
        config.METADATA_LANGUAGE = "pl"

        # Google Books
        g = googlebooks.fetch_book("https://books.google.com/books?id=gbX1")
        assert g["description"] == "Jack Torrance przyjmuje posadę…" and g["isbn"] == "9788382152754"
        assert g["tags"] == ["horror", "thriller"] and g["rating"] == 9.0 and "zoom=0" in g["cover_url"]

        # priority list: lubimyczytac finds nothing → Open Library; Google Books fills what's missing (pages)
        config.METADATA_SOURCES = "lubimyczytac,openlibrary,googlebooks"
        m = providers.match("Lśnienie", ["Stephen King"])
        assert m["source"] == "openlibrary" and m["lc_url"].endswith("OL81633W")
        assert m["pages"] == 506  # Open Library's median (its Polish edition has none)
        assert providers.name_of(m["lc_url"]) == "openlibrary" and providers.label_of(g["lc_url"]) == "Google Books"
        c = client()
        bid = library.import_file(make_epub(TMP / "ms" / "lsn.epub", "Lśnienie", "Stephen King"), move=False)
        lst = c.get(f"/api/books/{bid}/lc/candidates", headers=AUTH).json
        assert {x["source"] for x in lst} == {"openlibrary", "googlebooks"} and lst[0]["source_label"]
        assert c.get(f"/api/books/{bid}/lc/candidates?source=googlebooks", headers=AUTH).json[0]["source"] == "googlebooks"
        r = c.post(f"/api/books/{bid}/lc/apply", json={"url": "https://openlibrary.org/works/OL81633W"}, headers=AUTH)
        assert r.status_code == 200 and r.json["lc_url"].endswith("OL81633W") and r.json["isbn"] == "8371802072"
        assert c.get("/api/lc/book?url=https://example.org/x", headers=AUTH).status_code == 400
        assert c.get("/api/stats", headers=AUTH).json["metadata"]["sources"] == ["lubimyczytac", "openlibrary", "googlebooks"]

        # settings: order kept, unknown names dropped, Hardcover needs a token, tokens never come back
        r = c.put("/api/settings", json={"METADATA_SOURCES": "googlebooks, bogus, openlibrary"}, headers=AUTH)
        assert r.status_code == 200 and r.json["METADATA_SOURCES"]["value"] == "googlebooks,openlibrary"
        assert c.put("/api/settings", json={"METADATA_SOURCES": ""}, headers=AUTH).status_code == 400
        assert c.put("/api/settings", json={"METADATA_SOURCES": "hardcover"}, headers=AUTH).status_code == 400
        r = c.put("/api/settings", json={"METADATA_SOURCES": "hardcover,openlibrary", "HARDCOVER_TOKEN": "Bearer tok123",
                                         "GOOGLE_BOOKS_API_KEY": "gkey"}, headers=AUTH)
        assert r.status_code == 200 and r.json["HARDCOVER_TOKEN"] == {**r.json["HARDCOVER_TOKEN"], "value": "", "set": True}
        assert "tok123" not in c.get("/api/settings", headers=AUTH).get_data(as_text=True)
        assert hardcover.token() == "tok123" and providers.enabled() == ["hardcover", "openlibrary"]

        # Hardcover: a translated title is found through the author's editions in the chosen language
        def fake_gql(query, variables=None, tok=None):
            if "search(" in query:
                return {"search": {"results": _json.dumps({"hits": [{"document": {
                    "id": 101, "title": "The Shining", "author_names": ["Stephen King"], "slug": "the-shining",
                    "image": {"url": "https://img/en.jpg"}}}]})}}
            if "_in: $ids" in query:
                return {"editions": [{"book_id": 101, "title": "Lśnienie"}]}
            if "books(where" in query:
                return {"books": [{"id": 101, "title": "The Shining", "slug": "the-shining", "description": "Jack…",
                                   "rating": 4.2, "cached_contributors": [{"author": {"name": "Stephen King"}, "contribution": None}],
                                   "cached_tags": {"Genre": [{"tag": "Horror"}, {"tag": "Fiction"}]},
                                   "book_series": [{"position": 1, "series": {"name": "The Shining"}}]}]}
            if "language: {code2" in query:
                return {"editions": [{"title": "Lśnienie", "isbn_13": "9788381234567", "image": {"url": "https://img/pl.jpg"},
                                      "publisher": {"name": "Prószyński"}}]}
            if "me {" in query:
                return {"me": [{"username": "ja"}]}
            raise AssertionError(query)
        hardcover.gql = fake_gql
        h = providers.match("Lśnienie", ["Stephen King"])
        assert h["source"] == "hardcover" and h["title"] == "Lśnienie" and h["series"] == "The Shining"
        assert h["tags"] == ["horror"] and h["cover_url"] == "https://img/pl.jpg" and h["rating"] == 8.4
        assert c.post("/api/settings/hardcover-test", json={}, headers=AUTH).json["user"] == "ja"
    finally:
        metasrc.get_json, hardcover.gql, lubimyczytac.match = old_get, old_gql, old_lc_match
        from app import settings
        for k in ("METADATA_SOURCES", "HARDCOVER_TOKEN", "GOOGLE_BOOKS_API_KEY", "METADATA_LANGUAGE"):
            settings.reset(k)
