<p align="center"><img src="docs/logo.png" alt="Bookhoard — your books, organized" width="420"></p>

# Bookhoard — a self-hosted book library

A small, single-container e-book server for a home server or NAS:

- **Gallery-style web UI**: light / true-black dark / auto theme. The home page has a *Recently added* row and a row per bookshelf. Book pages have a hero tinted with the cover's colours, a 3D cover, the series in reading order and *More by this author*. There's a grid or list view, search, sorting and drag-and-drop upload, and it works on phones.
- **Read in the browser**: *📖 Read* on a book page opens EPUB and KEPUB books in a built-in reader. It has a table of contents, previous/next chapter (or ← →), text size, and light, sepia and dark themes, and it remembers where you stopped. PDFs open in the browser's own viewer. Book content is shown with scripts blocked.
- **Authors**: a portrait grid (A–Z by surname or first name) and a page per author with portrait, bio and their books grouped by series. Profiles come from lubimyczytac.pl, either on first visit or for everyone via *Fetch portraits*.
- **Bookshelves**: your own named collections with an icon and colour (a book can sit on several). Each shelf page has a cover-collage header, and you can drag covers to reorder it or drag any book onto a shelf in the sidebar to add it. Add books from the book page, or select several (Shift/Ctrl-click or the ✓ on a cover) and use *Add to shelf*.
- **Consistent author names**: every author is stored as "First Last", whether a file says "Pilipiuk, Andrzej" or "Andrzej Pilipiuk", so the same person never shows up twice. A switch at the bottom of the sidebar (*First Last* / *Last, First*) sets how names are shown everywhere.
- **Sort by surname**: every book gets an author sort key ("Sapkowski, Andrzej"), worked out automatically, editable for names it gets wrong, and saved in the EPUB the way Calibre does (`opf:file-as`). Sort the library by *Author (surname)* or *Author (first name)*. The *Authors* page is an A–Z index you can switch between surname and first name. In KOReader, authors are listed as "Surname, First name", and there's an *All books by author* feed.
- **One book, several formats**: an EPUB and a KEPUB (or MOBI, PDF…) of the same book are one entry with a download button per format. KOReader also gets one link per format. Files are matched by title and authors when imported. Existing duplicates are merged automatically on startup, keeping the entry with the best metadata and combining shelves and tags. For leftovers whose metadata differs, select them and click **Merge**. `.kepub.epub` files are recognised as KEPUB.
- **Tags**: tag cloud in the sidebar, add/remove tags per book or in bulk, rename/merge/delete tags across the library. **⟳ Refresh tags from lubimyczytac.pl** (next to *Tags* in the sidebar, or *Refresh tags* for selected books) re-reads every book's tags in the background, either replacing yours or adding the missing ones. By default you review an old → new list and choose what to apply.
- **Metadata from several sources** – lubimyczytac.pl, Open Library, Google Books and Hardcover, chosen and ordered in Settings (see [Metadata sources](#metadata-sources)). With lubimyczytac: new books are matched automatically (title, authors, series and number, description, tags, rating, publisher, ISBN, pages, translator, cover). You can also match by hand, compare old and new values field by field, and pick which ones to apply.
- **Optional downloads** (off by default, see [Downloads](#downloads-optional)): Discover can search Anna's Archive / LibGen or your Shelfmark instance and download into the library.
- **Settings** (bottom of the menu):
  - Polish or English interface; light/dark/auto theme, 10 accent colours or your own, true-black or dim-grey dark mode, cover size, author name order.
  - Home page rows: show/hide and reorder *Continue reading*, *Recently added* and each shelf.
  - Reader: open in a new tab, theme, font, text size, line spacing, page width, justification.
  - Server settings that apply to everyone and override the container's variables: lubimyczytac auto-match and threshold, genre-only tags, extra genres, EPUB write-back, Discover defaults, ingest scan interval, a shelf for downloaded books, and KOReader/OPDS options (offer EPUB, KEPUB or both; books per page).
  - Backup: download a zip with the database, covers and author photos, and restore from it (the current state is saved to `/data/backups` first). E-book files are not included.
- **Cover editing**: on a book page, click **🖼 Cover** (or the 3D cover) to pick one of the lubimyczytac editions, upload or drop an image, paste an image URL, take the cover from the book file, or remove it. The library header has a *🖼 N without a cover* filter.
- **KOReader on your Kobo**: the whole library is an **OPDS catalog** (Recently added, Bookshelves, Authors, Series, Tags, Top rated, plus search), so you browse and download books from KOReader over Wi-Fi.
- Edited metadata is written back into EPUB files, so KOReader shows the same title, author and series.
- The library is kept as plain files on disk (`books/Author/Title/Title - Author.epub`) with SQLite next to them. Nothing is locked in.

## Quick start (Docker)

The image is published for `linux/amd64` and `linux/arm64` (Raspberry Pi 4/5, ARM NAS):
`ghcr.io/czerwonowlosy666/bookhoard` – tags `latest`, and versions like `1.0.0` / `1.0`.

```bash
mkdir bookhoard && cd bookhoard
curl -fsSLO https://raw.githubusercontent.com/czerwonowlosy666/Bookhoard/main/docker-compose.yml
curl -fsSL -o .env https://raw.githubusercontent.com/czerwonowlosy666/Bookhoard/main/.env.example
mkdir -p data books ingest    # create these first so they're owned by you, not root
docker compose up -d
```

or without compose:

```bash
docker run -d --name bookhoard -p 8080:8080 \
  -e PUID=1000 -e PGID=1000 \
  -v ./data:/data -v ./books:/books -v ./ingest:/ingest \
  --restart unless-stopped ghcr.io/czerwonowlosy666/bookhoard:latest
```

Open `http://<server-ip>:8080`. **On the first visit Bookhoard asks you to create the admin account** (unless you set
`APP_USER` / `APP_PASSWORD` in `.env`). Updating: `docker compose pull && docker compose up -d`.

Ways to add books:
1. Drag files onto the page, or use **Upload**.
2. Put files in `./ingest/`. They're imported within `SCAN_INTERVAL` seconds and moved into `./books/`.
3. Files you place directly under `./books/` are picked up when the container starts.
4. **Discover** → search → **Get**, if you turned [downloads](#downloads-optional) on.

Supported formats: epub, kepub, mobi, azw3, fb2, pdf, djvu, cbz, txt. EPUB and FB2 get full metadata and covers read from the file; other formats use the file name (`Author - Title.ext`) and then lubimyczytac.

## Unraid

1. **Add the template.** In the Unraid terminal:
   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-bookhoard.xml \
     https://raw.githubusercontent.com/czerwonowlosy666/Bookhoard/main/unraid/bookhoard.xml
   ```
   (or paste the contents of `unraid/install-template.sh` – it also creates the folders).
2. **Install.** **Docker → Add Container → Template → bookhoard**, check the three paths, **Apply**. Leave *Password*
   empty to create the admin account in the browser on the first visit.
3. **Updates.** Docker tab → **Check for updates** → **Apply update**. (`unraid/update.sh` does the same from the
   terminal, and can build from source with `--build`.)

Default paths:

| Container | Unraid | |
|---|---|---|
| `/data` | `/mnt/user/appdata/bookhoard` | database and covers |
| `/books` | `/mnt/user/books` | the library |
| `/ingest` | `/mnt/user/downloads/bookhoard-ingest` | drop folder. Keep it **outside** the library folder. |

The container starts as root, fixes ownership of these folders, then runs as `PUID:PGID`, which Unraid sets to `99:100` (nobody:users), so the files stay accessible over SMB.

After an update the open browser tab shows "Bookhoard was updated – click to reload"; asset URLs carry a version, so the browser never mixes old and new files.

## Metadata sources

Settings → *Downloads & metadata* → **Metadata sources**: tick the sources and order them with the arrows.

| Source | Account | Good at |
|---|---|---|
| **lubimyczytac.pl** | – | Polish books: Polish descriptions, cycles, genres, Polish covers |
| **Open Library** | – | worldwide, many languages; picks the edition in your language |
| **Google Books** | optional free API key | descriptions and covers (no series). Without a key Google's shared daily limit often runs out |
| **Hardcover** | API token (hardcover.app → Settings → API) | English metadata with series; 60 requests a minute, so slower |

A new book is looked up in the first source; if it isn't found (title *and* author must agree), in the next one.
With *Fill gaps* on, the next sources are also asked for fields the first one left empty (description, cover, ISBN,
pages, genres…). *Language of editions and genres* picks which edition Open Library, Google Books and Hardcover use
(so a Polish library gets the Polish title, cover and ISBN) and the language of genre tags: Polish = lubimyczytac's
genres, any other language = English genre names. The **✦ Match** dialog searches all chosen sources at once, with a
filter per source. Missing volumes in series and an author's missing books come from lubimyczytac only.

## Security

- **First run**: with no password configured, every page leads to a setup screen that creates the admin account
  (password ≥ 8 characters). Do this right after installing – until then, whoever opens the page first gets to set it.
- **Failed logins**: 10 wrong passwords for one user name from one IP address lock that pair out for 15 minutes
  (web login, OPDS and KOReader sync alike).
- **HTTPS**: outside your home network, put Bookhoard behind Tailscale/WireGuard or a reverse proxy with HTTPS (Caddy,
  Traefik, Nginx Proxy Manager). OPDS readers send the password with every request, so never expose plain `http://`
  to the internet.
- **KOReader sync** has to accept the MD5 of the password (that's KOReader's protocol), so Bookhoard stores it next to
  the proper password hash. Give KOReader users a password they don't use anywhere else.
- `OPEN_ACCESS=true` turns login off entirely (everyone is the admin) – only for setups behind your own auth proxy.

## Connect KOReader on the Kobo

1. On the Kobo, open KOReader → 🔍 **Search** menu → **OPDS catalog**.
2. Tap **＋** and add a catalog:
   - **URL**: `http://<server-ip>:8080/opds/` (use your server's LAN IP, not `localhost`)
   - **Username / password**: the same ones you use for the web UI
3. Open the catalog, browse or search, and tap a book to download it. You can set where downloads are saved in the catalog's menu.

The *Connect KOReader* button in the sidebar shows the exact URL for your server.

To reach the library away from home, see [Security](#security). KOReader works with HTTPS OPDS URLs.

### Reading progress sync (KOReader)

Bookhoard is also a KOReader progress-sync server:

1. In KOReader, open a book → ⚙ (tools) → **Progress sync** → **Custom sync server** → `http://<server-ip>:8080/kosync`.
2. **Login** with your Bookhoard user name and password, and turn on **Auto sync**.

KOReader then sends your position when you close a book or the Kobo sleeps. Several devices stay in step, and Bookhoard shows the progress in *Continue reading*, on the book page (✓ finished at 99 %) and on the **Statistics** page: books finished per year, a reading goal, estimated pages and reading time per month, days with reading and the current streak. Books are recognised by KOReader's file fingerprint, so they must have been downloaded from Bookhoard (OPDS). The web reader reports its position too.

**Year in review**: Statistics → ✨ *Year in review* – books finished (with covers), pages, hours, best streak, author of the year, favourite genres, longest and fastest read. *Save as image* makes a 1080×1920 picture (phone "story" size); on phones *Share* sends it straight to an app.

## On your phone (installable app)

Bookhoard is a PWA: on the iPhone tap Share → *Add to Home Screen*, on Android Chrome ⋮ → *Install app*. It then opens full screen with its own icon, a tab bar at the bottom and a phone-friendly reader (swipe sideways for the next/previous chapter, tap the middle for full screen). Covers and the app files are cached, and an offline page shows when the server can't be reached. The service worker needs HTTPS (e.g. Tailscale or a reverse proxy); over plain `http://` it can still be added to the home screen.

## Users

Settings → **Users** (admins): add people with their own password. Each user has their own shelves, reading progress, statistics and KOReader sync; the library itself is shared. Only admins can edit, delete, import or download into the library and change settings. With users set up the web UI has a login page (sessions last 90 days); OPDS and scripts keep using HTTP Basic auth with the same user name and password. `APP_USER` / `APP_PASSWORD` from the template is always the first admin and keeps working.

## Your own status, stars and notes

Every user has their own **status** (want to read / reading / read), **star rating** (half stars) and a private
**note** for each book – on the book page. Without a status set, it follows reading progress (started → reading,
finished → read); starting a “want to read” book moves it to reading. Choosing *Read* on the book page also marks
it finished for the statistics; setting the status for a selection of books doesn't.

Filter any list by status, “★★★ or more” / not rated and “with a note” (the bar under the title, also on shelves),
sort by *My rating*, or use *My books* in the sidebar.

## KEPUB, duplicates

- **KEPUB**: every newly imported EPUB gets a Kobo-format copy (`.kepub.epub`, made by [kepubify](https://pgaskin.net/kepubify/), included in the image) next to it – setting *Make a KEPUB for new EPUBs* (`AUTO_KEPUB`). For books already in the library: select them (☑ Select all) → **Make KEPUB**.
- **Duplicates**: Settings → Tools → **Find duplicates** lists books that are probably the same (same file, same ISBN, or same title and author in a different spelling) – merge them into one entry or mark them as different books.

## Configuration (`.env`)

| Variable | Default | What it does |
|---|---|---|
| `APP_USER`, `APP_PASSWORD` | `admin`, *(empty)* | The first admin's login (web UI, OPDS, KOReader sync). Empty password: the first visit asks you to create the admin account. More users: Settings → Users. |
| `OPEN_ACCESS` | `false` | `true` = no login at all, everyone is the admin. Only behind your own auth proxy. |
| `DOWNLOADS_ENABLED` | `false` | Anna's Archive / LibGen / Shelfmark downloads in Discover (also a switch in Settings). |
| `AUTO_KEPUB` | `true` | Make a KEPUB copy of every newly imported EPUB (kepubify). |
| `APP_NAME` | `Bookhoard` | Name shown in the UI and in KOReader. |
| `PUID`, `PGID` | `1000` | User/group that owns files in `./books`. |
| `SCAN_INTERVAL` | `30` | Seconds between ingest-folder scans. |
| `FIX_PERMISSIONS` | `true` | On start, give `PUID:PGID` ownership of library/ingest files it can't read or move (e.g. a library copied from Calibre, Shelfmark downloads). Only wrong-owner files are touched. |
| `METADATA_SOURCES` | `lubimyczytac,openlibrary` | Metadata sources in priority order: `lubimyczytac`, `openlibrary`, `googlebooks`, `hardcover`. |
| `METADATA_FILL_GAPS` | `true` | Ask the next sources for fields the first one lacks. |
| `METADATA_LANGUAGE` | `pl` | Preferred edition language; `pl` = lubimyczytac genre tags, others = English genre names. |
| `GOOGLE_BOOKS_API_KEY`, `HARDCOVER_TOKEN` | – | Optional Google key; Hardcover token (needed for Hardcover). Both write-only in Settings. |
| `LC_AUTO_METADATA` | `true` | Match new imports automatically (with the sources above). |
| `LC_MIN_SCORE` | `0.72` | How confident (0–1) an automatic match must be. Anything below is marked *no match* so you can match it by hand. |
| `LC_REQUEST_DELAY` | `1.0` | Pause between lubimyczytac requests, in seconds. |
| `LC_TAG_SOURCE` | `categories` | Which lubimyczytac labels become tags: `categories` takes only the genres ("fantasy, science fiction" becomes two tags), `all` also takes readers' free-form tags. |
| `GENRE_TAGS_ONLY` | `true` | Keep only genre tags (the list is in `app/genres.py`) from lubimyczytac and from files' own metadata. Tags you type yourself are always kept. The tags window (✎) can remove existing non-genre tags. |
| `EXTRA_GENRES` | *(empty)* | Extra tags to treat as genres, comma-separated. |
| `WRITE_EPUB_METADATA` | `true` | Embed edited metadata into EPUB files. |
| `AA_BASE_URLS` | `https://annas-archive.gl` | Anna's Archive mirrors, comma-separated, tried in order. **The domains change often** (.org, .se and .li are all gone), so check the current ones on Anna's Archive's Wikipedia page. |
| `AA_API_KEY` | *(empty)* | Your member key, for the fast-download API. **Strongly recommended.** Without it, downloads go through LibGen mirrors only. |
| `AA_DEFAULT_LANG`, `AA_DEFAULT_EXT` | `pl`, `epub` | Default filters on the Discover page. |
| `LIBGEN_BASE_URLS` | `https://libgen.gl,https://libgen.vg,https://libgen.la,https://libgen.bz` | LibGen mirrors for search and downloads (by MD5). |
| `SEARCH_SOURCE` | `auto` | Where Discover searches: `auto` (Anna's Archive, falling back to LibGen when it's unreachable), `libgen` or `annas`. You can also switch per search on the Discover page. |
| `OUTBOUND_PROXY` | *(empty)* | Send all scraping and downloads through a proxy, e.g. a gluetun VPN container: `http://gluetun:8888`. |


## Downloads (optional)

Bookhoard can search **Anna's Archive** and **LibGen** (or your own **Shelfmark** instance) from the *Discover* page and
download books straight into the library. This is **off by default**: turn it on in Settings → *Downloads & metadata*
(admins only) or with `DOWNLOADS_ENABLED=true`. While it's off, the Discover and Downloads pages are hidden, the
endpoints refuse requests, and missing books on author/series pages link to lubimyczytac instead.
Installs that already used downloads before this switch existed keep them on.

Downloading books you don't have the rights to may be illegal where you live – that's your responsibility.

With downloads on: search on *Discover* and click **Get**, or paste a book link or MD5 into *Add by link*. Books are
downloaded in the background, imported and matched.

#[Shelfmark](https://github.com/calibrain/shelfmark) is a separate book search and download app. When `SHELFMARK_URL` is set, Bookhoard's **Discover** page searches through Shelfmark's API, and **Get** asks Shelfmark to download the book. Shelfmark saves it into Bookhoard's ingest folder, and it is imported and matched from there.

1. Install Shelfmark (Unraid: *Apps* → search “shelfmark”).
2. Map Shelfmark's **`/books`** volume to the **same host folder** as Bookhoard's **Ingest folder**, e.g. `/mnt/user/downloads/bookhoard-ingest`.
3. Run Shelfmark as the same user as Bookhoard (on Unraid `PUID=99`, `PGID=100`), so Bookhoard can move the files.
4. In Bookhoard set `SHELFMARK_URL` (e.g. `http://192.168.1.10:8084`, the address Bookhoard can reach, not `localhost`).
5. If Shelfmark has a login, give Bookhoard either `SHELFMARK_USER` + `SHELFMARK_PASSWORD` (an admin account, or one allowed to download), or an API key: set `SHELFMARK_API_KEY` to the same long random string in both containers (e.g. `openssl rand -hex 32`). The key needs an admin user to exist in Shelfmark.

Already installed Bookhoard on Unraid? `unraid/add-shelfmark-fields.sh` adds the Shelfmark fields to your existing template without touching your other settings.

Discover searches Shelfmark's **Direct Download** source by default. If more directly searchable sources are enabled in Shelfmark, a source picker appears. The Downloads page shows Shelfmark's queue with progress, retry and cancel. Search mirrors, bot checks and source settings are all handled in Shelfmark.

Ingest details: sidecar files (covers, `.opf`) and half-written downloads are ignored, emptied subfolders are removed, and files that fail to import go to `_failed/`.

### How downloads work

1. If `AA_API_KEY` is set, the member **fast download API** gives a direct link.
2. Otherwise it tries **LibGen** mirrors by the same MD5 (`ads.php` → `get.php`).
3. As a last resort it follows external mirror links from the book's Anna's Archive page.

Anna's Archive "slow download" partner servers use browser checks and waiting rooms, so they aren't automated. Failed downloads show the reason on the *Downloads* page and can be retried.

## Notes and limits

- **Scrapers break when sites change.** lubimyczytac.pl has no API, and Anna's Archive changes its markup and domains from time to time. Both parsers rely on stable hooks where possible (meta tags, JSON-LD, `/ksiazka/` and `/md5/` URLs), but if search results suddenly come back empty, the HTML has probably changed. The parsing lives in `app/lubimyczytac.py` and `app/annas.py`, and `tests/fixtures/` holds sample pages for testing.
- lubimyczytac.pl's terms restrict automated extraction. Keep the request delay on and use this for your own library only.
- Downloading copyrighted books you don't have rights to may be illegal where you live. That's your call.
- Run **one** gunicorn worker (as in the Dockerfile). The ingest watcher and download queue run as threads inside it.

## Development (build it yourself)

```bash
docker build -t bookhoard:latest .   # or: docker compose build (uncomment "build: ." in docker-compose.yml)
pip install -r requirements.txt pytest
python -m pytest tests          # offline tests: EPUB read/write, import, shelves, tags, OPDS, both parsers
DATA_DIR=./data LIBRARY_DIR=./books INGEST_DIR=./ingest python wsgi.py   # dev server on :8080
```

Layout:

```
app/
  main.py          Flask app, auth, JSON API
  opds.py          OPDS 1.2 catalog for KOReader
  library.py       import, ingest watcher, metadata apply + EPUB write-back
  ebookmeta.py     EPUB/FB2 metadata and cover read/write
  lubimyczytac.py  lubimyczytac.pl search + book page parser
  annas.py         Anna's Archive search, download resolution, queue worker
  db.py            SQLite (books, shelves, downloads)
  static/          the web UI (plain HTML/CSS/JS, no build step)
```

Publishing: every push to `main` runs the tests, then builds the multi-arch image as `latest`. A tag `vX.Y.Z` also
publishes `X.Y.Z` and `X.Y`. The first time, make the package public: GitHub → your profile → *Packages* →
`bookhoard` → *Package settings* → *Change visibility* → Public.

## License

[MIT](LICENSE). lubimyczytac.pl, Anna's Archive, LibGen, Shelfmark and KOReader are separate projects and are not
affiliated with Bookhoard.
