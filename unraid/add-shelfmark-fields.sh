#!/bin/bash
# Adds the Shelfmark fields to your EXISTING Bookhoard template in Unraid.
# All your current settings stay as they are; a backup is saved next to the template.
DIR=/boot/config/plugins/dockerMan/templates-user
T=$(find "$DIR" -maxdepth 1 -iname 'my-bookhoard.xml' | head -n1)
if [ -z "$T" ]; then echo "Bookhoard template not found in $DIR"; exit 1; fi
cp "$T" "$T.bak-$(date +%Y%m%d-%H%M%S)"
add() {
  if grep -q "Target=\"$1\"" "$T"; then echo "= $1 already in the template"
  else awk -v line="$2" '/<\/Container>/{print line} {print}' "$T" > "$T.tmp" && mv "$T.tmp" "$T" && echo "+ $1 added"; fi
}
add SHELFMARK_URL '<Config Name="Shelfmark URL" Target="SHELFMARK_URL" Default="" Mode="" Description="Address of your Shelfmark container (e.g. http://192.168.1.10:8084). When set, the Discover page searches and downloads through Shelfmark. Set Shelfmark&apos;s /books folder to the same host path as Bookhoard&apos;s Ingest folder." Type="Variable" Display="always" Required="false" Mask="false"></Config>'
add SHELFMARK_API_KEY '<Config Name="Shelfmark API key" Target="SHELFMARK_API_KEY" Default="" Mode="" Description="Optional instead of user and password: the same value as SHELFMARK_API_KEY in the Shelfmark container. Shelfmark needs at least one admin user for the key to work." Type="Variable" Display="always" Required="false" Mask="true"></Config>'
add SHELFMARK_USER '<Config Name="Shelfmark user" Target="SHELFMARK_USER" Default="" Mode="" Description="Shelfmark login (user name). Used when no Shelfmark API key is set. Use an admin account, or one that is allowed to download." Type="Variable" Display="always" Required="false" Mask="false"></Config>'
add SHELFMARK_PASSWORD '<Config Name="Shelfmark password" Target="SHELFMARK_PASSWORD" Default="" Mode="" Description="Password for the Shelfmark user above." Type="Variable" Display="always" Required="false" Mask="true"></Config>'
echo "Done. Open Docker -> Bookhoard -> Edit, fill in the Shelfmark fields and click Apply."
