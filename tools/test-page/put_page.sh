#!/bin/bash
# Usage: bash put_page.sh NEW_PAGE [WEB_FOLDER] [NAME]. Backs up index.html, then replaces only that file.
set -u
NEW=$1 DIR=${2:-/var/www/webapp1} NAME=${3:-udphoreport.udpho.org}
fail() { echo "FAILED: $*"; exit 1; }
[ -s "$NEW" ] && [ -d "$DIR" ] || fail "file or web folder not found"
ls -la "$DIR"
S=
if [ -e "$DIR/index.html" ]; then [ -w "$DIR/index.html" ] || S=sudo; else [ -w "$DIR" ] || S=sudo; fi
if [ -n "$S" ]; then echo "web folder needs sudo"; sudo -v || fail "this account cannot use sudo"; fi
if [ -e "$DIR/index.html" ]; then
  B=$HOME/webapp1-backup-$(date +%Y%m%d-%H%M%S)
  mkdir -m 700 "$B" && $S cat "$DIR/index.html" > "$B/index.html" && $S cmp -s "$DIR/index.html" "$B/index.html" || fail "backup"
  echo "backup: $B/index.html"
fi
if [ -e "$DIR/index.html" ]; then $S cp "$NEW" "$DIR/index.html"; else $S install -m 644 "$NEW" "$DIR/index.html"; fi || fail "copy"
curl -s -m 10 --resolve "$NAME:443:127.0.0.1" "https://$NAME/" | cmp -s - "$NEW" && echo "web page: OK" || echo "web page: NOT SHOWN YET"
echo "Done"
