#!/bin/sh
# Container entrypoint: run the migrations, then the API. Replaces
#   sh -c "alembic upgrade head && uvicorn ..."
# for two reasons.
#
# 1. SIGNALS. With the old command `sh` was the container's main process and did not pass the stop signal on:
#    uvicorn never heard it, never ran its shutdown, and Docker ended the stop with SIGKILL after 10 seconds. Here
#    the signal is forwarded to the child, uvicorn shuts down properly, and --timeout-graceful-shutdown cancels
#    requests still in flight a little before the 10 seconds are up, so the lifespan's shutdown (which ends the
#    app's own database sessions, services/boot_guard.end_own_sessions) always gets to run. Stopping alone does
#    not end a running query in Postgres; that step does.
# 2. RETRY. Migrations and the lifespan's boot DDL have a lock timeout (services/boot_guard.py), so a boot that is
#    stuck behind another session fails instead of hanging. A failed migration is run again; a failed API
#    start-up (uvicorn exits 3) is started again. Any other exit status is passed through: it is a crash, not a
#    boot that was waiting for a lock.
#
# BOOT_MAX_ATTEMPTS (default 30) and BOOT_RETRY_PAUSE seconds (default 5) bound the retries; after that the
# container exits non-zero and Docker's restart policy takes over.

MAX_ATTEMPTS="${BOOT_MAX_ATTEMPTS:-30}"
PAUSE="${BOOT_RETRY_PAUSE:-5}"
GRACE="${BOOT_GRACEFUL_SHUTDOWN:-8}"

stopping=0
child=""

on_stop() {
  stopping=1
  if [ -n "$child" ]; then
    kill -TERM "$child" 2>/dev/null
  fi
}
trap on_stop TERM INT

# Run a command as a child so a stop signal can be forwarded; leave its exit status in $rc.
run() {
  "$@" &
  child=$!
  wait "$child"
  rc=$?
  # `wait` also returns when a trapped signal arrives: keep waiting for the child itself.
  while kill -0 "$child" 2>/dev/null; do
    wait "$child"
    rc=$?
  done
  child=""
}

attempt=0
while :; do
  run alembic upgrade head
  # A stop that arrived during the migration wins, even if the migration then finished cleanly.
  [ "$stopping" -eq 1 ] && exit "$rc"
  [ "$rc" -eq 0 ] && break
  attempt=$((attempt + 1))
  if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
    echo "start.sh: migrations still failing after $attempt attempts, giving up" >&2
    exit "$rc"
  fi
  echo "start.sh: migrations failed (exit $rc), attempt $attempt of $MAX_ATTEMPTS, retrying in ${PAUSE}s" >&2
  # The pause is a child too, so a stop signal ends it at once instead of after the sleep.
  run sleep "$PAUSE"
  [ "$stopping" -eq 1 ] && exit 143
done

attempt=0
while :; do
  run uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown "$GRACE"
  [ "$stopping" -eq 1 ] && exit "$rc"
  [ "$rc" -ne 3 ] && exit "$rc"
  attempt=$((attempt + 1))
  if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
    echo "start.sh: API start-up still failing after $attempt attempts, giving up" >&2
    exit "$rc"
  fi
  echo "start.sh: API start-up failed (exit 3), attempt $attempt of $MAX_ATTEMPTS, retrying in ${PAUSE}s" >&2
  run sleep "$PAUSE"
  [ "$stopping" -eq 1 ] && exit 143
done
