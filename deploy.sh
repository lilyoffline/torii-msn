#!/bin/sh
# Updates torii-msn: pull, rebuild, restart. Run from anywhere.
set -e
cd "$(dirname "$0")"

git pull --ff-only
docker compose build
docker compose up -d
# Caddy bind-mounts the single Caddyfile, and a pulled file is a new inode, so restart rather than reload.
docker compose restart caddy
docker image prune -f > /dev/null
docker compose ps
