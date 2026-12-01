#!/bin/bash
# Writes the Bookhoard template into Unraid and creates its folders. Paste into the Unraid terminal.
mkdir -p /boot/config/plugins/dockerMan/templates-user /mnt/user/appdata/bookhoard /mnt/user/books /mnt/user/downloads/bookhoard-ingest
chown nobody:users /mnt/user/appdata/bookhoard /mnt/user/books /mnt/user/downloads/bookhoard-ingest
cat > /boot/config/plugins/dockerMan/templates-user/my-bookhoard.xml <<'BOOKHOARD_EOF'
<?xml version="1.0"?>
<Container version="2">
  <Name>bookhoard</Name>
  <Repository>ghcr.io/czerwonowlosy666/bookhoard:latest</Repository>
  <Registry>https://github.com/users/czerwonowlosy666/packages/container/package/bookhoard</Registry>
  <Network>bridge</Network>
  <MyIP/>
  <Shell>sh</Shell>
  <Privileged>false</Privileged>
  <Support>https://github.com/czerwonowlosy666/Bookhoard/issues</Support>
  <Project>https://github.com/czerwonowlosy666/Bookhoard</Project>
  <Overview>Bookhoard – a self-hosted e-book library with a pleasant web UI (light/dark theme, bookshelves, tags, your own ratings and notes, reading statistics). Serves the library as an OPDS catalog for KOReader (Kobo, PocketBook, Kindle, Android) and is a KOReader progress-sync server, makes KEPUB copies for Kobo, and fetches Polish metadata and covers from lubimyczytac.pl.[br][br]
[b]After install:[/b] open the WebUI. If you left the password empty, the first visit asks you to create the admin account. In KOReader add the OPDS catalog http://[UNRAID-IP]:8080/opds/ with the same login.[br]
Drop files into the Ingest folder (e.g. over SMB) to import them automatically. Optional downloads (Anna&apos;s Archive, LibGen, Shelfmark) are off until you turn them on in Settings.</Overview>
  <Category>MediaApp:Books Productivity:</Category>
  <WebUI>http://[IP]:[PORT:8080]/</WebUI>
  <TemplateURL>https://raw.githubusercontent.com/czerwonowlosy666/Bookhoard/main/unraid/bookhoard.xml</TemplateURL>
  <Icon>https://raw.githubusercontent.com/czerwonowlosy666/Bookhoard/main/unraid/bookhoard.png</Icon>
  <ExtraParams/>
  <PostArgs/>
  <CPUset/>
  <DonateText/>
  <DonateLink/>
  <Requires/>

  <!-- ports -->
  <Config Name="WebUI / OPDS port" Target="8080" Default="8080" Mode="tcp" Description="Web interface and the KOReader OPDS catalog (/opds/)." Type="Port" Display="always" Required="true" Mask="false">8080</Config>

  <!-- paths -->
  <Config Name="Appdata" Target="/data" Default="/mnt/user/appdata/bookhoard" Mode="rw" Description="Database and cover cache." Type="Path" Display="always" Required="true" Mask="false">/mnt/user/appdata/bookhoard</Config>
  <Config Name="Library" Target="/books" Default="/mnt/user/books" Mode="rw" Description="Your book library. Books are stored as Author/Title/Title - Author.epub. Existing files here are imported on start." Type="Path" Display="always" Required="true" Mask="false">/mnt/user/books</Config>
  <Config Name="Ingest folder" Target="/ingest" Default="/mnt/user/downloads/bookhoard-ingest" Mode="rw" Description="Drop e-book files here to import them; they are moved into the Library. Must NOT be inside the Library folder." Type="Path" Display="always" Required="true" Mask="false">/mnt/user/downloads/bookhoard-ingest</Config>

  <!-- login -->
  <Config Name="Username" Target="APP_USER" Default="admin" Mode="" Description="First admin account for the web UI, the OPDS catalog and KOReader sync." Type="Variable" Display="always" Required="true" Mask="false">admin</Config>
  <Config Name="Password" Target="APP_PASSWORD" Default="" Mode="" Description="Password of that account. Leave it empty to create the admin account on the first visit in a browser instead." Type="Variable" Display="always" Required="false" Mask="true"></Config>

  <Config Name="No login (open access)" Target="OPEN_ACCESS" Default="false" Mode="" Description="true = no login at all, everyone is the admin. Only behind your own authentication proxy." Type="Variable" Display="advanced" Required="false" Mask="false">false</Config>

  <!-- downloads: off until turned on -->
  <Config Name="Enable downloads" Target="DOWNLOADS_ENABLED" Default="false" Mode="" Description="true = admins can search Anna&apos;s Archive / LibGen / Shelfmark in Discover and download books into the library (can also be switched in Settings). You are responsible for only downloading books you are allowed to." Type="Variable" Display="always" Required="false" Mask="false">false</Config>

  <!-- Anna's Archive -->
  <Config Name="Anna's Archive secret key" Target="AA_API_KEY" Default="" Mode="" Description="Your membership secret key from the Anna's Archive account page (the /account page on the current Anna&apos;s Archive domain). Enables fast, reliable downloads; without it only LibGen mirrors are used." Type="Variable" Display="advanced" Required="false" Mask="true"></Config>
  <Config Name="Anna's Archive mirrors" Target="AA_BASE_URLS" Default="https://annas-archive.gl" Mode="" Description="Comma-separated mirror URLs, tried in order. Domains change often – check the current ones on the Anna&apos;s Archive Wikipedia page." Type="Variable" Display="advanced" Required="false" Mask="false">https://annas-archive.gl</Config>
  <Config Name="Default search language" Target="AA_DEFAULT_LANG" Default="pl" Mode="" Description="Default language filter on the Discover page (pl, en, de, ... or empty for any)." Type="Variable" Display="advanced" Required="false" Mask="false">pl</Config>
  <Config Name="Default search format" Target="AA_DEFAULT_EXT" Default="epub" Mode="" Description="Default format filter on the Discover page (epub, mobi, azw3, fb2, pdf or empty)." Type="Variable" Display="advanced" Required="false" Mask="false">epub</Config>
  <Config Name="Shelfmark URL" Target="SHELFMARK_URL" Default="" Mode="" Description="Address of your Shelfmark container (e.g. http://192.168.1.10:8084). When set, the Discover page searches and downloads through Shelfmark. Set Shelfmark&apos;s /books folder to the same host path as Bookhoard&apos;s Ingest folder." Type="Variable" Display="advanced" Required="false" Mask="false"></Config>
  <Config Name="Shelfmark API key" Target="SHELFMARK_API_KEY" Default="" Mode="" Description="Optional instead of user and password: the same value as SHELFMARK_API_KEY in the Shelfmark container. Shelfmark needs at least one admin user for the key to work." Type="Variable" Display="advanced" Required="false" Mask="true"></Config>
  <Config Name="Shelfmark user" Target="SHELFMARK_USER" Default="" Mode="" Description="Shelfmark login (user name). Used when no Shelfmark API key is set. Use an admin account, or one that is allowed to download." Type="Variable" Display="advanced" Required="false" Mask="false"></Config>
  <Config Name="Shelfmark password" Target="SHELFMARK_PASSWORD" Default="" Mode="" Description="Password for the Shelfmark user above." Type="Variable" Display="advanced" Required="false" Mask="true"></Config>
  <Config Name="Search source" Target="SEARCH_SOURCE" Default="libgen" Mode="" Description="Where Discover searches by default: auto (Anna&apos;s Archive, falling back to LibGen), libgen, or annas." Type="Variable" Display="advanced" Required="false" Mask="false">libgen</Config>
  <Config Name="LibGen mirrors" Target="LIBGEN_BASE_URLS" Default="https://libgen.gl,https://libgen.vg,https://libgen.la,https://libgen.bz" Mode="" Description="LibGen mirrors for search and downloads (matched by MD5), comma-separated, tried in order." Type="Variable" Display="advanced" Required="false" Mask="false">https://libgen.gl,https://libgen.vg,https://libgen.la,https://libgen.bz</Config>
  <Config Name="Outbound proxy" Target="OUTBOUND_PROXY" Default="" Mode="" Description="Optional HTTP proxy for all scraping and downloads, e.g. a gluetun/VPN container: http://192.168.1.10:8888" Type="Variable" Display="advanced" Required="false" Mask="false"></Config>

  <!-- metadata sources -->
  <Config Name="Metadata sources" Target="METADATA_SOURCES" Default="lubimyczytac,openlibrary" Mode="" Description="Where book metadata comes from, in order: lubimyczytac, openlibrary, googlebooks, hardcover (comma-separated). The first source that finds a book wins. Also in Settings." Type="Variable" Display="always" Required="false" Mask="false">lubimyczytac,openlibrary</Config>
  <Config Name="Metadata language" Target="METADATA_LANGUAGE" Default="pl" Mode="" Description="Preferred edition language (pl, en, de, fr, es, it, cs…). pl = genre tags as on lubimyczytac, other languages = English genre names." Type="Variable" Display="always" Required="false" Mask="false">pl</Config>
  <Config Name="Fill gaps from other sources" Target="METADATA_FILL_GAPS" Default="true" Mode="" Description="Ask the next sources for fields the first one lacks (description, cover, ISBN, pages…)." Type="Variable" Display="advanced" Required="false" Mask="false">true</Config>
  <Config Name="Google Books API key" Target="GOOGLE_BOOKS_API_KEY" Default="" Mode="" Description="Optional free key (Google Cloud console → Books API). Without it Google&apos;s shared daily limit often runs out." Type="Variable" Display="advanced" Required="false" Mask="true"></Config>
  <Config Name="Hardcover API token" Target="HARDCOVER_TOKEN" Default="" Mode="" Description="Needed to use Hardcover as a metadata source (hardcover.app → Settings → API)." Type="Variable" Display="advanced" Required="false" Mask="true"></Config>

  <!-- lubimyczytac -->
  <Config Name="Auto-match on lubimyczytac.pl" Target="LC_AUTO_METADATA" Default="true" Mode="" Description="Fetch metadata and covers from lubimyczytac.pl for newly imported books (true/false)." Type="Variable" Display="always" Required="false" Mask="false">true</Config>
  <Config Name="Tags from lubimyczytac" Target="LC_TAG_SOURCE" Default="categories" Mode="" Description="categories = only genres (fantasy, science fiction, literatura piękna…); all = genres plus readers&apos; free-form tags." Type="Variable" Display="always" Required="false" Mask="false">categories</Config>
  <Config Name="Genre tags only" Target="GENRE_TAGS_ONLY" Default="true" Mode="" Description="Keep only genre tags (fantasy, kryminał, literatura piękna…) from lubimyczytac and from the files&apos; own metadata. Tags you type yourself are always kept." Type="Variable" Display="always" Required="false" Mask="false">true</Config>
  <Config Name="Extra genres" Target="EXTRA_GENRES" Default="" Mode="" Description="Additional tags to treat as genres, comma-separated (e.g. cyberpunk, post-apo)." Type="Variable" Display="advanced" Required="false" Mask="false"></Config>
  <Config Name="Auto-match threshold" Target="LC_MIN_SCORE" Default="0.72" Mode="" Description="How confident (0-1) an automatic match must be before it is applied." Type="Variable" Display="advanced" Required="false" Mask="false">0.72</Config>
  <Config Name="lubimyczytac request delay" Target="LC_REQUEST_DELAY" Default="1.0" Mode="" Description="Seconds between requests to lubimyczytac.pl." Type="Variable" Display="advanced" Required="false" Mask="false">1.0</Config>
  <Config Name="Write metadata into EPUBs" Target="WRITE_EPUB_METADATA" Default="false" Mode="" Description="Also change the EPUB/KEPUB files themselves when metadata is edited or matched (true/false). Off by default: Bookhoard keeps metadata in its own database and your files stay untouched." Type="Variable" Display="advanced" Required="false" Mask="false">false</Config>

  <!-- general -->
  <Config Name="App name" Target="APP_NAME" Default="Bookhoard" Mode="" Description="Name shown in the UI and in KOReader." Type="Variable" Display="advanced" Required="false" Mask="false">Bookhoard</Config>
  <Config Name="Ingest scan interval" Target="SCAN_INTERVAL" Default="30" Mode="" Description="Seconds between scans of the Ingest folder." Type="Variable" Display="advanced" Required="false" Mask="false">30</Config>
  <Config Name="PUID" Target="PUID" Default="99" Mode="" Description="User ID that owns the files (Unraid: 99 = nobody)." Type="Variable" Display="advanced" Required="true" Mask="false">99</Config>
  <Config Name="PGID" Target="PGID" Default="100" Mode="" Description="Group ID that owns the files (Unraid: 100 = users)." Type="Variable" Display="advanced" Required="true" Mask="false">100</Config>
  <Config Name="Fix file permissions on start" Target="FIX_PERMISSIONS" Default="true" Mode="" Description="On start, give Bookhoard (PUID/PGID) ownership of library and ingest files it can't read or move – e.g. a library copied from Calibre or files written by Shelfmark. Only files with the wrong owner are touched. Set to false to leave your files alone." Type="Variable" Display="advanced" Required="false" Mask="false">true</Config>
  <Config Name="UMASK" Target="UMASK" Default="002" Mode="" Description="File permission mask for new files." Type="Variable" Display="advanced" Required="false" Mask="false">002</Config>
  <Config Name="Log level" Target="LOG_LEVEL" Default="INFO" Mode="" Description="DEBUG, INFO, WARNING or ERROR." Type="Variable" Display="advanced" Required="false" Mask="false">INFO</Config>
</Container>
BOOKHOARD_EOF
echo "Template installed: Docker -> Add Container -> Template -> bookhoard"
