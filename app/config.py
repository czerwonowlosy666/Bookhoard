"""Runtime configuration, read from environment variables."""
import os
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


class Config:
    APP_NAME = os.environ.get("APP_NAME", "Bookhoard")

    DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
    LIBRARY_DIR = Path(os.environ.get("LIBRARY_DIR", "/books"))
    INGEST_DIR = Path(os.environ.get("INGEST_DIR", "/ingest"))

    # First admin. Leave APP_PASSWORD empty and the first visit asks you to create the admin account.
    APP_USER = os.environ.get("APP_USER", "admin")
    APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
    # true = no login at all, everyone is the admin (only behind your own auth proxy / trusted LAN!)
    OPEN_ACCESS = _bool("OPEN_ACCESS", False)
    # downloading from Anna's Archive / LibGen / Shelfmark – off until you turn it on (Settings)
    DOWNLOADS_ENABLED = _bool("DOWNLOADS_ENABLED", False)

    SCAN_INTERVAL = int(os.environ.get("SCAN_INTERVAL", "30"))
    ALLOWED_FORMATS = _list("ALLOWED_FORMATS", "epub,kepub,mobi,azw3,fb2,pdf,djvu,cbz,txt")

    # book metadata: sources in order (the first that finds the book wins, later ones fill gaps)
    METADATA_SOURCES = os.environ.get("METADATA_SOURCES", "lubimyczytac,openlibrary").strip().lower()
    METADATA_FILL_GAPS = _bool("METADATA_FILL_GAPS", True)
    # preferred edition language (pl = Polish editions + lubimyczytac genre tags; others = English genre tags)
    METADATA_LANGUAGE = os.environ.get("METADATA_LANGUAGE", "pl").strip().lower()
    GOOGLE_BOOKS_API_KEY = os.environ.get("GOOGLE_BOOKS_API_KEY", "").strip()  # optional, more requests per day
    HARDCOVER_TOKEN = os.environ.get("HARDCOVER_TOKEN", "").strip()  # hardcover.app → Settings → API

    # lubimyczytac.pl
    LC_AUTO_METADATA = _bool("LC_AUTO_METADATA", True)  # match new imports automatically
    LC_MIN_SCORE = float(os.environ.get("LC_MIN_SCORE", "0.72"))  # auto-apply threshold
    LC_REQUEST_DELAY = float(os.environ.get("LC_REQUEST_DELAY", "1.0"))  # politeness delay (s)
    WRITE_EPUB_METADATA = _bool("WRITE_EPUB_METADATA", False)
    # also put a changed cover into the EPUB/KEPUB files (so the e-reader shows it)
    WRITE_COVER_TO_FILES = _bool("WRITE_COVER_TO_FILES", False)
    # when lubimyczytac brings a cover, also try Google Books / Open Library (same ISBN) and keep the sharpest
    HIRES_COVERS = _bool("HIRES_COVERS", True)
    # look up author portraits/bios in the background (lubimyczytac, then Wikidata/Wikimedia Commons, Open Library)
    AUTO_AUTHOR_PHOTOS = _bool("AUTO_AUTHOR_PHOTOS", True)
    AUTO_KEPUB = _bool("AUTO_KEPUB", True)  # make a KEPUB (Kobo format) for every newly imported EPUB
    KEPUBIFY = os.environ.get("KEPUBIFY", "kepubify")
    # series pages list the volumes you don't have yet (from the cycle page on lubimyczytac)
    SHOW_MISSING_VOLUMES = _bool("SHOW_MISSING_VOLUMES", True)
    # author pages list the author's books you don't have yet (from lubimyczytac's search)
    SHOW_MISSING_AUTHOR_BOOKS = _bool("SHOW_MISSING_AUTHOR_BOOKS", True)
    MISSING_POLISH_ONLY = _bool("MISSING_POLISH_ONLY", True)  # skip English/other-language editions
    # which lubimyczytac labels become tags: "categories" (genres only) or "all" (genres + reader tags)
    LC_TAG_SOURCE = os.environ.get("LC_TAG_SOURCE", "categories").lower()
    # keep only genre tags (see app/genres.py) from lubimyczytac and from files' own metadata
    GENRE_TAGS_ONLY = _bool("GENRE_TAGS_ONLY", True)
    EXTRA_GENRES = os.environ.get("EXTRA_GENRES", "")  # more tags to treat as genres
    # tags never taken from lubimyczytac or the files' own metadata (comma-separated)
    BLOCKED_TAGS = os.environ.get("BLOCKED_TAGS", "")
    TAG_CAPITALIZE = _bool("TAG_CAPITALIZE", False)  # new tags start with a capital letter

    # Anna's Archive
    AA_BASE_URLS = _list("AA_BASE_URLS", "https://annas-archive.gl")
    AA_API_KEY = os.environ.get("AA_API_KEY", "")  # member key → fast download API
    AA_DEFAULT_LANG = os.environ.get("AA_DEFAULT_LANG", "pl")
    AA_DEFAULT_EXT = os.environ.get("AA_DEFAULT_EXT", "epub")
    LIBGEN_BASE_URLS = _list("LIBGEN_BASE_URLS", "https://libgen.gl,https://libgen.vg,https://libgen.la,https://libgen.bz")
    SEARCH_SOURCE = os.environ.get("SEARCH_SOURCE", "libgen").lower()  # auto | libgen | annas
    # Shelfmark (separate container) – its download folder points at our ingest folder
    SHELFMARK_URL = os.environ.get("SHELFMARK_URL", "").strip().rstrip("/")
    SHELFMARK_API_KEY = os.environ.get("SHELFMARK_API_KEY", "").strip()
    SHELFMARK_USER = os.environ.get("SHELFMARK_USER", "").strip()
    SHELFMARK_PASSWORD = os.environ.get("SHELFMARK_PASSWORD", "")
    DOWNLOAD_TIMEOUT = int(os.environ.get("DOWNLOAD_TIMEOUT", "120"))
    # shelf id that downloaded books (built-in downloader, Shelfmark/ingest folder) are added to; 0 = none
    DOWNLOAD_SHELF = int(os.environ.get("DOWNLOAD_SHELF", "0") or 0)

    # OPDS (KOReader): which formats to offer when a book has both EPUB and KEPUB, and page size
    OPDS_FORMAT = os.environ.get("OPDS_FORMAT", "both").lower()  # both | kepub | epub
    OPDS_PAGE_SIZE = int(os.environ.get("OPDS_PAGE_SIZE", "50"))

    USER_AGENT = os.environ.get(
        "USER_AGENT",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0 Safari/537.36",
    )
    HTTP_PROXY = os.environ.get("OUTBOUND_PROXY", "")  # optional, e.g. http://gluetun:8888

    @property
    def DB_PATH(self) -> Path:
        return self.DATA_DIR / "bookhoard.db"

    @property
    def COVERS_DIR(self) -> Path:
        return self.DATA_DIR / "covers"

    def ensure_dirs(self) -> None:
        for d in (self.DATA_DIR, self.LIBRARY_DIR, self.INGEST_DIR, self.COVERS_DIR):
            d.mkdir(parents=True, exist_ok=True)


config = Config()
