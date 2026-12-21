#!/usr/bin/env bash
#
# scripts/doctor.sh — every check, and the two properties that make the whole
# script worth running.
#
# The properties first, because they are what the cases below are mostly about:
#
#   EVERY CHECK RUNS. A health script that stopped at the first problem would
#   answer "what is the first wrong thing", which is not the question. So a case
#   that breaks three unrelated things asserts all three lines are printed, not
#   just the first.
#
#   A CHECK NOBODY CAN ANSWER IS NOT A PASS. Three of these checks can fail to
#   be answerable — beat's schedule store after a celery upgrade, a release
#   built before the deployment manifest existed, an ssh target this host cannot
#   reach — and each must say so and leave the exit code alone. A silent skip
#   would read as green.
#
# Everything is driven through the stub `docker` in tests/shell/stubs, which
# answers per service: see its header for the knobs.

# shellcheck source=tests/shell/lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

# STUB_DB_RUNNING is the stub's "the stack is up" switch — with it off no
# service has a container at all, which is a legitimate state to check and not
# the baseline.
case_defaults() {
    export STUB_DB_RUNNING=1 STUB_IMAGES_LOCAL=1
}
case_defaults

# A deployment with nothing wrong with it. Every check that can be answered is
# answered and answered well, so a case only has to break the one thing it is
# about.
#
# The .env lines are appended after write_env's, and every reader here takes the
# last match, so these override the localhost defaults that .env is written with.
healthy_instance() {
    new_sandbox "$1"

    mkdir -p "$STUB_DATA_ROOT/caddy/data" "$STUB_DATA_ROOT/offsite"
    : >"$STUB_DATA_ROOT/caddy/data/memship.example.org.crt"
    # push-backup.sh moves `latest` only once a whole snapshot has arrived, so
    # its presence is what "there is an off-site copy" means.
    : >"$STUB_DATA_ROOT/offsite/latest"
    printf 'dump\n' | gzip >"$STUB_BACKUP_DIR/memship_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
    printf 'cafe\n' >"$STUB_DATA_ROOT/storage/session.key"

    write_env 3.7.0 \
        "FRONTEND_URL=https://memship.example.org" \
        "BACKEND_PUBLIC_URL=https://memship.example.org" \
        "CORS_ORIGINS=https://memship.example.org" \
        "SITE_ADDRESS=memship.example.org" \
        "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"

    STUB_LABEL="$(sandbox_manifest)"
    # The five-minute entry fired a moment ago, which is beat's loop ticking.
    STUB_BEAT_ENTRIES="scheduled-seat-deadlines $(date -u +%s)\nscheduled-billing-run $(date -u +%s)\n"
    export STUB_LABEL STUB_BEAT_ENTRIES STUB_HEALTH_VERSION=3.7.0
}


# ------------------------------------------------------------ argument handling

it "takes no positional argument, and says where the version check lives"
new_sandbox doc-args
write_env 3.7.0
run_script scripts/doctor.sh 3.7.0
assert_status 2
assert_says "takes no positional arguments"
assert_says "verify-deployment.sh <version>"
done_case


it "rejects an unknown option"
new_sandbox doc-badopt
write_env 3.7.0
run_script scripts/doctor.sh --no-such-flag
assert_status 2
assert_says "usage: doctor.sh"
done_case


# ---------------------------------------------------------------- the baseline

it "says so, and exits 0, when nothing is wrong"
healthy_instance doc-healthy
run_script scripts/doctor.sh
assert_status 0
assert_says "Everything this can check is healthy."
assert_silent_about "FAIL"
assert_silent_about "WARN"
done_case


it "refuses to run at all without a .env beside the compose file"
# Not a check with an outcome: every configuration check below reads that file,
# so without one half this script would report "not checked" and the other half
# would be judging defaults nobody chose.
new_sandbox doc-noenv
run_script scripts/doctor.sh
assert_status 1
assert_says "no .env in"
done_case


# ------------------------------------------------------------- the services
#
# The reason the compose healthchecks in docker-compose.yml are part of this
# issue: without them `docker compose ps` reports celery-beat as running
# whatever it is doing, and this check has nothing to read.

it "fails a service that is restarting, and calls it a loop rather than a slow start"
healthy_instance doc-restarting
STUB_SERVICE_STATE="api=restarting" STUB_SERVICE_RESTARTS="api=12" \
    run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  api: restarting, 12 restarts so far"
assert_says "a loop, not a slow start"
done_case


it "fails a service whose healthcheck says unhealthy, though it is running"
# A beat process that died with its container still up is exactly this, and it
# is the state nothing in a deployment reported before the healthcheck existed.
healthy_instance doc-unhealthy
STUB_SERVICE_HEALTH="celery-beat=unhealthy" run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  celery-beat: running but the healthcheck says unhealthy"
done_case


it "treats a service with no healthcheck as neither healthy nor unhealthy"
healthy_instance doc-nohealth
run_script scripts/doctor.sh
assert_status 0
assert_says "OK    caddy: running"
assert_silent_about "caddy: running but"
done_case


it "fails a service that was never created"
healthy_instance doc-nocontainer
STUB_NO_CONTAINER="celery-worker" run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  celery-worker: no container"
done_case


it "warns about restart churn on a service that is up now, without failing"
healthy_instance doc-churn
STUB_SERVICE_RESTARTS="celery-worker=40" run_script scripts/doctor.sh
assert_status 0
assert_says "WARN  restarted repeatedly: celery-worker=40"
done_case


# ------------------------------------------------------------------- the API

it "fails when the API does not answer, and prints its log tail"
healthy_instance doc-noapi
STUB_HEALTH_VERSION="" run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  the API did not answer"
assert_says "docker compose logs api"
done_case


it "warns, and does not fail, when the API and IMAGE_TAG disagree"
# A deployment-time mismatch is verify-deployment.sh's refusal. Read cold, long
# afterwards, it is something to know rather than something to stop for.
healthy_instance doc-version
STUB_HEALTH_VERSION=3.6.0 run_script scripts/doctor.sh
assert_status 0
assert_says "WARN  the API reports 3.6.0 but .env pins IMAGE_TAG=3.7.0"
done_case


# --------------------------------------------------------- the deployment files
#
# #692: a `curl | tar` refresh into a tree with mixed ownership writes what it
# can and skips the rest, leaving files from two releases at once. upgrade.sh
# catches that at upgrade time; this catches it at any time.

it "fails when a file the release shipped is not the one on disk"
healthy_instance doc-stale
printf '\n# edited after the release\n' >>"$SANDBOX/Caddyfile"
run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  the files here are not the ones this image shipped with"
assert_says "stale: Caddyfile"
done_case


it "reads every entry the manifest carries, not a fixed two"
# #692 is widening the manifest to one entry per file, scripts/ included, so the
# reader must iterate whatever the label holds.
healthy_instance doc-manifest-wide
STUB_LABEL="$(sandbox_manifest)scripts/upgrade.sh:$(sha256sum <"$SANDBOX/scripts/upgrade.sh" | cut -d' ' -f1)" \
    run_script scripts/doctor.sh
assert_status 0
assert_says "scripts/upgrade.sh"
done_case


it "fails a file the manifest names and the tree does not have"
healthy_instance doc-manifest-missing
STUB_LABEL="$(sandbox_manifest)scripts/not-shipped.sh:0000" run_script scripts/doctor.sh
assert_status 1
assert_says "missing: scripts/not-shipped.sh"
done_case


it "does not fail a release built before the manifest existed"
healthy_instance doc-nomanifest
STUB_LABEL="" run_script scripts/doctor.sh
assert_status 0
assert_says "carries no deployment manifest"
done_case


# ----------------------------------------------------- database, redis, worker

it "fails the database separately from the API, so the two are distinguishable"
healthy_instance doc-nodb
STUB_PG_ISREADY_FAIL=1 run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  pg_isready got no answer"
# The API answered, so this is the database and only the database.
assert_says "OK    answers on http://127.0.0.1:8003/api/v1/health"
done_case


it "fails when the schema is behind head"
healthy_instance doc-behind
STUB_ALEMBIC_CURRENT="aaaa1111" run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  at aaaa1111, head is 4f71e702768a"
assert_says "serving a schema older than its image expects"
done_case


it "fails when redis does not answer"
healthy_instance doc-noredis
STUB_REDIS_NO_PONG=1 run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  redis-cli got no PONG"
done_case


it "fails when the Celery worker does not answer"
healthy_instance doc-noworker
STUB_CELERY_PING_FAIL=1 run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  the worker did not answer a ping"
done_case


# -------------------------------------------------------------- celery-beat
#
# The schedule store is read as a discriminator — which half stopped — and never
# as the sole reason to fail. Its coupling is to a pickled celery internal and a
# gdbm flag, and a diagnostic that starts failing on its own after an upgrade is
# worse than one that says it cannot answer.

it "reports beat's per-entry dispatches when the store reads"
healthy_instance doc-beat-ok
run_script scripts/doctor.sh
assert_status 0
assert_says "scheduled-seat-deadlines: last dispatched"
assert_says "OK    dispatching"
done_case


it "says not checked, and does not fail, when the store cannot be read"
healthy_instance doc-beat-unreadable
STUB_BEAT_UNREADABLE=1 run_script scripts/doctor.sh
assert_status 0
assert_says "beat's schedule store could not be read — not checked"
assert_says "the compose healthcheck is what judges beat"
done_case


it "warns, and does not fail, when beat's newest dispatch is stale"
healthy_instance doc-beat-stale
STUB_BEAT_ENTRIES="scheduled-seat-deadlines $(( $(date -u +%s) - 7200 ))\n" \
    run_script scripts/doctor.sh
assert_status 0
assert_says "WARN  beat's newest dispatch was"
assert_says "beat is the half that stopped"
done_case


it "says not checked when beat's container is not running"
healthy_instance doc-beat-down
STUB_NO_CONTAINER="celery-beat" run_script scripts/doctor.sh
# The missing container is the failure; the store is simply unreadable.
assert_status 1
assert_says "the celery-beat container is not running"
done_case


# ------------------------------------------------------------- off-site backups
#
# This is the one unfinished install step whose cost is unbounded: a local dump
# covers a bad migration and does not cover losing the host, because it sits on
# the same disk as the database it came from. So it fails rather than warns, and
# the exit code is what lets cron carry it.

it "fails when BACKUP_TARGET is not set"
healthy_instance doc-nobackup
write_env 3.7.0 \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org"
run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  BACKUP_TARGET is not set"
assert_says "a bad migration is covered and losing this host is not"
assert_says "--skip-backup-check"
done_case


it "is silenced by --skip-backup-check, for an operator who has declined"
healthy_instance doc-skipbackup
write_env 3.7.0 \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org"
run_script scripts/doctor.sh --skip-backup-check
assert_status 0
assert_says "off-site backups declined"
done_case


it "fails a reachable target that holds no completed snapshot"
healthy_instance doc-backup-empty
rm -f "$STUB_DATA_ROOT/offsite/latest"
run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  ssh://backup@backup.example.org"
assert_says "holds no completed snapshot"
done_case


it "warns, rather than failing, when the backup host cannot be reached"
# A target that is set and unreachable right now is not the same as no target.
healthy_instance doc-backup-unreachable
STUB_SSH_FAIL=1 run_script scripts/doctor.sh
assert_status 0
assert_says "WARN  cannot reach backup@backup.example.org"
done_case


it "refuses a BACKUP_TARGET push-backup.sh could not use"
healthy_instance doc-backup-scheme
write_env 3.7.0 \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=/mnt/usb-stick"
run_script scripts/doctor.sh
assert_status 1
assert_says "must start with ssh:// or s3://"
done_case


# ------------------------------------------------------------- the local dumps

it "fails when the newest dump is older than the window"
healthy_instance doc-olddump
rm -f "$STUB_BACKUP_DIR"/memship_*.sql.gz
printf 'dump\n' | gzip >"$STUB_BACKUP_DIR/memship_20200101T000000Z.sql.gz"
touch -d "10 days ago" "$STUB_BACKUP_DIR/memship_20200101T000000Z.sql.gz"
run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  the newest dump is 10 days old"
assert_says "check the cron entry that runs db-backup.sh"
done_case


it "warns, and does not fail, when there is no dump at all"
# No dump is a new instance as often as it is a broken one; a stale dump is
# something that used to work and stopped.
healthy_instance doc-nodump
rm -f "$STUB_BACKUP_DIR"/memship_*.sql.gz
run_script scripts/doctor.sh
assert_status 0
assert_says "WARN  no dump in"
done_case


# -------------------------------------------------------------- public URLs

it "fails URLs still on localhost in production"
healthy_instance doc-localhost
write_env 3.7.0 "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"
run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  still on localhost in production: FRONTEND_URL BACKEND_PUBLIC_URL CORS_ORIGINS"
assert_says "install.sh --domain"
done_case


it "accepts localhost when APP_ENV is not production"
healthy_instance doc-localhost-dev
write_env 3.7.0 "APP_ENV=development" "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"
run_script scripts/doctor.sh
assert_status 0
assert_says "APP_ENV is development, so localhost is a legitimate answer"
done_case


# ------------------------------------------------------- the session signing key
#
# #693. When the key file can be neither read nor written the backend logs one
# line and carries on with a process-local key: every restart logs all users out
# and stored payment-provider credentials stop decrypting. Nothing else reports
# it, and the trigger is a storage/ whose ownership does not match the uid the
# containers run as.

it "fails when the key file is owned by something other than HOST_UID"
healthy_instance doc-sessionkey-owner
# No SECRET_KEY in .env, so the persisted key is the one in use, and a HOST_UID
# that is not this file's owner is the mismatch a bad chown leaves behind.
write_env 3.7.0 "SECRET_KEY=" "HOST_UID=4242" "HOST_GID=4242" \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"
run_script scripts/doctor.sh
assert_status 1
assert_says "not HOST_UID=4242"
assert_says "every restart logs all users out"
done_case


it "fails an empty key file, which is read back as no key at all"
healthy_instance doc-sessionkey-empty
: >"$STUB_DATA_ROOT/storage/session.key"
write_env 3.7.0 "SECRET_KEY=" \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"
run_script scripts/doctor.sh
assert_status 1
assert_says "is empty"
done_case


it "says the fallback is unreachable when .env sets a real SECRET_KEY"
healthy_instance doc-sessionkey-env
run_script scripts/doctor.sh
assert_status 0
assert_says ".env sets SECRET_KEY, so the persistence fallback is never reached"
done_case


it "treats a placeholder SECRET_KEY as no key, and checks the file instead"
# Every placeholder this repository has shipped is public, so the backend treats
# it as unset and mints a per-install key. A check reading the raw value would
# call a correctly configured instance broken, and this one misconfigured fine.
healthy_instance doc-sessionkey-placeholder
rm -f "$STUB_DATA_ROOT/storage/session.key"
write_env 3.7.0 "SECRET_KEY=change-me-in-production" "HOST_UID=4242" "HOST_GID=4242" \
    "FRONTEND_URL=https://memship.example.org" \
    "BACKEND_PUBLIC_URL=https://memship.example.org" \
    "CORS_ORIGINS=https://memship.example.org" \
    "SITE_ADDRESS=memship.example.org" \
    "BACKUP_TARGET=ssh://backup@backup.example.org$STUB_DATA_ROOT/offsite"
run_script scripts/doctor.sh
assert_status 1
assert_says "storage/ is not owned by HOST_UID=4242"
done_case


# ------------------------------------------------------------- .env permissions

it "warns about a world-readable .env"
healthy_instance doc-envmode
if fs_keeps_modes; then
    chmod 644 "$SANDBOX/.env"
    run_script scripts/doctor.sh
    assert_status 0
    assert_says "WARN  $SANDBOX/.env is mode 644, not 600"
    done_case
else
    skip_case "this filesystem does not store permission bits"
fi


# ------------------------------------------------- every check runs, then it exits
#
# The property the whole script rests on: it is read by someone who wants the
# list, not the first item on it.

it "prints every failure before exiting, not just the first"
healthy_instance doc-everything
STUB_PG_ISREADY_FAIL=1 STUB_REDIS_NO_PONG=1 STUB_CELERY_PING_FAIL=1 \
    STUB_SERVICE_STATE="frontend=exited" \
    run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  frontend: exited"
assert_says "FAIL  pg_isready got no answer"
assert_says "FAIL  redis-cli got no PONG"
assert_says "FAIL  the worker did not answer a ping"
assert_says "4 check(s) FAILED"
# The checks after the first failure still ran.
assert_says "==> .env permissions"
assert_says "==> Not verifiable from here"
done_case


it "names what it cannot verify, every time, so its absence is not read as a pass"
healthy_instance doc-unverifiable
run_script scripts/doctor.sh
assert_status 0
assert_says "whether .env has ever been copied OFF this server"
assert_says "whether a restore has ever been tested"
done_case


it "prints only what is not OK under --quiet, with the reasons attached"
healthy_instance doc-quiet
STUB_REDIS_NO_PONG=1 run_script scripts/doctor.sh --quiet
assert_status 1
assert_says "FAIL  redis-cli got no PONG"
assert_says "no mail and no scheduled job runs"
assert_silent_about "OK    "
assert_silent_about "==> Services"
done_case


it "prints nothing at all under --quiet when the instance is healthy"
# So a cron entry with MAILTO set mails only when there is something to say.
healthy_instance doc-quiet-clean
run_script scripts/doctor.sh --quiet
assert_status 0
[ -z "$OUT" ] || fail "expected no output, got: $OUT"
done_case


it "skips the disk check on demand, for a host whose storage df misreports"
healthy_instance doc-skipdisk
run_script scripts/doctor.sh --skip-disk-check
assert_status 0
assert_says "--skip-disk-check"
assert_not_called 'df .*-PB1'
done_case


it "fails the disk check when the data root cannot hold the next dump"
healthy_instance doc-disk
STUB_DF_FREE_KB=1 run_script scripts/doctor.sh
assert_status 1
assert_says "FAIL  data root and images on"
done_case


summary
