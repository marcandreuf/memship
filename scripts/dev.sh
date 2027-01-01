#!/bin/bash
# Memship Dev Environment Manager
# Backend runs in Docker (API + DB), Frontend runs locally with pnpm
# Usage: ./scripts/dev.sh {start|stop|restart|status|logs|seed|test|doctor} [backend|frontend|worker|beat|all]

set -e

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

# Paths (relative to repo root)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_COMPOSE="$REPO_ROOT/backend/docker/docker-compose.yml"
FRONTEND_DIR="$REPO_ROOT/frontend"

# The test profile runs under a compose project derived from this checkout's
# path, so concurrent `dev.sh test` runs from separate worktrees get disjoint
# containers instead of resetting each other's shared db-test mid-suite (#672).
# The dev stack proper keeps the default project: it is a singleton by design
# (one :8003, one :5433).
TEST_PROJECT="memship-test-$(printf '%s' "$REPO_ROOT" | cksum | cut -d' ' -f1)"

# The super admin that `seed demo` and `passwd` act on. It has to satisfy the
# login schema's email pattern — ^[^@\s]+@[^@\s]+\.[^@\s]+$ in
# backend/app/domains/auth/schemas.py — which needs a dot in the domain.
# `dev@localhost` has none, so the account seeded fine and then rejected every
# login with a 422 before the password was even checked (#77). Override it if
# you want a different address.
DEV_ADMIN_EMAIL="${DEV_ADMIN_EMAIL:-dev@memship.local}"

# Passed to the `tests` service so anything it writes into the bind-mounted
# checkout belongs to you rather than to the image's built-in uid 1001.
export HOST_UID="${HOST_UID:-$(id -u)}"
export HOST_GID="${HOST_GID:-$(id -g)}"

# --- Backend (Docker) ---

backend_start() {
    echo -e "${GREEN}+${NC} Starting backend services (Docker)..."
    docker compose -f "$BACKEND_COMPOSE" up -d
    echo -e "${GREEN}+${NC} Backend services started"
    echo -e "${BLUE}->${NC} API:     http://localhost:8003"
    echo -e "${BLUE}->${NC} Docs:    http://localhost:8003/api/docs"
    echo -e "${BLUE}->${NC} DB:      localhost:5433"
}

backend_stop() {
    echo -e "${YELLOW}x${NC} Stopping backend services..."
    # The profiles matter: adminer runs under `tools` (and a checkout from
    # before #672 may still have test containers in this project). Without them
    # "stop all" leaves those containers up and the network attached, which
    # surfaces as "Resource is still in use".
    docker compose -f "$BACKEND_COMPOSE" --profile test --profile tools down
    # `dev.sh test` leaves db-test and redis-test up in this checkout's own
    # project (#672), which the line above cannot see.
    docker compose -f "$BACKEND_COMPOSE" -p "$TEST_PROJECT" --profile test down
    echo -e "${GREEN}+${NC} Backend services stopped"
}

backend_status() {
    echo -e "${BOLD}Backend (Docker):${NC}"
    if docker compose -f "$BACKEND_COMPOSE" ps --status running 2>/dev/null | grep -q "memship"; then
        docker compose -f "$BACKEND_COMPOSE" ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null
    else
        echo -e "  ${RED}x${NC} Not running"
    fi
}

backend_logs() {
    docker compose -f "$BACKEND_COMPOSE" logs -f api
}

# running_service <service> — is that compose service up? The service name,
# exactly, and from `--services` rather than the table: `ps --status running`
# prints container names, images and a SERVICE column, so `grep celery` matched
# `memship-celery-beat` and reported the worker as running when only beat was
# (#694). Both celery helpers below go through here so they cannot drift apart.
running_service() {
    docker compose -f "$BACKEND_COMPOSE" ps --status running --services 2>/dev/null \
        | grep -qx "$1"
}

# --- Celery Worker ---

worker_start() {
    echo -e "${GREEN}+${NC} Starting Celery worker..."
    docker compose -f "$BACKEND_COMPOSE" up -d celery-worker
    echo -e "${GREEN}+${NC} Celery worker started"
}

worker_stop() {
    echo -e "${YELLOW}x${NC} Stopping Celery worker..."
    docker compose -f "$BACKEND_COMPOSE" stop celery-worker
    echo -e "${GREEN}+${NC} Celery worker stopped"
}

worker_status() {
    echo -e "${BOLD}Celery Worker:${NC}"
    if running_service "celery-worker"; then
        echo -e "  ${GREEN}+${NC} Running"
    else
        echo -e "  ${RED}x${NC} Not running"
    fi
}

worker_logs() {
    docker compose -f "$BACKEND_COMPOSE" logs -f celery-worker
}

# --- Celery Beat (scheduler) ---

beat_start() {
    echo -e "${GREEN}+${NC} Starting Celery beat..."
    docker compose -f "$BACKEND_COMPOSE" up -d celery-beat
    echo -e "${GREEN}+${NC} Celery beat started"
}

beat_stop() {
    echo -e "${YELLOW}x${NC} Stopping Celery beat..."
    docker compose -f "$BACKEND_COMPOSE" stop celery-beat
    echo -e "${GREEN}+${NC} Celery beat stopped"
}

beat_status() {
    echo -e "${BOLD}Celery Beat:${NC}"
    if running_service "celery-beat"; then
        echo -e "  ${GREEN}+${NC} Running"
    else
        echo -e "  ${RED}x${NC} Not running"
    fi
}

beat_logs() {
    docker compose -f "$BACKEND_COMPOSE" logs -f celery-beat
}

# --- Frontend (local pnpm) ---

frontend_cmd() {
    (cd "$FRONTEND_DIR" && ./dev.sh "$1")
}

# --- Orchestrator ---

run_backend() {
    local cmd="$1"
    case "$cmd" in
        start)   backend_start ;;
        stop)    backend_stop ;;
        restart) backend_stop; sleep 1; backend_start ;;
        status)  backend_status ;;
        logs)    backend_logs ;;
    esac
}

run_frontend() {
    local cmd="$1"
    echo -e "${BOLD}Frontend:${NC}"
    frontend_cmd "$cmd"
}

run_all() {
    local cmd="$1"
    if [ "$cmd" = "logs" ]; then
        echo -e "${RED}x${NC} Cannot tail logs from multiple services simultaneously"
        echo "Use: $0 logs backend  OR  $0 logs frontend"
        exit 1
    fi
    echo -e "${BOLD}=== Running '$cmd' on all services ===${NC}"
    echo ""
    run_backend "$cmd"
    echo ""
    run_frontend "$cmd"
}

show_overall_status() {
    echo -e "${BOLD}=== Memship Dev Environment ===${NC}"
    echo ""
    backend_status
    echo ""
    worker_status
    echo ""
    beat_status
    echo ""
    run_frontend "status"
    echo ""
    echo -e "${BOLD}Quick Commands:${NC}"
    echo "  ./scripts/dev.sh start all      - Start everything"
    echo "  ./scripts/dev.sh stop all       - Stop everything"
    echo "  ./scripts/dev.sh status         - Show this status"
    echo "  ./scripts/dev.sh logs backend   - View API logs"
    echo "  ./scripts/dev.sh logs frontend  - View frontend logs"
}


# --- Credentials & exposure ---

# The dev stack is weak on purpose. That is fine on loopback and dangerous the
# moment anything is published wider, so say so rather than assume the developer
# remembers which network they joined.
warn_if_exposed() {
    local bind="${DEV_BIND:-127.0.0.1}"
    [ "$bind" = "127.0.0.1" ] && return 0
    echo -e "${RED}${BOLD}!! DEV_BIND=$bind — the dev stack is on every interface.${NC}"
    echo -e "${YELLOW}   Fixed database password, Redis without auth, and any seeded accounts"
    echo -e "   are reachable by anyone on this network. Do not do this on a network"
    echo -e "   you do not control.${NC}"
    if has_test_accounts; then
        echo -e "${RED}${BOLD}   This database holds the e2e test accounts, whose passwords are"
        echo -e "   published in this repository. Anyone here can sign in as super admin."
        echo -e "   Run './scripts/dev.sh passwd' or reseed with 'seed demo'.${NC}"
    fi
}

has_test_accounts() {
    docker compose -f "$BACKEND_COMPOSE" exec -T db \
        psql -U memship -d memship_db -tAc \
        "select 1 from users where email = 'super@examplee6e3b1.com' limit 1" 2>/dev/null | grep -q 1
}

gen_password() {
    # Avoid characters that need quoting when a developer pastes this around.
    LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24
}

# --- Main ---

ACTION="${1:-status}"
TARGET="${2:-all}"

case "$ACTION" in
    start|stop|restart|logs)
        [ "$ACTION" = "start" ] && warn_if_exposed
        case "$TARGET" in
            backend)  run_backend "$ACTION" ;;
            frontend) run_frontend "$ACTION" ;;
            worker)
                case "$ACTION" in
                    start)   worker_start ;;
                    stop)    worker_stop ;;
                    restart) worker_stop; sleep 1; worker_start ;;
                    logs)    worker_logs ;;
                esac
                ;;
            beat)
                case "$ACTION" in
                    start)   beat_start ;;
                    stop)    beat_stop ;;
                    restart) beat_stop; sleep 1; beat_start ;;
                    logs)    beat_logs ;;
                esac
                ;;
            all)      run_all "$ACTION" ;;
            *)
                echo -e "${RED}x${NC} Invalid target: $TARGET"
                echo "Valid targets: backend, frontend, worker, beat, all"
                exit 1
                ;;
        esac
        ;;
    status)
        show_overall_status
        ;;
    passwd)
        # Thin wrapper over the same CLI every environment uses. The password goes
        # in on the environment, never in argv, so it stays out of `ps` and history.
        # Must satisfy the login schema's pattern (a dot in the domain), or the
        # account is created and can never sign in — see the note in `seed demo`.
        EMAIL="${2:-$DEV_ADMIN_EMAIL}"
        NEWPW="$(gen_password)"
        echo -e "${BLUE}i${NC} Setting the super admin password for $EMAIL..."
        if MEMSHIP_ADMIN_PASSWORD="$NEWPW" docker compose -f "$BACKEND_COMPOSE" \
                exec -T -e MEMSHIP_ADMIN_PASSWORD api \
                python -m app.cli.seed --admin-email "$EMAIL" >/dev/null; then
            echo -e "${GREEN}+${NC} Super admin: $EMAIL"
            echo -e "${GREEN}+${NC} Password:    $NEWPW"
            echo -e "${YELLOW}i${NC} Shown once — it is stored only as a hash."
        else
            echo -e "${RED}x${NC} Could not set the password. Is the API up?"
            exit 1
        fi
        ;;
    seed)
        if [ "$TARGET" = "test" ]; then
            echo -e "${BLUE}i${NC} Running setup with the fixed e2e test accounts..."
            warn_if_exposed
            docker compose -f "$BACKEND_COMPOSE" exec -it api python -m app.cli.seed --test
        elif [ "$TARGET" = "demo" ]; then
            # Same sample data as `seed test`, but nothing a stranger could look up:
            # the super admin password is generated here and the demo club generates
            # the rest. Use this unless you are running the Cypress suite.
            DEMOPW="$(gen_password)"
            echo -e "${BLUE}i${NC} Seeding a demo club with generated credentials..."
            MEMSHIP_ADMIN_PASSWORD="$DEMOPW" docker compose -f "$BACKEND_COMPOSE" \
                exec -T -e MEMSHIP_ADMIN_PASSWORD api \
                python -m app.cli.seed --admin-email "$DEV_ADMIN_EMAIL" --demo
            echo ""
            echo -e "${GREEN}+${NC} Super admin: $DEV_ADMIN_EMAIL"
            echo -e "${GREEN}+${NC} Password:    $DEMOPW"
            echo -e "${YELLOW}i${NC} Shown once — it is stored only as a hash."
        else
            echo -e "${BLUE}i${NC} Running the interactive setup..."
            docker compose -f "$BACKEND_COMPOSE" exec -it api python -m app.cli.seed
        fi
        ;;
    reset)
        echo -e "${YELLOW}x${NC} Stopping frontend..."
        (cd "$FRONTEND_DIR" && ./dev.sh stop) 2>/dev/null || true
        echo -e "${YELLOW}x${NC} Stopping all backend services (including test db)..."
        docker compose -f "$BACKEND_COMPOSE" --profile test --profile tools down -v
        docker compose -f "$BACKEND_COMPOSE" -p "$TEST_PROJECT" --profile test down
        echo -e "${GREEN}+${NC} Rebuilding and starting backend services..."
        docker compose -f "$BACKEND_COMPOSE" up -d --build
        echo -e "${BLUE}i${NC} Waiting for API to be ready (migrations + startup)..."
        sleep 3
        until curl -sf http://localhost:8003/api/v1/health > /dev/null 2>&1; do
            sleep 2
        done
        echo -e "${BLUE}i${NC} Running seed with test accounts..."
        docker compose -f "$BACKEND_COMPOSE" exec -T api python -m app.cli.seed --test
        echo -e "${GREEN}+${NC} Restarting frontend (clearing cache)..."
        (cd "$FRONTEND_DIR" && ./dev.sh restart)
        echo -e "${GREEN}+${NC} Reset complete"
        ;;
    test)
        # In the container, not on the host: the backend has no host-side
        # install step any more. `run --rm` starts db-test through depends_on
        # and builds the dev image on first use.
        #
        # db-test is removed first so every run starts on an empty database.
        # It is tmpfs, but a container started by depends_on outlives the run,
        # and the suite builds its schema with create_all — CREATE TABLE IF NOT
        # EXISTS — which never alters a table that already exists. A column
        # added to a model was invisible to the tests until someone restarted
        # the container by hand, and the failures named the column as missing
        # from the model (#274). Costs a Postgres start on tmpfs, ~2 s.
        #
        # -p scopes the whole run to this checkout's own project, so a suite
        # started from another worktree keeps its own db-test and this rm
        # cannot pull a container out from under it (#672).
        echo -e "${BLUE}i${NC} Running backend tests (container)..."
        shift
        docker compose -f "$BACKEND_COMPOSE" -p "$TEST_PROJECT" --profile test rm -sf db-test > /dev/null 2>&1 || true
        docker compose -f "$BACKEND_COMPOSE" -p "$TEST_PROJECT" --profile test run --rm tests \
            pytest "${@:-tests/}"
        ;;
    shell)
        docker compose -f "$BACKEND_COMPOSE" exec api bash
        ;;
    doctor)
        # The same health script a self-hoster runs on a server, pointed at the
        # dev stack. Everything it reads from a deployment's .env — the off-site
        # backup target, the public URLs, TLS, the session key on disk — has no
        # answer here and is reported as not checked, which is the honest result:
        # the dev stack keeps no .env beside its Compose file and its state lives
        # in named volumes. What does answer is every service's state and health,
        # the API, the database, the migrations, Redis, the worker and beat.
        shift
        "$SCRIPT_DIR/doctor.sh" --compose-file "$BACKEND_COMPOSE" "$@"
        ;;
    shelltest)
        # The deployment scripts' shell guards, in a Linux container on a copy
        # of the tree (#548). They also run natively on Linux, macOS and Git
        # Bash, but this gives CI's environment from any machine, and it is the
        # safe way to run mutate-check.sh: that rewrites the scripts it mutates,
        # and here it rewrites the copy, never the checkout.
        #
        # The copy goes in through tar on stdin rather than a bind mount, so a
        # Windows path never has to be translated. Carriage returns are stripped
        # because a checkout made before .gitattributes covered the stubs still
        # has CRLF in them.
        SHELLTEST_MODE="${2:-run}"
        case "$SHELLTEST_MODE" in
            run)    SHELLTEST_CMD="./tests/shell/run.sh" ;;
            mutate) SHELLTEST_CMD="./tests/shell/mutate-check.sh" ;;
            lint)   SHELLTEST_CMD="shellcheck -x --severity=warning scripts/*.sh && shellcheck -x --severity=warning tests/shell/*.sh" ;;
            *)
                echo -e "${RED}x${NC} Unknown shelltest mode '$SHELLTEST_MODE' (expected run, mutate or lint)"
                exit 2 ;;
        esac
        echo -e "${BLUE}i${NC} Running shell guards ($SHELLTEST_MODE) in a Linux container..."
        printf '%s\n' \
            'FROM ubuntu:24.04' \
            'RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends git openssl python3 jq iproute2 dnsutils curl ca-certificates shellcheck >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m shelltest' \
            'USER shelltest' \
            'WORKDIR /home/shelltest' \
            | docker build -q -t memship-shelltest - >/dev/null
        # .github is in the list because test-manifest-delivery.sh reads
        # deploy.yml and build-images.yml: it checks that what a deployment
        # rsyncs and what the manifest records still agree. Without it that test
        # failed here while passing natively and in CI, so the form CLAUDE.md
        # tells you to prefer was the one form that could not run the suite.
        tar -C "$REPO_ROOT" -cf - scripts tests docker-compose.yml Caddyfile .github \
            | docker run --rm -i memship-shelltest bash -c \
                "mkdir w && tar -xf - -C w && cd w && find scripts tests -type f -exec sed -i 's/\r\$//' {} + && $SHELLTEST_CMD"
        ;;
    migration)
        # Autogenerate against the running dev database. --user is the point:
        # the file lands in the bind-mounted backend/alembic/versions, and the
        # container's own uid is the image's 1001, which is not the operator on
        # every machine.
        shift
        if [ -z "$*" ]; then
            echo -e "${RED}x${NC} A message is required: $0 migration \"add foo table\""
            exit 1
        fi
        docker compose -f "$BACKEND_COMPOSE" exec --user "$(id -u):$(id -g)" api \
            alembic revision --autogenerate -m "$*"
        ;;
    e2e)
        echo -e "${BLUE}i${NC} Running Cypress E2E tests..."
        (cd "$REPO_ROOT/e2e" && pnpm test)
        ;;
    e2e:open)
        echo -e "${BLUE}i${NC} Opening Cypress GUI..."
        (cd "$REPO_ROOT/e2e" && pnpm cypress:open)
        ;;
    e2e:parallel)
        echo -e "${BLUE}i${NC} Running Cypress E2E tests in parallel..."
        (cd "$REPO_ROOT/e2e" && pnpm test:parallel)
        ;;
    *)
        echo -e "${BOLD}Memship Dev Environment Manager${NC}"
        echo ""
        echo "Usage: $0 {start|stop|restart|status|logs|seed|passwd|test|shell|doctor|migration|e2e} [backend|frontend|worker|beat|all]"
        echo ""
        echo -e "${BOLD}Commands:${NC}"
        echo "  start [target]    - Start services"
        echo "  stop [target]     - Stop services"
        echo "  restart [target]  - Restart services"
        echo "  status            - Show status of all services"
        echo "  logs [target]     - View logs (requires specific target)"
        echo "  seed              - Run the interactive setup (same on every environment)"
        echo "  seed demo         - Seed a demo club with generated credentials (prefer this)"
        echo "  seed test         - Seed the fixed e2e test accounts, published in this repo"
        echo "  passwd [email]    - Set the super admin password to a fresh generated one"
        echo "  reset             - Wipe DB, restart backend, and re-seed with test data"
        echo "  test [args]       - Run backend tests in the container (args go to pytest)"
        echo "  shell             - Open a shell in the API container"
        echo "  doctor            - Health-check the dev stack with scripts/doctor.sh"
        echo "  shelltest [mode]  - Shell guards in a Linux container: run (default), mutate, lint"
        echo "  migration \"msg\"   - Autogenerate an Alembic revision from the model changes"
        echo "  e2e               - Run Cypress E2E tests (headless)"
        echo "  e2e:open          - Open Cypress GUI (interactive)"
        echo ""
        echo -e "${BOLD}Targets:${NC}"
        echo "  backend    - API + DB + Redis + worker + beat (Docker, port 8003)"
        echo "  worker     - Celery worker only"
        echo "  beat       - Celery beat scheduler only"
        echo "  frontend   - Next.js dev server (local, port 3000)"
        echo "  all        - Both services (default)"
        echo ""
        echo -e "${BOLD}Examples:${NC}"
        echo "  $0 start all          # Start everything"
        echo "  $0 stop frontend      # Stop only frontend"
        echo "  $0 logs backend       # View API logs"
        echo "  $0 seed               # Run initial setup (interactive)"
        echo "  $0 seed demo          # Seed with generated credentials"
        echo "  $0 seed test          # Seed with the fixed e2e accounts"
        echo "  $0 passwd             # Rotate the super admin password"
        echo "  $0 reset              # Wipe DB and re-seed with test data"
        echo "  $0 test               # Run backend tests"
        echo "  $0 test tests/unit    # Run one directory"
        echo "  $0 shell              # Shell into the API container"
        echo ""
        exit 1
        ;;
esac
