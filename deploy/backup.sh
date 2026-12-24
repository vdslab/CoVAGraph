#!/bin/bash
# Dumps the database every BACKUP_INTERVAL_HOURS (ADR 0089). Runs in the
# `backup` service of compose.production.yml.
#
# /backups/auto-*.dump  the dumps, kept to the newest BACKUP_KEEP
# /backups/.auto-last   touched after each successful run; holds the digest of
#                       the newest dump, so an unchanged database adds no file
# /copy                 a second disk, when BACKUP_COPY_DIR is set
#
# Files not named auto-*.dump, such as the manual ones, are never touched.
set -uo pipefail
umask 077

INTERVAL=$(( ${BACKUP_INTERVAL_HOURS:-12} * 3600 ))
KEEP=${BACKUP_KEEP:-60}
DIR=${BACKUP_TARGET:-/backups}
COPY=${BACKUP_COPY_TARGET:-/copy}
STAMP=$DIR/.auto-last

log() { echo "$(date '+%F %T %Z') $*"; }

age() { echo $(( $(date +%s) - $(stat -c %Y "$STAMP" 2>/dev/null || echo 0) )); }

# Reads the whole archive, so it also proves the dump can be restored from.
# pg_restore writes a random \restrict token on every run; leave it out.
digest() {
  pg_restore -f - "$1" | grep -av -e '^\\restrict ' -e '^\\unrestrict ' | sha256sum | cut -d' ' -f1
}

prune() {
  find "$1" -maxdepth 1 -name 'auto-*.dump' | sort -r | tail -n +$(( KEEP + 1 )) |
    while IFS= read -r old; do rm -f -- "$old" && log "removed old $old"; done
}

copy_missing() {
  [ -n "${BACKUP_COPY:-}" ] || return 0
  # An unmounted disk leaves an ordinary directory on the first disk behind.
  if [ "$(stat -c %d "$DIR")" = "$(stat -c %d "$COPY")" ]; then
    log "ERROR: BACKUP_COPY_DIR is on the same disk as the backups; is it mounted?"
    return 1
  fi
  local file name
  for file in "$DIR"/auto-*.dump; do
    [ -e "$file" ] || continue
    name=$(basename "$file")
    [ -e "$COPY/$name" ] && continue
    if ! { cp "$file" "$COPY/.$name.part" && sync "$COPY/.$name.part" &&
      cmp "$file" "$COPY/.$name.part" && mv "$COPY/.$name.part" "$COPY/$name"; }; then
      rm -f "$COPY/.$name.part"
      log "ERROR: copying $name failed"
      return 1
    fi
    log "copied $name"
  done
  prune "$COPY"
}

# A subshell, so the lock is released when the run ends: the loop would otherwise
# hold it while it sleeps, and a run by hand would never start.
run() (
  local part=$DIR/.auto.part new last newest name
  # A run by hand waits for the scheduled one, and the other way round.
  exec 9>"$DIR/.auto.lock" && flock 9
  if ! pg_dump -Fc -f "$part" || ! new=$(digest "$part"); then
    rm -f "$part"
    log "ERROR: the backup failed"
    return 1
  fi
  last=$(cat "$STAMP" 2>/dev/null)
  newest=$(find "$DIR" -maxdepth 1 -name 'auto-*.dump' | sort | tail -1)
  if [ -n "$newest" ] && [ "$new" = "$last" ]; then
    rm -f "$part"
    log "no change since $(basename "$newest")"
  else
    name=auto-$(date +%Y%m%d-%H%M%S).dump
    sync "$part" && mv "$part" "$DIR/$name" || return 1
    log "wrote $name ($(stat -c %s "$DIR/$name") bytes)"
    # Before the copy: a missing second disk must not add a dump every retry.
    # The old time marks the run as unfinished.
    echo "$new" > "$STAMP" && touch -d @0 "$STAMP"
  fi
  copy_missing || return 1
  prune "$DIR"
  echo "$new" > "$STAMP"
)

case "${1:-loop}" in
  once) run ;;
  healthy) [ "$(age)" -lt $(( INTERVAL + 3600 )) ] ;;
  loop)
    # A restart neither skips nor repeats a backup: the time is in the stamp.
    # A failed run is tried again after five minutes.
    while true; do
      [ "$(age)" -lt "$INTERVAL" ] || run
      sleep 300
    done ;;
esac
