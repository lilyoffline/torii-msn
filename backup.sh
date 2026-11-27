#!/bin/sh
# Backs up Messenger into the folder given: the databases (consistent SQLite copies made while it runs), offline
# messages and display pictures, and the settings with their secrets.
#   ./backup.sh /root/backups/2026-11-27
set -eu
umask 077
out=${1:?usage: backup.sh <folder>}
cd "$(dirname "$0")"
mkdir -p "$out"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# SQLite's online backup, so a copy taken mid-write is still whole.
docker run --rm -v "$PWD/data:/data:ro" -v "$tmp:/out" torii-msn python -c '
import sqlite3, sys
for name in ("escargot", "torii", "stats"):
	src = sqlite3.connect("file:/data/{}.sqlite?mode=ro".format(name), uri = True)
	dst = sqlite3.connect("/out/{}.sqlite".format(name))
	src.backup(dst)
	dst.close(); src.close()
' 2>&1 | grep -v SyntaxWarning || true
for name in escargot torii stats; do
	[ -s "$tmp/$name.sqlite" ] || { echo "msn backup: $name.sqlite copy failed" >&2; exit 1; }
done

tar czf "$out/msn.tar.gz" -C "$tmp" escargot.sqlite torii.sqlite stats.sqlite \
	-C "$PWD" data/storage settings_local.py .env
echo "msn backup: $(du -h "$out/msn.tar.gz" | cut -f1)"
