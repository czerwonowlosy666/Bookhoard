#!/bin/sh
# Start as root, make sure the mounted folders are writable, then drop to PUID:PGID.
set -e

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
UMASK="${UMASK:-002}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$DATA_DIR" "$LIBRARY_DIR" "$INGEST_DIR"
    chown -R "$PUID:$PGID" "$DATA_DIR"
    chown "$PUID:$PGID" "$LIBRARY_DIR" "$INGEST_DIR" 2>/dev/null || true
    # Library and ingest: give Bookhoard every file it can't use yet (e.g. a Calibre library or
    # Shelfmark downloads owned by another user). Only files with the wrong owner or missing
    # permissions are touched, so after the first start this takes seconds even for big libraries.
    # Set FIX_PERMISSIONS=false to leave your files alone.
    case "$(echo "${FIX_PERMISSIONS:-true}" | tr 'A-Z' 'a-z')" in
        false|0|no|off) ;;
        *)
            for d in "$LIBRARY_DIR" "$INGEST_DIR"; do
                echo "Bookhoard: checking permissions in $d"
                find "$d" \( ! -user "$PUID" -o ! -group "$PGID" \) -exec chown "$PUID:$PGID" {} + 2>/dev/null || true
                find "$d" -type d ! -perm -u=rwx -exec chmod u+rwx {} + 2>/dev/null || true
                find "$d" -type f ! -perm -u=rw -exec chmod u+rw {} + 2>/dev/null || true
            done
            ;;
    esac
    umask "$UMASK"
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi

umask "$UMASK"
exec "$@"
