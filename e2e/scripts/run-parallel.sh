#!/bin/bash
# Run cypress tests in parallel
# Usage: ./scripts/run-parallel.sh [threads]
#
# Every worker shares one database, so one pool is only safe while every spec
# that writes global `organization_settings` state is a monotonic enabler:
# off-to-on, then left on. A spec that switches a flag *off* makes that state
# vanish for every concurrent session — a worker elsewhere then times out on a
# tab that no longer exists and passes only on retry (#216, observed 2026-09-16).
# The last such spec, `roles-feature-flag.cy.ts`, kept the whole `roles/`
# directory serialized on a pinned worker until the flag it exercised,
# `custom_roles`, was retired. If a flag-off spec ever returns,
# bring the pinned worker back with it: run that spec's directory serially on
# one `npx cypress run` beside the pool (see this file's history before the
# retirement for the exact shape), because a cypress-parallel thread is genuine
# serialisation and a second reporter would corrupt the pool's summary.
#
# Every run starts from a freshly seeded dataset, and fails if it leaves any
# screenshot. See the reseed block and `finish()` below.

set -e
cd "$(dirname "$0")/.."

THREADS=${1:-4}
BACKEND_COMPOSE="../backend/docker/docker-compose.yml"

# Every run starts from a freshly seeded dataset (#461). The seed writes
# registration windows relative to seed time and its "already seeded" guards
# never touch them again, so a reused database ages until the windows close and
# the eligibility specs fail on correct behaviour. A `seed demo` in between also
# replaces the fixed e2e passwords, after which every login fails and the
# per-address login throttle takes the whole suite down in `before each`.
# Reseeding removes both, and the accumulation across runs in #117 with them.
#
# The API has to be up before any of this: the reseed below goes through the
# api container, and the specs talk to it on :8003. Checked here because every
# path reaches this script — `pnpm test:parallel`, the prod runner, and an
# E2E_KEEP_DATA=1 run that skips the reseed and so would otherwise reach cypress
# with nothing listening (#385).
./scripts/require-api.sh

# This deletes the club data in the dev database. Super admins, system roles and
# payment providers survive. Set E2E_KEEP_DATA=1 to run against the data as is.
if [ "${E2E_KEEP_DATA:-0}" != "1" ]; then
  echo "-> Rebuilding the e2e dataset (seed --test --reset-club-data)..."
  SEED_LOG=$(mktemp -t e2e-seed-XXXXXX.log)
  if ! docker compose -f "$BACKEND_COMPOSE" exec -T api \
      python -m app.cli.seed --test --reset-club-data > "$SEED_LOG" 2>&1; then
    cat "$SEED_LOG"
    rm -f "$SEED_LOG"
    echo ""
    echo "ERROR: could not rebuild the e2e dataset. Is the backend running?"
    echo "  ./scripts/dev.sh start backend"
    echo "Or run against the current data with E2E_KEEP_DATA=1."
    exit 1
  fi
  grep -E "^  Deleted " "$SEED_LOG" || true
  rm -f "$SEED_LOG"
  echo ""
fi

SHOTS="cypress/screenshots"

# Cleared first so a previous run's screenshots cannot condemn this one.
rm -rf "$SHOTS"

# A test that fails and then passes on retry leaves a screenshot and nothing
# else. Its spec still reports `Failing: 0`, every worker still prints "All
# specs passed!", and the exit code is still 0 — the summary and the status
# agree on a pass that did not happen. That is how the shared-state collision
# in #117 stayed invisible: the only evidence the whole run produced was a file
# on disk that nothing looked at.
#
# So screenshots are part of the verdict, not a debugging aid. A file with no
# "attempt N" suffix is a retry-only pass, which is a failure to explain.
finish() {
  local code=$1
  if [ -d "$SHOTS" ] && [ -n "$(find "$SHOTS" -type f -print -quit 2>/dev/null)" ]; then
    echo ""
    echo "ERROR: the run left screenshots, so at least one test failed at least once."
    echo "A name with no 'attempt N' suffix failed and then passed on retry, which"
    echo "the summary above reports as a pass. Treat it as a failure to explain."
    echo ""
    find "$SHOTS" -type f | sed 's/^/  /'
    if [ "$code" -eq 0 ]; then
      code=1
    fi
  fi
  exit "$code"
}

ALL_SPECS=$(find cypress/e2e -name "*.cy.ts" -type f | sort | tr '\n' ' ')

echo "Running $(echo $ALL_SPECS | wc -w) spec files with $THREADS thread(s)..."
echo ""

set +e
npx cypress-parallel -s cypress:run -t "$THREADS" --spec $ALL_SPECS
ALL_EXIT=$?
set -e
finish "$ALL_EXIT"
