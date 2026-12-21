#!/usr/bin/env bash
#
# memship — is this installation complete, and is it healthy?
#
#   ./scripts/doctor.sh
#   ./scripts/doctor.sh --quiet                  # only the lines that are not OK;
#                                                # silent on a healthy instance, for cron
#   ./scripts/doctor.sh --skip-backup-check      # no off-site backups, on purpose
#   ./scripts/doctor.sh --compose-file <path>    # some other stack, e.g. the dev one
#
# Run it cold, on the host, whenever you want to know. It takes no positional
# argument, deliberately: it answers "check my instance", where
# scripts/verify-deployment.sh answers "did this deployment come back on the
# version I asked for" and needs that version passed in. The two are kept apart
# because making that argument optional would make the version check skippable,
# and that is the check it exists for.
#
# EVERY CHECK RUNS. Nothing stops at the first problem — the question an
# operator has is what is wrong with this instance, not what the first wrong
# thing is — and the exit code comes at the end: 0 when nothing failed, 1 when
# something did. Warnings never change it, so this can be carried by cron with
# MAILTO set and only speak up when it means to.
#
# Three outcomes per check, and the third matters as much as the other two:
#
#   OK      the check was answered and the answer is good
#   WARN    worth knowing, not worth waking anyone
#   FAIL    something is broken or unfinished; the exit code carries it
#   ----    the check could NOT be answered, and says why rather than staying
#           silent — a check nobody can answer must not read as a pass
#
# WHAT THIS CANNOT SEE. No container is given the Docker socket and a
# web-facing one must not be, so container state, restart counts and
# healthcheck results are reachable from the host and from nowhere else. That
# is why this is a script and not a page in Settings. The other direction holds
# too: the mail transport, the SSO and payment-provider configuration and the
# feature flags live in the database behind the application, and are reported
# in Settings rather than here.
#
# It duplicates idioms from verify-deployment.sh, upgrade.sh and install.sh
# rather than sharing them. No script in scripts/ sources a shared library, and
# introducing one for this file would change the shape of every script in the
# directory; that is its own decision, not a side effect of this one.

set -uo pipefail

# No `set -e`. Every check here is allowed to fail and be reported, and `-e`
# would turn the first failing probe into a script that stops — which is
# verify-deployment.sh's contract and the exact opposite of this one.

QUIET=0
SKIP_DISK_CHECK=0
SKIP_BACKUP_CHECK=0
SKIP_FILE_CHECK=0
COMPOSE_FILE=""

usage() {
    # The whole header block, stopping at the first non-comment line, so --help
    # cannot silently truncate when the header grows.
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
    exit 0
}

while [ $# -gt 0 ]; do
    case "$1" in
        --quiet)              QUIET=1; shift ;;
        --skip-disk-check)    SKIP_DISK_CHECK=1; shift ;;
        --skip-backup-check)  SKIP_BACKUP_CHECK=1; shift ;;
        --skip-file-check)    SKIP_FILE_CHECK=1; shift ;;
        --compose-file)       COMPOSE_FILE="${2:-}"; shift 2 ;;
        -h|--help)            usage ;;
        *)
            printf 'usage: doctor.sh [--quiet] [--skip-disk-check] [--skip-backup-check]\n' >&2
            printf '                 [--skip-file-check] [--compose-file <path>]\n' >&2
            printf '\nThis takes no positional arguments. For "did deployment X land", use\n' >&2
            printf 'scripts/verify-deployment.sh <version>.\n' >&2
            exit 2 ;;
    esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Which stack, and where its deployment directory is.
#
# With no --compose-file this runs `docker compose` exactly as install.sh and
# upgrade.sh do: no -f, so COMPOSE_FILE from .env still selects the
# external-proxy overlay. Passing -f would override that and bring the parked
# Caddy back into the expected-services list on a deployment that deliberately
# does not run it.
COMPOSE=(docker compose)
DEPLOY_DIR="$REPO_ROOT"
COMPOSE_FILE_GIVEN=0
if [ -n "$COMPOSE_FILE" ]; then
    COMPOSE_FILE_GIVEN=1
    case "$COMPOSE_FILE" in
        /*) ;;
        *) COMPOSE_FILE="$PWD/$COMPOSE_FILE" ;;
    esac
    COMPOSE=(docker compose -f "$COMPOSE_FILE")
    DEPLOY_DIR="$(dirname "$COMPOSE_FILE")"
fi
cd "$DEPLOY_DIR" || { printf 'Error: cannot enter %s\n' "$DEPLOY_DIR" >&2; exit 2; }

ENV_FILE="$DEPLOY_DIR/.env"
FAILURE_LOG_LINES="${DOCTOR_LOG_LINES:-40}"

# A service that is up now but has restarted this many times got there the hard
# way. `restart: unless-stopped` does not count a host reboot, so a healthy
# long-lived stack sits at 0.
RESTART_CHURN_THRESHOLD="${DOCTOR_RESTART_THRESHOLD:-5}"

# How old the newest local dump may be. db-backup.sh keeps ten days; this is
# about whether the cron entry POST-INSTALL.md asks for is actually running.
MAX_DUMP_AGE_DAYS="${DOCTOR_MAX_DUMP_AGE_DAYS:-2}"

# Beat's schedule store is flushed every celery.beat.Scheduler.sync_every (180s
# on celery 5.6) and its shortest entry fires every five minutes, so anything
# inside this window is a loop that is ticking.
BEAT_STALE_SECONDS="${DOCTOR_BEAT_STALE_SECONDS:-900}"

# An upgrade's own image budget, reused: it is what a pull of this stack costs.
DOCKER_ROOT_BUDGET_MB=1000

# --------------------------------------------------------------- reporting

FAILURES=0
WARNINGS=0

# Whether `note` is suppressed right now. A note explains the outcome above it,
# so under --quiet it follows that outcome: silent after an OK, printed after
# anything else. Each `step` starts a check suppressed again.
NOTE_QUIET=0

step() { NOTE_QUIET=1; [ "$QUIET" -eq 1 ] || printf '\n==> %s\n' "$*"; }
ok()   { NOTE_QUIET=1; [ "$QUIET" -eq 1 ] || printf '  OK    %s\n' "$*"; }
bad()  { NOTE_QUIET=0; printf '  FAIL  %s\n' "$*"; FAILURES=$((FAILURES + 1)); }
warn() { NOTE_QUIET=0; printf '  WARN  %s\n' "$*"; WARNINGS=$((WARNINGS + 1)); }
# A check that could not be answered. Printed even under --quiet: an
# unanswerable check is not a pass, and the whole point of the line is that its
# absence would be read as one.
skip() { NOTE_QUIET=0; printf '  ----  %s\n' "$*"; }
die()  { printf '\nError: %s\n' "$*" >&2; exit 1; }
note() {
    { [ "$QUIET" -eq 1 ] && [ "$NOTE_QUIET" -eq 1 ]; } || printf '        %s\n' "$*"
}

# ---------------------------------------------------------------- helpers

# setting <NAME> — the environment first, then .env, the way Compose resolves
# it, so cron and an operator's shell read the same value.
setting() {
    local value="${!1:-}"
    if [ -z "$value" ] && [ -f "$ENV_FILE" ]; then
        value="$(grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
        value="${value%\"}"; value="${value#\"}"
        value="${value%\'}"; value="${value#\'}"
    fi
    printf '%s' "$value"
}

# Free bytes on the filesystem holding $1, and the device it is on, so two paths
# on one disk are charged once. Both empty when df cannot answer.
free_bytes() { df -PB1 "$1" 2>/dev/null | awk 'NR == 2 { print $4 }'; }
device_of()  { df -P "$1" 2>/dev/null | awk 'NR == 2 { print $1 }'; }
mount_of()   { df -P "$1" 2>/dev/null | awk 'NR == 2 { print $NF }'; }

human() {
    awk -v b="${1:-0}" 'BEGIN {
        if (b >= 1073741824)   printf "%.1f GB", b / 1073741824
        else if (b >= 1048576) printf "%.0f MB", b / 1048576
        else                   printf "%.0f KB", b / 1024
    }'
}

# --all, so a container that exists and is stopped comes back and can be
# reported as `exited` with its exit code. Without it `ps -q` answers nothing for
# a stopped service, which is indistinguishable from one that was never created
# — and those two want different sentences.
container_id() { "${COMPOSE[@]}" ps -q --all "$1" 2>/dev/null | head -1; }

# Is this service's container running? Asked before every `exec`, so a stopped
# service reports "not checked, the container is not running" instead of
# docker's own error, which says the same thing less usefully three lines later.
service_running() {
    local cid
    cid="$(container_id "$1")"
    [ -n "$cid" ] || return 1
    [ "$(docker inspect "$cid" --format '{{.State.Status}}' 2>/dev/null)" = "running" ]
}

# What a service last said, printed here rather than left one command away. The
# API applies migrations before it serves and a migration is allowed to refuse,
# so the report a guard wrote — which names the rows a person has to resolve —
# is in that log and nowhere else.
report_service_failure() {
    local service="$1"
    printf -- '        --- last %s lines of `docker compose logs %s` ---\n' \
        "$FAILURE_LOG_LINES" "$service"
    "${COMPOSE[@]}" logs "$service" --tail "$FAILURE_LOG_LINES" --no-log-prefix 2>&1 \
        | sed 's/^/        /'
    printf -- '        ---\n'
}

# ------------------------------------------------------------ 1. prerequisites
#
# Not checks with an outcome: nothing below can be trusted without them, so each
# one stops the run instead of counting as a failure among others.

step "Prerequisites"

docker info >/dev/null 2>&1 \
    || die "cannot talk to the Docker daemon. Is it running, and is $(id -un) in the docker group?"
docker compose version >/dev/null 2>&1 \
    || die "the Docker Compose plugin is missing. Install docker-compose-plugin from Docker's apt repository."
ok "docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?'), compose plugin present"

# The deployment's own .env. install.sh writes it and every configuration check
# below reads it, so on a deployment directory its absence stops the run rather
# than turning half this script into "not checked".
#
# With --compose-file the caller has pointed this at some other stack — the dev
# stack, which keeps no .env beside its Compose file — and the configuration
# group is reported as not checked instead.
HAVE_ENV=0
if [ -f "$ENV_FILE" ]; then
    HAVE_ENV=1
    ok ".env found at $ENV_FILE"
elif [ "$COMPOSE_FILE_GIVEN" -eq 1 ]; then
    skip "no .env beside $COMPOSE_FILE — the configuration checks need one"
else
    die "no .env in $DEPLOY_DIR. That file holds this instance's settings and its
       keys; without it the stack comes up on defaults and nothing here can
       judge the configuration. Restore it from your off-host copy, or see
       docs/en/getting-started/installation.md."
fi

# The data root, resolved the way db-backup.sh and push-backup.sh resolve it.
# Only meaningful on a deployment: the dev stack keeps its state in named
# volumes, which have no path under a data root to size or list.
DATA_ROOT=""
if [ "$HAVE_ENV" -eq 1 ] || [ -n "${MEMSHIP_DATA_ROOT:-}" ]; then
    DATA_ROOT="$(setting MEMSHIP_DATA_ROOT)"
    DATA_ROOT="${DATA_ROOT:-$DEPLOY_DIR/data}"
    case "$DATA_ROOT" in
        /*) ;;
        *) DATA_ROOT="$DEPLOY_DIR/${DATA_ROOT#./}" ;;
    esac
fi

# ------------------------------------------------------- 2 and 3. the services
#
# What `docker compose ps` reports, plus what it does not: the exit code, the
# restart count and the healthcheck result, which only `docker inspect` carries.
# Read once into a table, because two checks ask different questions of it.
#
# `config --services` lists the services whose profiles are active, so the
# bundled Caddy parked by the external-proxy overlay is not expected here.

# One format string, so the stub in tests/shell/stubs has one shape to answer.
# The `if` around Health is load-bearing: `.State.Health.Status` on a service
# with no healthcheck is a nil dereference that fails the whole inspect.
INSPECT_FORMAT='{{.State.Status}}|{{.State.ExitCode}}|{{.RestartCount}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}'

step "Services"

SERVICES="$("${COMPOSE[@]}" config --services 2>/dev/null | sort)"
SERVICE_TABLE=""
if [ -z "$SERVICES" ]; then
    skip "cannot read the service list from this Compose file"
else
    for svc in $SERVICES; do
        cid="$(container_id "$svc")"
        if [ -z "$cid" ]; then
            SERVICE_TABLE="$SERVICE_TABLE$svc|none|||"$'\n'
            continue
        fi
        inspected="$(docker inspect "$cid" --format "$INSPECT_FORMAT" 2>/dev/null)"
        SERVICE_TABLE="$SERVICE_TABLE$svc|${inspected:-unknown|||}"$'\n'
    done

    while IFS='|' read -r svc state exit_code restarts health; do
        [ -n "$svc" ] || continue
        case "$state" in
            running)
                case "$health" in
                    ''|healthy)
                        ok "$svc: running${health:+ (healthy)}" ;;
                    starting)
                        ok "$svc: running (healthcheck still starting)" ;;
                    *)
                        bad "$svc: running but the healthcheck says $health" ;;
                esac ;;
            none)
                bad "$svc: no container — this service was never created" ;;
            restarting)
                bad "$svc: restarting, $restarts restarts so far — a loop, not a slow start" ;;
            unknown)
                skip "$svc: docker inspect did not answer" ;;
            *)
                bad "$svc: $state (exit $exit_code, $restarts restarts)" ;;
        esac
    done <<<"$SERVICE_TABLE"
fi

step "Restart churn"

if [ -z "$SERVICE_TABLE" ]; then
    skip "no service table to read restart counts from"
else
    churn="$(printf '%s' "$SERVICE_TABLE" | awk -F'|' \
        -v t="$RESTART_CHURN_THRESHOLD" \
        '$4 ~ /^[0-9]+$/ && $4 + 0 >= t { printf " %s=%s", $1, $4 }')"
    if [ -n "$churn" ]; then
        warn "restarted repeatedly:$churn"
        note "up now, but it got there the hard way — \`docker compose logs\` has the reason"
    else
        ok "nothing has restarted more than $((RESTART_CHURN_THRESHOLD - 1)) times"
    fi
fi

# ------------------------------------------------------------ 4 and 5. the API
#
# Probed on the loopback interface, where it is published: going in through the
# public hostname would test DNS and the certificate too, and those fail for
# reasons that have nothing to do with the instance. The backend image carries
# no curl, which is why this cannot be an exec.

step "API"

API_PORT="$(setting API_PORT)"
API_PORT="${API_PORT:-8003}"
HEALTH_URL="http://127.0.0.1:${API_PORT}/api/v1/health"

health_body=""
if ! command -v curl >/dev/null 2>&1; then
    skip "no curl on this host to probe $HEALTH_URL with"
elif ! health_body="$(curl -fsS --max-time 10 "$HEALTH_URL" 2>/dev/null)" \
        || [ -z "$health_body" ]; then
    health_body=""
    bad "the API did not answer on $HEALTH_URL"
    note "a migration that refused to run is the usual cause, and it says so below"
    report_service_failure api
else
    ok "answers on $HEALTH_URL"
    note "$health_body"
fi

reported_version="$(printf '%s' "$health_body" \
    | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
pinned_tag="$(setting IMAGE_TAG)"

step "Version"

if [ -z "$health_body" ]; then
    skip "the API did not answer, so it reported no version"
elif [ -z "$pinned_tag" ]; then
    skip "no IMAGE_TAG pinned, so there is nothing to compare — the API reports ${reported_version:-<none>}"
elif [ "$reported_version" = "$pinned_tag" ]; then
    ok "$reported_version, as pinned"
else
    # Not a FAIL: a deployment-time mismatch is verify-deployment.sh's job, and
    # this one is read cold, long after.
    warn "the API reports ${reported_version:-<none>} but .env pins IMAGE_TAG=$pinned_tag"
    note "the containers and .env are out of step — one of them was changed without the other"
fi

# ------------------------------------------------------ the deployment files
#
# Part of a release ships here beside the images rather than inside them, and
# the stack reads those files from this directory every time it comes up. A
# refresh that half-applied — `curl | tar` into a tree with mixed ownership
# writes what it can, skips the rest and exits 2 — leaves files from two
# releases at once, and nothing afterwards is positioned to notice (#692).
#
# upgrade.sh:461 makes the same comparison at upgrade time. This makes it at any
# time, which is the point: a tree that half-applied is detectable the moment
# someone asks, not only during the next upgrade. The comparison is
# reimplemented rather than shared, for the reason in the header.
#
# The manifest travels in the image as a label, so the registry is not needed:
# it is read out of the copy already on this host. It carries one `path:hash`
# entry per file and however many of them the release chose to cover, so this
# iterates the label rather than assuming a particular set.

step "Deployment files"

DEPLOYMENT_LABEL="org.memship.deployment-files"

if [ "$SKIP_FILE_CHECK" -eq 1 ]; then
    skip "--skip-file-check: this deployment maintains its own copies"
else
    api_image_ref="$("${COMPOSE[@]}" config --images 2>/dev/null \
        | grep 'memship-backend' | head -1)"
    if [ -z "$api_image_ref" ]; then
        skip "no memship-backend image in this Compose file"
    else
        manifest="$(docker image inspect \
            --format "{{ index .Config.Labels \"$DEPLOYMENT_LABEL\" }}" \
            "$api_image_ref" 2>/dev/null)"
        case "$manifest" in
            ''|'<no value>')
                skip "this image carries no deployment manifest — nothing to compare against"
                note "releases built before the manifest existed do not have one" ;;
            *)
                stale=""
                missing=""
                checked=""
                for entry in $manifest; do
                    f="${entry%%:*}"
                    want="${entry##*:}"
                    checked="$checked $f"
                    if [ ! -f "$f" ]; then
                        missing="$missing $f"
                        continue
                    fi
                    got="$(sha256sum <"$f" | cut -d' ' -f1)"
                    [ "$got" = "$want" ] || stale="$stale $f"
                done
                if [ -n "$missing$stale" ]; then
                    bad "the files here are not the ones this image shipped with"
                    [ -z "$stale" ]   || note "stale:$stale"
                    [ -z "$missing" ] || note "missing:$missing"
                    note "refresh this directory from the release, then re-run — a half-applied"
                    note "refresh leaves files from two releases at once, and cron runs whatever"
                    note "copy of scripts/ is on disk"
                else
                    ok "as shipped:$checked"
                fi ;;
        esac
    fi
fi

# ------------------------------------------------------------- 6. the database

step "Database"

if ! service_running db; then
    skip "the db container is not running — see the service list above"
elif "${COMPOSE[@]}" exec -T db pg_isready -U memship -d memship_db </dev/null >/dev/null 2>&1; then
    # Asked directly as well as through the API, so "the API is down" and "the
    # database is down" are two different lines rather than one.
    ok "accepting connections"
else
    bad "pg_isready got no answer from the db container"
fi

# ------------------------------------------------------- 7. migrations at head

step "Migrations"

if ! service_running api; then
    skip "the api container is not running — alembic cannot be asked"
else
    # `alembic current` prints informational lines on stderr too; only the
    # revision ids matter, and only their set.
    current_revs="$("${COMPOSE[@]}" exec -T api alembic current </dev/null 2>/dev/null \
        | grep -oE '^[0-9a-f]+' | sort | tr '\n' ' ')"
    head_revs="$("${COMPOSE[@]}" exec -T api alembic heads </dev/null 2>/dev/null \
        | grep -oE '^[0-9a-f]+' | sort | tr '\n' ' ')"
    if [ -z "$head_revs" ]; then
        skip "alembic did not answer in the api container"
    elif [ -z "$current_revs" ]; then
        bad "the database is at no revision at all — no migration has ever been applied"
    elif [ "$current_revs" = "$head_revs" ]; then
        ok "at head (${head_revs% })"
    else
        bad "at ${current_revs% }, head is ${head_revs% }"
        note "the API is serving a schema older than its image expects"
    fi
fi

# ----------------------------------------------------------------- 8. Redis

step "Redis"

# Redis is expose-only, with no host port, so this cannot be a host probe.
if ! service_running redis; then
    skip "the redis container is not running — see the service list above"
elif "${COMPOSE[@]}" exec -T redis redis-cli ping </dev/null 2>/dev/null | grep -q PONG; then
    ok "PONG"
else
    bad "redis-cli got no PONG"
    note "the Celery broker is Redis: with it down, no mail and no scheduled job runs"
fi

# --------------------------------------------------------- 9. the Celery worker

step "Celery worker"

if ! service_running celery-worker; then
    skip "the celery-worker container is not running — see the service list above"
# Call celery directly. `uv run` needs write access to /app/.venv and fails as
# the non-root runtime user the containers run as.
elif "${COMPOSE[@]}" exec -T celery-worker \
        celery -A app.core.celery_app inspect ping -t 10 </dev/null >/dev/null 2>&1; then
    ok "answering a broker ping"
else
    bad "the worker did not answer a ping"
    note "mail, the scheduled billing run and the dunning run all go through it"
fi

# ------------------------------------------------------------ 11. celery-beat
#
# Beat answers no inspect call: it is a producer, and `celery inspect ping` is
# answered by workers whether or not beat is alive. What it does leave behind is
# its own schedule store, a shelve over dbm.gnu holding one entry per schedule
# entry with that entry's last_run_at — which is read here.
#
# Three things about reading it, all of them the reason this is an exec and not
# a host-side stat: a plain read-only open fails while beat holds its writer
# lock, gdbm's no-lock "ru" mode opens it without disturbing beat, and
# unpickling the entries needs celery importable.
#
# What it proves is that beat DISPATCHED. It does not prove a worker consumed
# the task or that the work succeeded — that is the scheduled-task heartbeat in
# #695, which the readiness panel reads and this script cannot. So this check
# never fails on its own: it is the discriminator that says which half stopped.
# The FAIL for a dead beat comes from its compose healthcheck, through the
# service list above.

step "Celery beat"

beat_probe() {
    cat <<'PY'
import dbm.gnu
import datetime
import pickle
import sys

# The path celery-beat is started with in every Compose file here.
PATH = "/var/lib/celery/celerybeat-schedule"

try:
    # "ru" is gdbm's no-lock read mode. shelve.open(flag="r") raises EAGAIN
    # while beat holds the writer lock, which is always.
    store = dbm.gnu.open(PATH, "ru")
    entries = pickle.loads(store[b"entries"])
except Exception as exc:  # a celery upgrade may change the store or the pickle
    print(exc, file=sys.stderr)
    raise SystemExit(1)

for name, entry in sorted(entries.items()):
    last = getattr(entry, "last_run_at", None)
    if last is None:
        stamp = 0
    else:
        if last.tzinfo is None:
            last = last.replace(tzinfo=datetime.timezone.utc)
        stamp = int(last.timestamp())
    print("%s %s" % (name, stamp))
PY
}

if ! service_running celery-beat; then
    skip "the celery-beat container is not running — see the service list above"
else
    beat_out="$(beat_probe | "${COMPOSE[@]}" exec -T celery-beat python - 2>/dev/null)"
    if [ -z "$beat_out" ]; then
        # Deliberately not a failure. The coupling here is to a pickled celery
        # internal and a gdbm flag, either of which an upgrade may change, and a
        # diagnostic that starts failing on its own is worse than one that says
        # it cannot answer.
        skip "beat's schedule store could not be read — not checked"
        note "its container is running; the compose healthcheck is what judges beat"
    else
        newest=0
        while read -r entry_name entry_stamp; do
            [ -n "$entry_name" ] || continue
            [ "$entry_stamp" -gt "$newest" ] && newest="$entry_stamp"
            if [ "$entry_stamp" -eq 0 ]; then
                note "$entry_name: never run"
            else
                note "$entry_name: last dispatched $(date -u -d "@$entry_stamp" '+%Y-%m-%d %H:%M:%SZ' 2>/dev/null || printf '@%s' "$entry_stamp")"
            fi
        done <<<"$beat_out"

        age=$(( $(date -u +%s) - newest ))
        if [ "$newest" -eq 0 ]; then
            warn "beat has dispatched nothing at all yet"
        elif [ "$age" -le "$BEAT_STALE_SECONDS" ]; then
            ok "dispatching — the newest entry fired ${age}s ago"
        else
            # Still not a FAIL: beat's store is flushed on an interval, so a
            # container started moments ago has an old one and is fine.
            warn "beat's newest dispatch was ${age}s ago, past the ${BEAT_STALE_SECONDS}s window"
            note "if its container has been up longer than that, beat is the half that stopped"
        fi
    fi
fi

# ----------------------------------------------------- 12 and 13. disk headroom
#
# Charged per filesystem and compared once, keyed by device, because on a normal
# single-disk host the data root and Docker's root are the same one and two
# independent comparisons would each pass while their sum does not.

step "Disk headroom"

if [ "$SKIP_DISK_CHECK" -eq 1 ]; then
    skip "--skip-disk-check"
elif [ -z "$DATA_ROOT" ]; then
    skip "no data root to check — this stack keeps its state in named volumes"
else
    docker_root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)"
    docker_root="${docker_root:-/var/lib/docker}"

    # The next dump, sized off this instance's own history: the largest dump
    # still on disk is the same schema, the same data and the same compression
    # as the next one, doubled to leave room for growth. pg_database_size is the
    # obvious substitute and is not close — it bounds the uncompressed dump.
    largest_dump="$(find "$DATA_ROOT/backups" -maxdepth 1 -name 'memship_*.sql.gz' \
        -printf '%s\n' 2>/dev/null | sort -n | tail -1)"
    dump_want=0
    dump_basis="unknown — no previous dump to size it from"
    if [ -n "$largest_dump" ]; then
        dump_want=$((largest_dump * 2))
        dump_basis="twice the largest dump in $DATA_ROOT/backups ($(human "$largest_dump"))"
    fi
    note "next dump: $(human "$dump_want") ($dump_basis)"

    data_dev="$(device_of "$DATA_ROOT")"
    docker_dev="$(device_of "$docker_root")"
    images_want=$((DOCKER_ROOT_BUDGET_MB * 1048576))

    check_fs() {
        # $1 label, $2 path, $3 bytes wanted, $4 outcome when short (bad|warn)
        local free mount
        free="$(free_bytes "$2")"
        mount="$(mount_of "$2")"
        if [ -z "$free" ]; then
            skip "$1 ($2): df cannot report free space — not checked"
            return 0
        fi
        if [ "$free" -ge "$3" ]; then
            ok "$1 on ${mount:-$2}: $(human "$free") free, $(human "$3") wanted"
        else
            "$4" "$1 on ${mount:-$2}: $(human "$free") free, $(human "$3") wanted"
        fi
    }

    if [ -n "$data_dev" ] && [ "$data_dev" = "$docker_dev" ]; then
        # One disk, one row, and the failing outcome is the stricter of the two:
        # a filesystem that cannot hold the next dump is a data-root failure
        # whatever else shares it.
        check_fs "data root and images" "$DATA_ROOT" $((dump_want + images_want)) bad
    else
        check_fs "data root" "$DATA_ROOT" "$dump_want" bad
        # Nothing is being pulled right now, so this is a warning.
        check_fs "docker root" "$docker_root" "$images_want" warn
    fi
fi

# ------------------------------------------------------- 14. the newest dump

step "Local dumps"

if [ -z "$DATA_ROOT" ]; then
    skip "no data root to look in"
elif [ ! -d "$DATA_ROOT/backups" ]; then
    warn "no backups directory at $DATA_ROOT/backups — no dump has ever been taken here"
else
    newest_dump="$(find "$DATA_ROOT/backups" -maxdepth 1 -name 'memship_*.sql.gz' \
        -printf '%T@ %s %p\n' 2>/dev/null | sort -n | tail -1)"
    if [ -z "$newest_dump" ]; then
        warn "no dump in $DATA_ROOT/backups"
        note "scripts/db-backup.sh takes one; POST-INSTALL.md has the cron entry"
    else
        dump_epoch="${newest_dump%%.*}"
        dump_size="$(printf '%s' "$newest_dump" | awk '{ print $2 }')"
        dump_path="$(printf '%s' "$newest_dump" | awk '{ print $3 }')"
        dump_age_days=$(( ( $(date -u +%s) - dump_epoch ) / 86400 ))
        if [ "$dump_age_days" -gt "$MAX_DUMP_AGE_DAYS" ]; then
            bad "the newest dump is $dump_age_days days old ($(basename "$dump_path"), $(human "$dump_size"))"
            note "nothing has written one since; check the cron entry that runs db-backup.sh"
        else
            ok "$(basename "$dump_path"), $(human "$dump_size"), $dump_age_days day(s) old"
        fi
    fi
fi

# ------------------------------------------------------- 15. the off-site target
#
# This FAILS when unset rather than warning. A local dump covers a bad
# migration; it does not cover losing this host, because it sits on the same
# disk as the database it came from. That is the one unfinished install step
# whose cost is unbounded, and the exit code is what lets cron carry it. An
# operator who has decided against off-site backups silences it with
# --skip-backup-check, the way --skip-disk-check silences the disk check.

step "Off-site backups"

if [ "$SKIP_BACKUP_CHECK" -eq 1 ]; then
    skip "--skip-backup-check: off-site backups declined"
elif [ "$HAVE_ENV" -eq 0 ] && [ -z "${BACKUP_TARGET:-}" ]; then
    skip "no .env to read BACKUP_TARGET from"
else
    backup_target="$(setting BACKUP_TARGET)"
    if [ -z "$backup_target" ]; then
        bad "BACKUP_TARGET is not set: a bad migration is covered and losing this host is not"
        note "scripts/push-backup.sh copies the dump, .env and storage/ off this machine."
        note "Set BACKUP_TARGET in .env and schedule it — docs/en/self-hosting/backups-and-restore.md."
        note "If you have decided against off-site backups, pass --skip-backup-check."
    else
        case "$backup_target" in
            ssh://*)
                # Reached the way push-backup.sh reaches it, so what this proves
                # is what that script would find. `latest` is the symlink it
                # moves once a whole snapshot has arrived, so its presence means
                # at least one complete snapshot is there.
                rest="${backup_target#ssh://}"
                authority="${rest%%/*}"
                rpath="/${rest#*/}"
                rpath="${rpath%/}"
                rport=""
                if [[ "$authority" =~ ^(.+):([0-9]+)$ ]]; then
                    authority="${BASH_REMATCH[1]}"
                    rport="${BASH_REMATCH[2]}"
                fi
                ssh_opts=(-o BatchMode=yes -o ConnectTimeout=10)
                [ -z "$rport" ] || ssh_opts+=(-p "$rport")
                backup_key="$(setting BACKUP_SSH_KEY)"
                [ -z "$backup_key" ] || ssh_opts+=(-i "$backup_key")
                if ! command -v ssh >/dev/null 2>&1; then
                    skip "configured: $backup_target (no ssh on this host to reach it with)"
                elif ssh "${ssh_opts[@]}" "$authority" "test -e '$rpath/latest'" 2>/dev/null; then
                    ok "$backup_target has a completed snapshot"
                elif ssh "${ssh_opts[@]}" "$authority" true 2>/dev/null; then
                    # The host answers and the pointer is not there, so either
                    # no run has ever completed or every one of them failed.
                    bad "$backup_target is reachable but holds no completed snapshot"
                    note "push-backup.sh moves \`latest\` only once a whole snapshot has arrived"
                else
                    warn "cannot reach $authority to check $backup_target"
                    note "a target set while every push fails is the failure this exists to find;"
                    note "run scripts/push-backup.sh by hand to see what it says"
                fi ;;
            s3://*)
                # Listing the bucket means the aws-cli image and the four
                # BACKUP_S3_* credentials, which is push-backup.sh's own job.
                skip "configured: $backup_target (reachability not checked from here)"
                note "run scripts/push-backup.sh to exercise it" ;;
            *)
                bad "BACKUP_TARGET must start with ssh:// or s3:// (got '$backup_target')" ;;
        esac
    fi
fi

# ------------------------------------------------------------ 16. public URLs
#
# Nothing resolves these three at runtime: they are what install.sh --domain
# rewrote, and if they were never rewritten then every email link, the SSO
# callback and the Redsys merchant URL all point at localhost. Qualified by
# APP_ENV, because localhost is the correct answer for the quickstart.

step "Public URLs"

if [ "$HAVE_ENV" -eq 0 ]; then
    skip "no .env to read FRONTEND_URL, BACKEND_PUBLIC_URL and CORS_ORIGINS from"
else
    app_env="$(setting APP_ENV)"
    app_env="${app_env:-production}"
    if [ "$app_env" != "production" ]; then
        skip "APP_ENV is $app_env, so localhost is a legitimate answer"
    else
        local_urls=""
        for name in FRONTEND_URL BACKEND_PUBLIC_URL CORS_ORIGINS; do
            value="$(setting "$name")"
            case "$value" in
                *localhost*|*127.0.0.1*) local_urls="$local_urls $name" ;;
            esac
        done
        if [ -n "$local_urls" ]; then
            bad "still on localhost in production:$local_urls"
            note "email links, the SSO callback and the Redsys merchant URL are built from these"
            note "./scripts/install.sh --domain <host> rewrites all three together"
        else
            ok "FRONTEND_URL, BACKEND_PUBLIC_URL and CORS_ORIGINS all name a real host"
        fi
    fi
fi

# ----------------------------------------------------------------- 17. TLS

step "TLS"

if [ "$HAVE_ENV" -eq 0 ]; then
    skip "no .env to read SITE_ADDRESS from"
else
    site_address="$(setting SITE_ADDRESS)"
    frontend_url="$(setting FRONTEND_URL)"
    cert_dir="${DATA_ROOT:+$DATA_ROOT/caddy/data}"
    case "$site_address" in
        ''|:*)
            case "$frontend_url" in
                https://*)
                    warn "SITE_ADDRESS is '${site_address:-unset}', so Caddy serves plain HTTP, but FRONTEND_URL is https"
                    note "either put the hostname in SITE_ADDRESS, or you are terminating TLS elsewhere" ;;
                *)
                    ok "plain HTTP by configuration (SITE_ADDRESS='${site_address:-unset}')" ;;
            esac ;;
        *)
            if [ -z "$cert_dir" ]; then
                skip "SITE_ADDRESS is $site_address; no data root to look for an issued certificate in"
            elif [ -d "$cert_dir" ] && find "$cert_dir" -name '*.crt' -print -quit 2>/dev/null | grep -q .; then
                ok "$site_address, with a certificate issued under $cert_dir"
            else
                warn "SITE_ADDRESS is $site_address but no certificate is stored under $cert_dir"
                note "Caddy re-issues from scratch if that directory is lost, and Let's Encrypt"
                note "allows only five duplicate certificates a week"
            fi ;;
    esac
fi

# ----------------------------------------------------- 18. the session signing key
#
# When the session key can be neither read nor written, the backend logs one
# line and carries on with a key that exists only inside the process
# (backend/app/core/config.py:302-325). Every restart then logs all users out
# and stored payment-provider, SSO and mail credentials stop decrypting. It
# presents as two unrelated complaints and nothing else reports it (#693).
#
# The trigger is a storage/ whose ownership does not match the uid the
# containers run as, which the documented upgrade procedure can produce (#691,
# #692). So the question is both "is the key there" and "could the container
# have written it".

step "Session signing key"

configured_secret="$(setting SECRET_KEY)"
case "$configured_secret" in
    change-me-in-production|dev-secret-key-change-in-production|change-me-in-production-use-a-random-64-char-string)
        # Every placeholder that has ever shipped in this repository is treated
        # as no key at all, exactly as PLACEHOLDER_SECRET_KEYS does.
        configured_secret="" ;;
esac

if [ -n "$configured_secret" ]; then
    ok ".env sets SECRET_KEY, so the persistence fallback is never reached"
elif [ -z "$DATA_ROOT" ]; then
    skip "no data root, so storage/session.key cannot be located from here"
elif [ -n "$(setting SESSION_KEY_FILE)" ]; then
    # That setting is a path inside the container, and mapping it back to a host
    # path means knowing which mount it falls under. Saying so beats guessing.
    skip "SESSION_KEY_FILE is set to a container path; check it inside the container"
else
    key_file="$DATA_ROOT/storage/session.key"
    want_uid="$(setting HOST_UID)"
    want_gid="$(setting HOST_GID)"
    if [ ! -e "$key_file" ]; then
        # Not yet minted. Whether it ever can be is the ownership question.
        if [ -n "$want_uid" ] && [ -d "$DATA_ROOT/storage" ] \
                && [ "$(stat -c '%u' "$DATA_ROOT/storage" 2>/dev/null)" != "$want_uid" ]; then
            bad "no $key_file, and storage/ is not owned by HOST_UID=$want_uid"
            note "the backend cannot write the key there, so it will mint a process-local one"
            note "and log everybody out on every restart: chown -R $want_uid:${want_gid:-$want_uid} $DATA_ROOT/storage"
        else
            warn "no $key_file yet — it is minted on the first start outside development"
        fi
    elif [ ! -s "$key_file" ]; then
        bad "$key_file is empty"
        note "an empty key file is read back as no key, so the process-local fallback is used"
    elif [ -n "$want_uid" ] && [ "$(stat -c '%u' "$key_file" 2>/dev/null)" != "$want_uid" ]; then
        bad "$key_file is owned by uid $(stat -c '%u' "$key_file" 2>/dev/null), not HOST_UID=$want_uid"
        note "the containers run as HOST_UID and cannot read it, so each process mints its own:"
        note "every restart logs all users out and stored credentials stop decrypting"
        note "chown $want_uid:${want_gid:-$want_uid} $key_file"
    else
        ok "$key_file is present and owned by the uid the containers run as"
    fi
fi

# ------------------------------------------------------------- 19. .env mode

step ".env permissions"

if [ "$HAVE_ENV" -eq 0 ]; then
    skip "no .env to check the mode of"
else
    env_mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null)"
    if [ -z "$env_mode" ]; then
        skip "stat cannot report the mode of $ENV_FILE"
    elif [ "$env_mode" = "600" ]; then
        ok "mode 600"
    else
        warn "$ENV_FILE is mode $env_mode, not 600"
        note "it holds the database password and the keys that decrypt stored credentials"
    fi
fi

# --------------------------------------------------- 20. what cannot be verified
#
# Not a check. It names the two things nothing here can see, because their
# absence from the list above would read as a pass. Suppressed by --quiet, which
# prints only outcomes.

step "Not verifiable from here"

note "whether .env has ever been copied OFF this server — everything above can be"
note "green while losing this disk still loses the instance"
note "whether a restore has ever been tested; an untested backup is a hypothesis"
note "(docs/en/self-hosting/backups-and-restore.md has the drill)"

# --------------------------------------------------------------- the verdict

# Every line of this report goes to stdout, the verdict included: it is one
# document, and splitting the last line onto stderr reorders it the moment the
# two streams are redirected separately.
if [ "$QUIET" -eq 0 ] || [ $((FAILURES + WARNINGS)) -gt 0 ]; then
    printf '\n'
fi
if [ "$FAILURES" -gt 0 ]; then
    printf '%s check(s) FAILED, %s warning(s).\n' "$FAILURES" "$WARNINGS"
    exit 1
fi
if [ "$WARNINGS" -gt 0 ]; then
    printf 'No failures, %s warning(s).\n' "$WARNINGS"
    exit 0
fi
# Silent under --quiet, so a cron entry with MAILTO set mails nothing while the
# instance is healthy and mails the failures when it is not.
[ "$QUIET" -eq 1 ] || printf 'Everything this can check is healthy.\n'
