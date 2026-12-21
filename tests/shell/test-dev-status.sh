#!/usr/bin/env bash
#
# scripts/dev.sh status — does each service's line report that service?
#
# The defect this exists for (#694) is not a crash: the status block printed a
# healthy Celery worker while the worker was down, because it grepped
# `ps --status running` for `celery`, which the container `memship-celery-beat`
# satisfies. A wrong status that reads as a right one is only caught by a test
# that asks what each line said, so the cases below drive the two celery
# services independently and read their two lines separately.

# shellcheck source=tests/shell/lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

# dev_stack <name> — a checkout `dev.sh` can run in. `status` ends by asking the
# frontend for its own, and the frontend's dev.sh is not part of a deployment,
# so new_sandbox does not bring one; without it the `cd frontend` fails and
# `set -e` takes the script down before anything is asserted.
dev_stack() {
    new_sandbox "$1"
    mkdir -p "$SANDBOX/frontend"
    printf '#!/usr/bin/env bash\necho "frontend stub: $1"\n' >"$SANDBOX/frontend/dev.sh"
    chmod +x "$SANDBOX/frontend/dev.sh"
}

# section_status <heading> — the word the block under <heading> reported, with
# the colour codes and the +/x marker stripped. Each block prints one of two
# nearly identical lines, so grepping the whole output cannot tell which block
# said which — and one block answering for another is the whole defect.
section_status() {
    local esc
    esc="$(printf '\033')"
    printf '%s\n' "$OUT" \
        | sed "s/${esc}\\[[0-9;]*m//g" \
        | sed -n "/^$1:/{n;s/^[[:space:]]*[+x][[:space:]]*//;p;}"
}

assert_section() {
    local got
    got="$(section_status "$1")"
    [ "$got" = "$2" ] || fail "expected the '$1' block to say '$2', got '${got:-nothing}'"
}


it "reports each celery service from its own service name"
dev_stack dev-status-both
STUB_RUNNING_SERVICES="api db redis celery-worker celery-beat" \
    run_script scripts/dev.sh status
assert_status 0
assert_section "Celery Worker" "Running"
assert_section "Celery Beat" "Running"
# The service list, not the table: the table carries container names, and a
# substring of one is another service's name.
assert_called "ps --status running --services"
done_case

it "does not report the worker as running when only beat is up"
dev_stack dev-status-beat-only
STUB_RUNNING_SERVICES="api db redis celery-beat" \
    run_script scripts/dev.sh status
assert_status 0
assert_section "Celery Worker" "Not running"
assert_section "Celery Beat" "Running"
done_case

it "does not report beat as running when only the worker is up"
dev_stack dev-status-worker-only
STUB_RUNNING_SERVICES="api db redis celery-worker" \
    run_script scripts/dev.sh status
assert_status 0
assert_section "Celery Worker" "Running"
assert_section "Celery Beat" "Not running"
done_case

it "reports every block as not running on a stopped stack"
dev_stack dev-status-stopped
run_script scripts/dev.sh status
assert_status 0
assert_section "Backend (Docker)" "Not running"
assert_section "Celery Worker" "Not running"
assert_section "Celery Beat" "Not running"
done_case

summary
