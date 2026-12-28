# Memship - Development Guidelines

## Project Overview

Memship is a self-hosted membership management system for professional associations, sports clubs, and similar organizations. Free software under the GNU Affero General Public License v3 (AGPL-3.0-only).

**Current version:** the latest `git tag` (`git describe --tags`) — git tags are the single source of truth; there is no VERSION file

## Where things belong

Roadmap, pre-1.0 scope discipline and strategic context live in the private
`memship-context` repo (`docs/STATUS.md`) — that is the single source, and this
file previously carried a copy of it that had already drifted.

Meeting notes, idea and proposal documents, and strategy material belong there
too — never in this repo. `docs/` here is **functional and setup documentation
only**: how memship works and how to run it. This repo is public; that one is not.

## Tech stack

- Backend: Python 3.12+ / FastAPI / SQLAlchemy 2.0 / Alembic
- Frontend: Next.js 15 / React 19 / Tailwind 4 / Shadcn/ui / next-intl / next-themes
- Database: PostgreSQL 15 (single-tenant, `CHECK (id = 1)` on organization_settings)
- Package managers: uv (Python), pnpm (frontend)
- Containerization: Docker + Docker Compose
- CI: GitHub Actions
- Registry: GitHub Container Registry (ghcr.io)

## Commands

### Dev Environment (recommended)

Full reference: [docs/en/development/local-environment.md](docs/en/development/local-environment.md).

```bash
./scripts/dev.sh start all       # Start backend (Docker) + frontend (local)
./scripts/dev.sh stop all        # Stop everything
./scripts/dev.sh status          # Show status of all services
./scripts/dev.sh logs backend    # View API logs
./scripts/dev.sh logs frontend   # View frontend logs
./scripts/dev.sh seed            # Run initial setup (interactive)
./scripts/dev.sh seed demo       # Demo club with generated credentials (prefer this)
./scripts/dev.sh passwd          # Replace the super admin password with a generated one
./scripts/dev.sh test            # Run backend tests
./scripts/dev.sh shelltest       # Shell guards in a Linux container (also: mutate, lint)
./scripts/dev.sh start backend   # Start only backend (Docker)
./scripts/dev.sh start frontend  # Start only frontend (local)
```

### Backend (containers only)

The backend never runs on the host — no `uv sync`, no virtualenv, no host Python. `backend/app`,
`backend/tests` and `backend/alembic` are bind-mounted into the containers, so edit locally and the
running code changes.

```bash
./scripts/dev.sh test                     # Full backend suite (throwaway container, tmpfs db)
./scripts/dev.sh test tests/unit -x       # Everything after `test` is passed to pytest
./scripts/dev.sh shell                    # Shell in the API container
./scripts/dev.sh migration "description"  # Autogenerate an Alembic revision
```

The API container runs `alembic upgrade head` on start, so pulled migrations apply themselves.
Inside a container use `python` / `pytest` / `alembic` directly — **never `uv run`**, which needs
write access to `/app/.venv` and fails as the non-root runtime user.

### Frontend (manual)
```bash
cd frontend
pnpm install                     # Install dependencies
./dev.sh start                   # Start dev server (background, with logs)
./dev.sh stop                    # Stop dev server
./dev.sh status                  # Check if running
./dev.sh logs                    # Tail logs
pnpm build                       # Production build
pnpm lint                        # Run linter
pnpm check:locale-parity         # es, ca, en: same files, keys and {arguments}
pnpm test:scripts                # The check scripts' own tests
```

### E2E (Cypress)
```bash
cd e2e
pnpm test:parallel:prod          # Full suite, 4 workers, production build (use this)
pnpm test:parallel               # Full suite against whatever is on :3000
pnpm cypress:run --spec 'cypress/e2e/auth/login.cy.ts'   # Single spec
```

**No workflow runs this suite, deliberately, and none is to be added.** The e2e
suite runs on a maintainer's machine before a merge and before a release, never
in CI. There is not enough infrastructure to carry runs that need a full backend
stack, a reseed and a frontend production build, so the missing job is a standing
decision rather than a gap: **do not propose adding one, do not file an issue
asking for one, and do not add an `e2e` filter to `ci.yml` to prepare for one.**
Issue #648 asked for exactly this and is closed; it stays the specification to
implement if the capacity ever exists.

What this costs is real and was accepted with eyes open: a change can break the
whole suite with every check on the pull request green, and twice it has (#629,
#632). The compensation is the practice, not a workflow. **Run the suite locally
before merging anything that touches `backend/`, `frontend/` or `e2e/`**, and
again before tagging.

**Run the full suite against a production build.** `next dev` compiles each
route on first request; with 4 workers sharing one dev server that stall pushes
navigations past their timeouts, so specs fail — or pass only on retry — and
which ones fail changes between runs. `test:parallel:prod` builds, serves, runs
and tears down. It serves the build the way the image does — the standalone
server, not `next start`, which Next refuses to combine with
`output: "standalone"` and which served a build no deployment runs (#206).

**One pool of workers, and the invariant that keeps it safe.** A spec that
mutates global `organization_settings` — a feature flag, a locale, anything on
the single `id = 1` row — is mutating state every other worker can see. The
pool is only safe while every such spec is a *monotonic enabler*:
`if aria-checked !== "true"`, click, Save, leave it on. Off-to-on cannot break
a concurrent reader, because every spec that reads those features wants them
on. The backend helps: `features` is a sparse merge, not a replace
(`settings.py:116`), so two specs enabling different flags cannot clobber each
other, and `communications.cy.ts` asserts exactly that. **Audited 2026-11-11,
re-verified 2026-11-20 and 2026-11-23; since 2026-12-03 every writer is a
monotonic enabler and the whole suite shares one pool.**

Two specs read like exceptions and are not. `settings/seat-mails-guard.cy.ts`,
added by #591, clicks a communications toggle that is on — but it enables the
three seat mails in `before`, and the switch-off it attempts is *refused by the
product*, so the flag is still on afterwards; the spec says so in its own
header. `bookings/pay-to-confirm.cy.ts`, added by #603, switches the bookings
module and the three booking mails on through the API and never off.

**A spec that switches a flag off needs a worker of its own, and until
2026-12-03 one spec did.** `roles-feature-flag.cy.ts` turned
`features.custom_roles` off inside its tests and restored it only in
`afterEach`. While it was off, the Accounts tab was gone for **every** session;
a concurrent `role-assignment.cy.ts` timed out reaching that tab and passed
only on retry (#216). So `run-parallel.sh` ran the whole `roles/` directory
serially on one pinned `cypress run` beside the pool — a cypress-parallel
thread runs one `cypress run` over its whole list, so a thread is genuine
serialisation, which is what made that a fix and not a reshuffle. Retiring the
`custom_roles` flag deleted that spec, and the pinning went with it: the
default 4 threads are now a four-way pool. If a flag-off spec ever returns, it
needs the pinned worker back, confined there alongside every spec that reads
what it touches — `run-parallel.sh`'s git history before the retirement has the
exact shape — or it will surface as an unrelated spec failing intermittently
somewhere else.

**Serialising more specs is therefore not the fix for most flakes here**, and the
five found so far prove it. All were specs asserting something only true when the
timing or the data cooperated, not races between workers. Two on 2026-11-11: one
clicked Save before a two-query form reset had applied, and one took "the first
emitted receipt" and got a credit note another spec had left in the database, which
correctly has no Send reminder button. Pinning fixes neither, because the
contaminating data outlives the spec that wrote it whatever the schedule.

The third, on 2026-11-20, makes the point sharper because **it was on the pinned
worker the whole time**. `roles-feature-flag.cy.ts` (since deleted with the flag
it exercised) toggled `custom_roles` off and
immediately on again, then asserted both tabs had returned. The switch disables
itself while the write is in flight (`roles-settings.tsx:94`,
`updateSettings.isPending`), so the second click landed on a disabled control and was
swallowed: one `PUT /api/settings` instead of two, the flag left off, and the
assertion failing on a state never reached. Pinning had protected that spec from
every other worker and did nothing about a race it ran against itself.

A spec that selects the row it needs, and that waits for the write it just made to
land, is correct under any scheduling; that is the fix direction, and #520 is the
same defect in the payments specs.

The fourth, on 2026-11-23, is the same lesson from the other side: the race was
with the data, not the worker. `registrations/eligibility-rules.cy.ts` 8.2 looked
for the seeded Summer Soccer Camp on the first page of the activities list, which
shows 20, newest first, and the camp is exactly the 20th. Any activity another
worker publishes for the length of its spec, as the #591 pay-to-confirm specs do,
pushed it to page 2. Publishing one extra activity reproduced it every time; the spec
now opens the list filtered by name.

The fifth, on 2026-12-04, is the 8.5 lesson on the billing side, and it shows a
fixed selector can still carry a racing assumption. `payment-reminders.cy.ts`
already asked for an emitted invoice — the 2026-11-11 fix — but drew a live
*activity* receipt, and the pay-to-confirm specs cancel the activity they built
in their `after` hook, which takes its receipts with it. Between the query and
the click the receipt became a Cancelled page that correctly has no Send
reminder button. The query now asks for `origin=membership`, the rows no
concurrent spec cancels, which the seed always provides.

**Current size, re-measured 2026-12-28 after the batch landed: 64 spec files,
388 tests.** #718 added `auth/locale-fallback.cy.ts` (6 tests). One clean
`test:parallel:prod` run on #717's branch with `main` merged in: **388/388 with
no screenshots**, 33:49 of spec time, **9:31 executed wall clock** (~72% saved),
workers at 99 / 81 / 102 / 106 and **within 17 seconds of each other, tied with
`793ad64` as the tightest spread recorded**.

**That run describes the shipped code exactly, not approximately**, which is worth
the one command it takes to establish. `git rev-parse 9a9fa9f^{tree}` and `git
rev-parse 703019f^{tree}` are the same hash: #719 merged as the only open PR, so
the tree the suite ran against and the tree that landed are byte-identical. A
tree comparison is the answer to "does this run still describe what we shipped" —
cheaper than re-running, and the thing that was missing from the excluded run
below.

**Pin that claim to a commit, never to `main`**, which is the mistake the first
version of this paragraph made and which it then demonstrated: it read
`main^{tree}`, and merging the paragraph changed `main`'s tree, so the sentence
documenting the check was false the moment it landed. For a figure that has to
survive later commits, compare the paths the suite actually covers —
`git diff <tested-commit> main -- e2e frontend backend`, empty here — which stays
true across any number of docs-only merges.

Earlier the same day, at 63 spec files and 382 tests: #708 added
`members/member-guardian.cy.ts` (8 tests), the first spec since 2026-12-04, and
#701 took `members/communication-preferences.cy.ts` from 3 tests to 5. Two clean
`test:parallel:prod` runs. First on `main` at `f4d1667`, which is
`v3.8.0`: **380/380 with no screenshots**, 33:34 of spec time, **9:40 executed
wall clock** (~71% saved). Then on `main` merged into #701's branch: **382/382
with no screenshots**, 32:56 of spec time, **9:22 wall clock**, workers at 95 /
103 / 82 / 102.

**A third run that day is excluded, and why it is excluded matters more than its
numbers.** It was started on #701's branch and the working tree was switched to
another branch while it ran, so it finished against a tree that never existed as
a commit — half of one branch, half of another. It reported 380 tests, 377
passing, 3 failing and 11 screenshots, and every one of those failures was
correct behaviour for the code that happened to be in the tree at the end. **A
background suite run and a branch switch cannot share a working tree.** The
screenshot filenames are what gave it away: they carried a test name that only
exists on the branch that was switched *to*. If a run has to happen while other
branches need touching, the other work goes in a linked worktree; `git rev-parse
--abbrev-ref HEAD` before reading any result is the cheap check.

**The `f4d1667` run was taken after the tag, not before it**, which is the thing
to fix rather than repeat. `v3.8.0` was tagged on 2026-12-27 and #708 touched
`backend/`, `frontend/` and `e2e/` together — exactly the batch
"**That fourth run is the one worth copying**" below says to run on the merged
result. It came back clean, so nothing was lost; the gap was in the sequence.

**Two instruments produce these numbers, and mixing them loses two tests.**
Every figure in this section is read off a cypress run. A `find` plus a static
count of `it(` declarations gives **64 files and 386** against the run's 388,
because four specs build tests inside a `forEach` that a grep cannot see. The
same +2 held at `793ad64`, where the static count was 370 against cypress's 372,
at `f4d1667`, where it was 378 against 380, and again at 382 tests, where it was
380 — four measurements, same gap.
So when re-measuring: `find` is exact for the file count, a static `it(` count
runs two low, and the run's own total is the figure to record.

Previous measurement, 2026-12-08: 62 spec files, 372 tests — unchanged
since 2026-12-04, because none of the nine merges #674 to #682 added a spec, and
`find` was re-run against this paragraph rather than trusted. Four
`test:parallel:prod` runs that day, **all 372/372 with no screenshots**: three
validating branches at 10:05, 10:34 and 10:20 wall clock with the four workers
within 27s of each other every time, then one on merged `main` at `793ad64`
after all three landed, at **9:27 wall clock, 33:44 of spec time, and a
16-second spread across the workers — the tightest recorded**. So the ~10:20
branch figures were scheduling, not growth: the spread between identical runs
still swallows the difference, as it has every time it has been measured.

**That fourth run is the one worth copying.** The three branches were each based
on `7c44281` and none contained the others, so merged `main` was a combination no
suite had run: every PR was green against yesterday's main, not against its
siblings. A batch merge therefore needs one run on the merged result, not just
one run per branch — the "again before tagging" rule above, applied at the point
the branches combine rather than at the tag. It also caught nothing, which is the
outcome to expect and no argument against doing it; the backend suite reconciled
to 3794 exactly (+4, +1 and +32 over 3757), which is how you know the merges lost
nothing.

Previous measurement, 2026-12-04: 62 spec files, 372 tests, after #653
added `members/unconfirmed-registration.cy.ts` (2 tests). Two
`test:parallel:prod` runs that day on this branch. The first reported 372/372
but left one screenshot — the fifth flake above, fixed rather than re-run. The
second, on the final code: **372/372 with no screenshots**, 32:51 of spec time
across the four-way pool, ~9:19 executed wall clock (this run's log printed no
per-worker split).

Previous measurement, 2026-12-03: 61 spec files, 370 tests, after the
`custom_roles` retirement deleted `roles/roles-feature-flag.cy.ts` (3 tests)
and the pinned worker with it. One clean `test:parallel:prod` run on the final
code, the first as a four-way pool: 7:24, 7:48, 8:08 and 8:42 across the
workers, **370/370 with no screenshots**. The roles specs that used to take the
pinned worker ~4:30 of serial time now sit inside the pool, and the spread
(1:18 over four workers) is inside what identical runs have shown before.

Previous measurement, 2026-12-01: 62 spec files, 373 tests, after #518 added
`roles/account-lock.cy.ts`. One clean `test:parallel:prod` run on the final code:
7:11, 7:15 and 7:33 on the pool workers and 4:36 on the pinned one, **373/373
with no screenshots**.

**The figure above had drifted before that run**, and the drift is worth more than
the number. It read 58 files and 348 tests from 2026-11-23, and the previous
session's journal said 59 and 368; the tree held 61 files before #518 added one.
So specs landed without anyone re-measuring, twice. If this paragraph disagrees
with `find cypress/e2e -name '*.cy.ts' | wc -l`, trust the find and fix the
paragraph: a count nobody re-takes is how the suite's real cost stops being
checked, which is the only reason these numbers are recorded at all.

Two runs that day failed before this one and neither was flakiness. The first
failed on a test added in #518 that asserted the host-only lock hint on the super
admin's own row while signed in **as** that super admin, where the self-lock rule
matches first and renders nothing; it is now signed in as an ordinary admin,
which is the caller the rule exists to stop. The second failed on
`registrations/eligibility-rules.cy.ts` 8.5, which is the fourth flake above one
step further in: choosing a *confirmed* registration is not enough, because the
pay-to-confirm specs cancel the activity they built in their `after` hook, and
`cancelActivity` is a status change rather than a delete, so the row survives as
confirmed while the activity stops being one a member may open. It now takes the
first confirmed seat whose activity still answers.

Previous measurement, 2026-11-23: 58 spec files, 348 tests, after #603 added
`bookings/pay-to-confirm.cy.ts` and `bookings/pay-to-confirm-flows.cy.ts`. Two full
`test:parallel:prod` runs that day. The first, at 57 files and 337 tests: 6:52, 8:35
and 8:52 on the pool workers and 3:09 on the pinned one; it left one screenshot, the
fourth flake above, which was fixed rather than re-run. The second, on the final
code: 6:50, 8:52 and 11:18 on the pool and 3:19 pinned, **348/348 with no
screenshots**.

The pool was not balanced that day: its slowest worker went from about seven minutes
on 2026-11-20 to over eleven, while the fastest stayed near seven, so the suite's
wall clock was set by how the specs fell to the threads rather than by their total.
**That did not persist.** The 2026-12-01 run came back at 7:11, 7:15 and 7:33, a
spread of 22 seconds over 25 more tests, so the eleven-minute worker was one
scheduling and not a trend. Worth knowing before anyone tunes the thread count off
a single run: the spread between identical runs has been wide enough to swallow the
difference every time it has been measured.
The pinned worker stayed far inside the pool through its last run, nowhere near
the critical path — the number that decided whether the pinning was still free,
until retiring the flag made the question moot.

Previous measurement, 2026-11-20: 56 spec files, 333 tests, after #591 added seven
pay-to-confirm specs. Two runs: 6:24, 6:50 and 6:50 on the pool with 3:10 pinned,
then 6:25, 6:36 and 6:44 with 2:50 pinned. The second was clean, 333/333 with no
screenshots; the first left one, explained by the third flake above.

Historical, and kept because the reasoning still holds: measured 2026-09-16 at 219
tests, three consecutive runs all **219/219 leaving no screenshots at all**, at
262.6s, 277.6s and 300.2s of spec wall clock plus the build, the pinned worker
taking 2:41–2:55 against the pool's ~4.5 minutes. Worker count was not worth tuning
off those numbers: the spread between identical runs was ~38s, wide enough to
swallow any difference a thread more or less would make. Nothing since suggests
otherwise, and the suite has grown by half in the meantime.

An earlier three-run measurement on the same day, before the pinning, also
reported no retries — and a later run on that same code left one. Three clean
runs show a race is gone; they do not show there are no others. The dev-server
comparison is older and has not been re-taken — when the suite was 167 tests it
produced ~12 retry-only passes in 68m. Treat that figure as historical and the
conclusion as current.

Every run above reused the previous run's database rather than reseeding, and
none degraded — but worker assignment shifts between runs, so a shared-state
collision may simply not have been scheduled. See #117; it is not fixed.

**`run-parallel.sh` reseeds before every run** (`seed --test --reset-club-data`,
~11s), so both `test:parallel` and `test:parallel:prod` start from the same
dataset. A reused database ages: the seed writes registration windows relative
to seed time, and weeks later they close and the eligibility specs fail on
correct behaviour (#461). This deletes the dev database's club data on every
run. `E2E_KEEP_DATA=1` skips the reseed. It resets the accumulation across runs
that #117 describes. It does not isolate workers within a run.

Retries mask all of this, so read the failure screenshots in
`cypress/screenshots/` (gitignored, overwritten each run) — a screenshot with no
"attempt N" suffix means a test failed once and passed on retry. A clean run
leaves none.

`run-parallel.sh` now enforces that rather than leaving it to be noticed. It
clears `cypress/screenshots/` before the run and fails the run if any remain,
so a retry-only pass is a non-zero exit instead of a file nobody opened. A
genuine failure keeps its own exit code. This matters because the summary and
the status agree on a pass that did not happen: the spec reports `Failing: 0`,
every worker prints "All specs passed!", and the exit code is 0.

Intermittent retry-only passes under parallel load remain a known open problem —
see issue #58, which #216 narrowed rather than closed. Treat a run that only
passes on retry as a failure to explain, not a pass.

### Docker (backend services)
```bash
cd backend/docker
docker compose up -d             # Start backend + db
docker compose --profile test up -d  # Include test db
docker compose --profile tools up -d # Include adminer
docker compose down              # Stop all
```

### Scripts
```bash
./scripts/release.sh 1.3.0       # Tag a validated commit on main → triggers image promotion
./scripts/release.sh 1.3.0 <sha> # Tag a specific validated commit
```

**After any change under `scripts/`, run both shell guards** — `./tests/shell/run.sh` and
`./tests/shell/mutate-check.sh`, or `./scripts/dev.sh shelltest` and `./scripts/dev.sh shelltest
mutate`, which run the same two in a Linux container on a copy of the tree. Prefer the
`shelltest` forms: they match CI on any machine (Git Bash skips the file-mode and symlink checks
NTFS cannot honour), and `shelltest mutate` cannot leave a mutated script in the checkout.

**`mutate-check.sh` rewrites tracked files in place.** It edits a guard in `scripts/` to prove the
tests catch it, then restores it. So it must finish, and `git status` be clean, **before anything is
staged or committed** — run it in the foreground. Backgrounding it and committing while it works
captures a mutated script: a one-character edit like `ALLOW_DOWNGRADE -eq 0` becoming `-eq 9` makes
the whole downgrade guard unreachable, reads as deliberate in a diff, and every test still passes
afterwards because the file is restored by then.

## Project Structure

```
memship/
├── CLAUDE.md                    # This file
├── README.md                    # Plus README.es.md and README.ca.md
├── LICENSE                      # AGPL-3.0-only
├── AUTHORS                      # Copyright holders
├── DCO                          # Developer Certificate of Origin
├── CONTRIBUTING.md              # Branching, versioning, release flow
├── CODE_OF_CONDUCT.md
├── SECURITY.md                  # Private vulnerability reporting
├── ACCESSIBILITY.md             # Targets, what is tested, how to report a barrier
├── docker-compose.yml           # Production stack: caddy, api, worker, beat, frontend, redis, db
├── docker-compose.quickstart.yml  # Evaluation only: fixed database password, throwaway volumes
├── Caddyfile
├── docs/                        # Product documentation only (see docs/README.md)
│   ├── getting-started/         # quickstart, installation, first-setup
│   ├── self-hosting/            # configuration, feature flags, email, backups, upgrading, troubleshooting
│   ├── admin-guide/             # ES-first, one page per feature module
│   ├── member-guide/            # ES-first, the member portal
│   ├── development/             # local-environment.md — the dev stack in full
│   └── reference/               # roles-and-permissions
├── scripts/                     # Dev and operations scripts (no Makefiles)
│   ├── dev.sh                   # Local dev: start/stop/status/logs/seed/test/shell/migration/e2e
│   ├── install.sh               # First install — writes POST-INSTALL.md on the server
│   ├── upgrade.sh               # Pulls, migrates, and refuses a downgrade
│   ├── verify-deployment.sh     # Post-deploy checks
│   ├── db-backup.sh             # Plus db-restore.sh and pull-backup.sh
│   ├── vps-bootstrap.sh         # Prepares a bare host
│   └── release.sh               # Tag a validated commit → triggers image promotion
├── tests/
│   └── shell/                   # run.sh + mutate-check.sh — guards in scripts/ (run after any change there)
├── backend/
│   ├── pyproject.toml           # Python deps (uv)
│   ├── start.py                 # Uvicorn entry point
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   │   ├── main.py              # FastAPI app
│   │   ├── core/                # Config, security, RBAC, pagination
│   │   ├── db/                  # SQLAlchemy base, session
│   │   ├── api/v1/              # API routes
│   │   │   └── endpoints/       # Including webhooks.py (POST /webhooks/{provider})
│   │   ├── domains/             # Domain modules (models, schemas, services)
│   │   │   ├── activities/      # Activities, modalities, prices, registrations, discounts, consents, attachments
│   │   │   ├── audit/           # Audit logging
│   │   │   ├── auth/            # Users, authentication
│   │   │   ├── billing/         # Receipts, concepts, mandates, remittances, payment providers, webhooks, Stripe, Redsys
│   │   │   │   └── providers/   # Payment provider adapters (Stripe, Redsys/Bizum, base)
│   │   │   ├── bookings/        # Spaces, slots, bookings, waitlist, rules
│   │   │   ├── communications/  # Announcements and member-facing messages
│   │   │   ├── custom_fields/   # Custom member profile fields
│   │   │   ├── mailing/         # Transport (SMTP/Resend), templates, delivery
│   │   │   ├── member_card/     # Digital card, QR token, scan verification
│   │   │   ├── members/         # Members, membership types, groups
│   │   │   ├── organizations/   # Organization settings, feature flags (one row, CHECK (id = 1))
│   │   │   ├── persons/         # Persons, addresses, contacts
│   │   │   ├── reminders/       # Payment reminders (the dunning run)
│   │   │   ├── reports/         # Dashboard and annual summary
│   │   │   └── shared/          # Cross-domain helpers
│   │   └── cli/                 # CLI commands (seed, demo_data)
│   ├── tests/
│   │   ├── unit/
│   │   └── integration/
│   └── docker/
│       ├── Dockerfile
│       ├── docker-compose.yml   # Dev backend: api, db, redis, worker, beat (+ test, tools profiles)
│       └── entrypoint.sh
├── frontend/
│   ├── package.json             # pnpm
│   ├── app/                     # Next.js app router
│   │   └── [locale]/            # i18n routes
│   ├── features/                # Feature modules, mirroring the backend domains
│   │   ├── activities/          # Activities, registrations, discounts, consents, attachments
│   │   ├── auth/                # Login, register, password reset
│   │   ├── bookings/            # Spaces, week calendar, slots, my-bookings
│   │   ├── communications/      # Announcements
│   │   ├── custom-fields/       # Profile field definitions
│   │   ├── groups/              # Group management
│   │   ├── mandates/            # SEPA mandates
│   │   ├── member-card/         # Card, photo upload, scan panel
│   │   ├── members/             # Member CRUD
│   │   ├── receipts/            # Receipts, online payment buttons
│   │   ├── reminders/           # Reminder configuration and history
│   │   ├── remittances/         # SEPA remittance runs
│   │   ├── reports/             # Dashboard and annual summary (Recharts)
│   │   ├── roles/               # Custom roles and account management
│   │   ├── settings/            # Organization settings, membership types
│   │   └── system/              # Instance-level screens
│   ├── components/
│   │   ├── ui/                  # Shadcn components (sidebar, sheet, dropdown-menu, avatar, skeleton, breadcrumb, etc.)
│   │   ├── entity/              # Shared entity pattern (search, pagination, detail, tabs, export)
│   │   └── layout/              # Sidebar (Shadcn collapsible), header (SidebarTrigger + theme toggle), theme-toggle
│   ├── hooks/                   # Shared hooks (use-mobile)
│   ├── lib/                     # API clients, providers, status variants
│   └── locales/                 # Translation files (es, ca, en) — parity enforced in CI (check:locale-parity)
├── e2e/                         # Cypress suite (see the E2E section above)
└── .github/
    ├── ISSUE_TEMPLATE/          # bug_report, feature_request, accessibility
    └── workflows/
        ├── ci.yml                # Tests on PRs + main
        ├── build-images.yml      # RC images (sha-<commit>, main) after CI on main
        ├── release.yml           # Promote RC → :X.Y.Z + :latest on tag push
        └── deploy.yml            # Manual workflow_dispatch — the only thing that deploys
```

## Key Conventions

### General
- No Makefiles — use scripts in `scripts/`
- Version: git tags are the single source of truth (no VERSION file). Images bake the tag in as the `APP_VERSION` build-arg/env; running from source falls back to `git describe`. Release by tagging a validated commit with `scripts/release.sh`
- Container naming: `memship-` prefix
- **Commits are authored by a human maintainer, always.** AI-assisted work ends with a plain
  `Assisted-by: Claude Code (claude-opus-5)` line — **never** `Co-Authored-By:`, which GitHub
  parses as a real contributor and lists in the repository's Insights next to the maintainers, and
  no `Claude-Session:` URL, which publishes a session link in a public repo. Transparency about the
  tooling is wanted; attribution that reads as authorship is not. The `commit-msg` hook in
  `.githooks/` enforces it (`git config core.hooksPath .githooks`, once per clone) — a human
  co-author is never stripped.

### Backend
- Database naming: `snake_case`, plural tables (e.g., `members`, `activities`)
- API routes: `/api/v1/` prefix, versioned
- Domain modules: each domain has `models.py`, `schemas.py`, `service.py`
- Auth: JWT in an HTTP-only `access_token` cookie, set by FastAPI in `_set_session_cookie`
  — the single place deciding its flags. The Next.js proxy copies the `Set-Cookie` header
  through; it does not mint the cookie. There is no bearer-token path
- Password hashing: argon2
- Update and Create schemas declare `extra="forbid"`: a field the schema will not
  write is a 422, never a silent 200 (#387, #673).
  `tests/unit/test_write_schemas_forbid.py` walks every `*Update` and `*Create`
  schema and enforces it
- Tests: pytest, integration tests use TestClient with real PostgreSQL

### Frontend
- i18n: next-intl, locales `es` (default), `ca`, `en` — never hardcode user-facing text;
  every key goes into all three with the same ICU `{arguments}` (`pnpm check:locale-parity`,
  in CI). Only a `select` a language has no use for, like gender in English, may be left out
- State: TanStack Query for server state, React Context for auth — no Redux/Zustand
- Forms: React Hook Form + Zod validation
- API: server-side fetch via `lib/api-client.ts`, client-side via `lib/client-api.ts`
- Components: Shadcn/ui copied into `components/ui/`, fully customizable
- Layout: Shadcn Sidebar (collapsible, mobile sheet) + SidebarProvider + SidebarInset
- Dark mode: next-themes (ThemeProvider, attribute="class", system default)
- Styling: Tailwind CSS 4 with OKLCH CSS variables (teal brand palette)
- Tables: use `table-compact` CSS class for tab/supporting data tables
- Navigation: `Link` and `useRouter` always come from `@/lib/i18n/routing`, never from
  `next/navigation` — the plain ones drop the locale prefix and bounce through middleware

### Entity views

Every entity in the app — members, activities, groups, spaces — is rendered by the same
two shells, assembled from `components/entity/`. A new list or detail page reuses them
rather than inventing chrome; Activities is the reference implementation.

**List** (`activities/page.tsx`):
- `h1.text-2xl.font-bold` + `<PageInfo>` + the primary action, on one row
- `<SearchInput>`, plus a status `<Select>` when the entity has states
- `<TableSkeleton>` while loading; an empty state as `div.py-8.text-center.text-muted-foreground`
- desktop `<div className="hidden md:block rounded-md border">` around the `<Table>`,
  rows `cursor-pointer` with `onClick={() => router.push(detail)}` — never an action column
  whose only job is to open the row
- mobile `<div className="space-y-3 md:hidden">` of `<Link>` cards
- `<Pagination>` when the endpoint paginates, `<ExportButton>` when an export exists

**Detail** (`activities/[id]/page.tsx`):
- `<DetailHeader>` — breadcrumbs, title, status badge, and the page-level actions.
  Destructive page-level actions are `variant="destructive"`
- `<InlineEditWrapper>` — the basic-info card. The edit form replaces the read view in
  place; an entity's own fields are never edited in a modal
- `<EntityTabs>` — everything that extends the entity. Tab tables use `table-compact`, an
  `Añadir X` button, and row-level `Editar` buttons that *do* open a `Dialog`. Pass `lazy`
  so a tab's queries wait until it is opened

Modals belong inside tabs, not on the entity itself. Lists whose endpoint returns every
row unpaginated (groups, spaces) filter client-side rather than growing a backend param.

### Documentation

`docs/` is translated per locale, and **each translated page declares the English revision it came
from** in HTML comments at the top: `<!-- source: en/... -->` and `<!-- source-hash: ... -->`. CI's
**Translation Drift** job runs `scripts/check-docs-translations.sh`, which fails when a page's
English source has changed since the hash that page declares.

**Editing an English page therefore marks its `es` and `ca` siblings stale, even when all three are
translated in the same commit**, because only the source is hashed, so the check cannot see that the
translation was updated too. The sequence is: edit the English page, translate the `es` and `ca`
siblings, then run `./scripts/check-docs-translations.sh --fix` to restamp the hashes. Without
`--fix` it reports what is stale and exits non-zero; a clean tree prints "all current".

Restamping *instead of* translating is exactly what the hash exists to catch, so never run `--fix`
to clear a red build you have not actually translated for.

### Code Style
- Python: follow existing patterns, type hints on function signatures
- TypeScript: strict mode, prefer named exports
- Both: no unnecessary comments, no dead code, no over-engineering
