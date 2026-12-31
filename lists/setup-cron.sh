#!/usr/bin/env bash
# Sets up the cron jobs on Debian. Safe to run again: it replaces its own lines only.
#
#   bash setup-cron.sh             check, open a few test pages, add the cron jobs
#   bash setup-cron.sh --remove    take the cron jobs out
set -euo pipefail

LISTS_SCHEDULE="${LISTS_SCHEDULE:-0 6 * * *}"        # the 20 lists
PROFILE_SCHEDULE="${PROFILE_SCHEDULE:-30 6,18 * * *}" # your watchlist and lists
MARK="# letterboxd-lists"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "STOP: $*" >&2; exit 1; }

command -v crontab >/dev/null || die "cron is not installed. As root run: apt update && apt install -y cron"
others="$(crontab -l 2>/dev/null | grep -vF "$MARK" || true)"

if [ "${1:-}" = "--remove" ]; then
  printf '%s\n' "$others" | crontab -
  echo "Cron jobs removed. Data and settings are still here."
  exit 0
fi

NODE="$(command -v node || true)"
[ -n "$NODE" ] || die "Node is not installed. As root run: apt update && apt install -y nodejs"
major="$("$NODE" -p 'process.versions.node.split(".")[0]')"
[ "$major" -ge 18 ] || die "Node $major is too old, 18 or newer is needed."
command -v flock >/dev/null || die "flock is missing. As root run: apt install -y util-linux"
case "$DIR" in *[%\'\"]*) die "the folder path has a quote or a % in it, please rename it: $DIR" ;; esac
[ -w "$DIR" ] || die "this user cannot write to $DIR"

echo "Opening a few pages from this server, this takes half a minute..."
"$NODE" "$DIR/fetch-lists.mjs" --test || die "the test did not work, so no cron job was added."
"$NODE" "$DIR/fetch-profile.mjs" --test || echo "NOTE: some profile pages did not open from this server. Those parts are skipped, the rest works."

# One lock for both jobs: they wait for each other instead of running at the same time.
job() { echo "$1 flock -w 7200 '$DIR/.lock' '$NODE' '$DIR/$2 >> '$DIR/$3' 2>&1 $MARK"; }
jobs="$(job "$LISTS_SCHEDULE" "fetch-lists.mjs'" fetch.log
job "$PROFILE_SCHEDULE" "fetch-profile.mjs'" profile.log)"
{ [ -z "$others" ] || printf '%s\n' "$others"; printf '%s\n' "$jobs"; } | crontab -

echo "Cron jobs added:"
echo "$jobs" | sed 's/^/  /'
echo "Server time now: $(date '+%Y-%m-%d %H:%M %Z')"
if ! pgrep -x cron >/dev/null 2>&1 && ! pgrep -x crond >/dev/null 2>&1; then
  echo "WARNING: cron does not seem to be running. As root run: service cron start"
fi
