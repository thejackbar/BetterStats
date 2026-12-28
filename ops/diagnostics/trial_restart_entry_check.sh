#!/usr/bin/env bash
# Does a club whose trial was restarted meet a campaign's entry criteria? Read only.
#
#   ops/diagnostics/trial_restart_entry_check.sh                                   Wonga Park, "Trial Nurturing"
#   ops/diagnostics/trial_restart_entry_check.sh some-club-slug "Campaign name"
#
# It runs trial_restart_entry_check.sql in the database container, through docker compose from /srv/docker with
# the project name set, as every other command on this box does. Nothing is changed: the SQL sets the session read only.
set -euo pipefail

CLUB="${1:-wonga-park-cricket-club}"
CAMPAIGN="${2:-Trial Nurturing}"
SQL="$(cd "$(dirname "$0")" && pwd)/trial_restart_entry_check.sql"

if [ -z "${DB_CMD:-}" ]; then
  cd /srv/docker
  export COMPOSE_PROJECT_NAME=bltbox_docker_app
  DB_CMD="docker compose exec -T betterstats-db psql -U cricket -d betterstats"
fi

$DB_CMD -X -v ON_ERROR_STOP=1 -v "club_slug=$CLUB" -v "campaign_name=$CAMPAIGN" < "$SQL"
