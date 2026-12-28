#!/usr/bin/env bash
#
# memship — install or update a self-hosted instance on a single host.
#
# Run as the ordinary user that will own the deployment, NOT as root. That user
# needs to be in the `docker` group (scripts/vps-bootstrap.sh arranges this on a
# fresh server; on an existing box, `sudo usermod -aG docker $USER` then log out
# and back in).
#
#   ./scripts/install.sh --tag 2.2.0                      # into ./data, plain HTTP
#   ./scripts/install.sh --tag 2.2.0 --domain memship.example.com     # automatic HTTPS
#   ./scripts/install.sh --tag 2.2.0 --data-root /srv/openmemship --domain memship.example.com
#
# --tag pins the version this install runs, and every example above carries it
# because a deployment unpacked from a release tarball has no git tags to read
# one from: there, omitting it is refused rather than quietly resolved. In a git
# checkout it may be omitted, and defaults to the most recent release tag.
# Afterwards, edit IMAGE_TAG in .env and re-run, or use scripts/upgrade.sh.
#
# Safe to re-run: it never overwrites an existing .env, and re-running is how you
# pick up a new IMAGE_TAG. Everything it creates lives under one data root, so
# backing up memship means backing up that one directory.

set -euo pipefail

# Named in every refusal and in POST-INSTALL.md. A login shell sets it, but
# `env -i`, some cron setups and Git Bash do not, and under `set -u` the first
# reference would abort the install instead of the message it was building (#548).
USER="${USER:-$(id -un)}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_ROOT=""
DOMAIN=""
IMAGE_TAG=""
SKIP_DNS_CHECK=0
# Set by scripts/upgrade.sh, which is the supported way to touch an instance
# that is already running. Not for operators — see the guard below.
FROM_UPGRADE=0

die() { printf '\nError: %s\n' "$*" >&2; exit 1; }
info() { printf '  %s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf '\n!!  %s\n' "$*" >&2; }

usage() {
    # Print the whole header block, stopping at the first non-comment line, so
    # --help cannot silently truncate when the header grows.
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
    exit 0
}

while [ $# -gt 0 ]; do
    case "$1" in
        --data-root) DATA_ROOT="${2:-}"; shift 2 ;;
        --domain)    DOMAIN="${2:-}"; shift 2 ;;
        --tag)       IMAGE_TAG="${2:-}"; shift 2 ;;
        --skip-dns-check) SKIP_DNS_CHECK=1; shift ;;
        --upgrade)   FROM_UPGRADE=1; shift ;;
        -h|--help)   usage ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
done

# ---------------------------------------------------------------- preflight

step "Checking prerequisites"

[ "$(id -u)" -ne 0 ] || die "do not run this as root. Run it as the user that will own the deployment — see the header."

command -v docker >/dev/null 2>&1 || die "docker is not installed. See scripts/vps-bootstrap.sh, or https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "the Docker Compose plugin is missing. Install docker-compose-plugin from Docker's apt repository."
docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon. Is '$USER' in the 'docker' group? You must log out and back in after being added."

info "docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?'), compose plugin present"

# ---------------------------------------------------------------- data root

# Resolve the data root: --data-root wins, then an existing .env, then ./data.
ENV_FILE="$REPO_ROOT/.env"

# ------------------------------------------------------- already installed?

# This script installs. `scripts/upgrade.sh` is what touches an instance that is
# already running, and it does three things this does not: it snapshots the
# database first, it asks the new image whether a migration would refuse before
# the stack is replaced (#194), and it verifies the result afterwards. Coming in
# through here skips all three — most importantly the check, which is the
# difference between an upgrade that declines and an instance that is down.
#
# A running `db` container alongside an existing .env is the signal. A half-built
# install — .env written, nothing up — is not one, and still proceeds.
if [ "$FROM_UPGRADE" -eq 0 ] && [ -f "$ENV_FILE" ] \
        && [ -n "$(docker compose ps --quiet db 2>/dev/null)" ]; then
    CURRENT_TAG="$(grep -E '^IMAGE_TAG=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
    die "this instance is already installed and running${CURRENT_TAG:+ (}${CURRENT_TAG}${CURRENT_TAG:+)}.

  To change its version, or to re-apply configuration such as a new domain:

    ./scripts/upgrade.sh ${IMAGE_TAG:-${CURRENT_TAG:-<version>}}

  That snapshots the database, checks the release against your data before
  replacing anything, applies it and verifies the result. This script does none
  of that, so running it here would skip the check that keeps a refused
  migration from becoming downtime.

  Full procedure: docs/en/self-hosting/upgrading.md"
fi
if [ -z "$DATA_ROOT" ] && [ -f "$ENV_FILE" ]; then
    DATA_ROOT="$(grep -E '^MEMSHIP_DATA_ROOT=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
fi
DATA_ROOT="${DATA_ROOT:-$REPO_ROOT/data}"
case "$DATA_ROOT" in
    /*) ;;
    *) DATA_ROOT="$REPO_ROOT/${DATA_ROOT#./}" ;;
esac

step "Preparing $DATA_ROOT"

# The parent must be traversable by the container users (postgres runs as uid 70),
# or Postgres cannot reach its data directory and refuses to start. A 0700 home
# directory is the usual cause — which is why /srv is a better home for this than
# a user's home directory on a hardened box.
PARENT="$(dirname "$DATA_ROOT")"
if [ ! -d "$DATA_ROOT" ]; then
    mkdir -p "$DATA_ROOT" 2>/dev/null || die "cannot create $DATA_ROOT. Create it and chown it to '$USER' first:
    sudo mkdir -p $DATA_ROOT && sudo chown $USER:$USER $DATA_ROOT"
fi
[ -w "$DATA_ROOT" ] || die "$DATA_ROOT is not writable by '$USER'. Fix with: sudo chown -R $USER:$USER $DATA_ROOT"

if [ "$(stat -c '%a' "$PARENT" 2>/dev/null || echo 755)" = "700" ]; then
    warn "$PARENT is mode 0700. Containers running as other users (Postgres uses uid 70)
    cannot traverse into it, and Postgres will fail to start. Either:
      sudo chmod 0711 $PARENT
    or put the data root somewhere else, e.g. --data-root /srv/openmemship"
fi

# Redis is only the Celery broker and has no volume — losing queued tasks on a
# restart is acceptable and there is no appendonly file to keep.
for d in postgres storage celerybeat caddy/data caddy/config backups; do
    mkdir -p "$DATA_ROOT/$d"
    info "$DATA_ROOT/$d"
done

# storage/ holds uploads AND the auto-generated encryption key (secret.key). The
# backend runs as HOST_UID/HOST_GID, so what it writes here belongs to you and
# needs no sudo to read; 0770 keeps it off other local accounts. See docs/en/self-hosting/.
chmod 0770 "$DATA_ROOT/storage"
chmod 0700 "$DATA_ROOT/backups"

# ---------------------------------------------------------------- .env

step "Configuring"

gen_secret() { openssl rand -hex 32; }
# Fernet needs urlsafe base64 of exactly 32 bytes — see backend/app/core/config.py.
gen_fernet() { openssl rand -base64 32 | tr '+/' '-_'; }

# This checkout's most recent release tag, or nothing if there is none. Image
# tags carry no leading `v` (the repository tags v2.2.0, the registry publishes
# 2.2.0).
#
# Nothing reachable is the normal case on a real deployment: the documented
# install unpacks a release tarball, which carries no .git, and a shallow clone
# or a fork can be just as tagless. That used to fall back to `latest` — which
# leaves a production install tracking a moving target and, because APP_VERSION
# is baked from the tag, reporting its own version as the literal string
# "latest". Neither is what you want on a box you have to reason about, and the
# only thing standing between an operator and both was a paragraph of prose.
#
# So an empty result is refused below instead. `--tag latest` still gets you the
# old behaviour, deliberately and on the record.
default_image_tag() {
    local t
    t="$(git -C "$REPO_ROOT" describe --tags --abbrev=0 2>/dev/null || true)"
    case "$t" in
        v[0-9]*) printf '%s' "${t#v}" ;;
        [0-9]*)  printf '%s' "$t" ;;
    esac
}

if [ -f "$ENV_FILE" ]; then
    info ".env exists — leaving it alone (edit it by hand to change settings)"
else
    command -v openssl >/dev/null 2>&1 || die "openssl is required to generate secrets. Install it and re-run."

    SITE="${DOMAIN}"
    if [ -n "$DOMAIN" ]; then
        PUBLIC_URL="https://$DOMAIN"
    else
        PUBLIC_URL="http://localhost"
    fi

    # Only a fresh .env gets the resolved default. Re-running must never
    # overwrite a tag the operator pinned by hand — that is the documented
    # upgrade path, and the sed below still applies an explicit --tag.
    NEW_TAG="$IMAGE_TAG"
    if [ -z "$NEW_TAG" ]; then
        NEW_TAG="$(default_image_tag)"
    fi
    [ -n "$NEW_TAG" ] || die "--tag is required here: there is no git tag to read a version from.

  This directory has no reachable release tag, which is what a release
  tarball looks like — the documented install, and a fork or a shallow
  clone too. Earlier versions of this script quietly pinned \`latest\`
  instead. That is a moving target, and it makes the instance report its
  own version as the literal string \`latest\`, so it is no longer the
  default.

  Name the release you are installing:

    ./scripts/install.sh --tag <version>${DATA_ROOT:+ --data-root $DATA_ROOT}${DOMAIN:+ --domain $DOMAIN}

  Versions are on the releases page:
    https://github.com/marcandreuf/memship/releases

  If you really do want to track whichever images are newest, ask for it
  by name with \`--tag latest\`. No .env has been written, no secret has
  been generated and nothing has been started."

    umask 077
    cat > "$ENV_FILE" <<EOF
# Written by scripts/install.sh. Secrets below are randomly generated —
# losing them means losing access to encrypted data. Back this file up.

MEMSHIP_DATA_ROOT=$DATA_ROOT
SITE_ADDRESS=$SITE
IMAGE_TAG=$NEW_TAG

# The backend containers run as this uid/gid, so uploads written to
# \$MEMSHIP_DATA_ROOT/storage belong to you and need no sudo to read.
HOST_UID=$(id -u)
HOST_GID=$(id -g)

DB_PASSWORD=$(gen_secret)
SECRET_KEY=$(gen_secret)

# Encrypts SSO and payment-provider secrets stored in the database. Set
# explicitly so a rebuilt host can still decrypt a restored backup.
MEMSHIP_SECRET_KEY=$(gen_fernet)

APP_ENV=production
DEFAULT_LOCALE=es
FRONTEND_URL=$PUBLIC_URL
CORS_ORIGINS=$PUBLIC_URL
BACKEND_PUBLIC_URL=$PUBLIC_URL

# Email is disabled until one of these is filled in. Without it, registration,
# receipt and announcement emails are dropped silently. Fill in EITHER the
# Resend key OR the SMTP block — either transport sends every email.
#
# The sending address is left blank on purpose. It is usually on the domain
# your organisation already sends mail from, not on this site's hostname, and
# it needs your mail provider's DNS records on that domain. See "Email is a
# separate domain decision" in docs/en/self-hosting/domain-and-dns.md. SMTP_FROM
# is also Resend's sender when RESEND_FROM_EMAIL is blank.
RESEND_API_KEY=
RESEND_FROM_EMAIL=

SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
# starttls (usually port 587), ssl (usually port 465), or off.
SMTP_SECURITY=starttls

# Single sign-on (optional). A provider's button appears only once configured.
# Settings > Single sign-on overrides these, so leave them blank if you would
# rather configure SSO from the UI. The redirect URI to register with the
# provider is \$BACKEND_PUBLIC_URL/api/v1/auth/oauth/<provider>/callback.
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# APPLE_CLIENT_ID is the Services ID, not the App ID. APPLE_PRIVATE_KEY is the
# .p8 file contents on one line, with \n for the line breaks. Apple rejects
# localhost, so Sign in with Apple needs a real domain.
APPLE_CLIENT_ID=
APPLE_TEAM_ID=
APPLE_KEY_ID=
APPLE_PRIVATE_KEY=
EOF
    umask 022
    chmod 600 "$ENV_FILE"
    info "wrote .env with generated secrets (mode 600)"
    info "IMAGE_TAG=$NEW_TAG"

    # First install is the only moment these can be said usefully, and a log
    # line is the wrong place to say them: this script runs unattended from a
    # deploy pipeline, where its output is one collapsed step among hundreds of
    # lines of image pulls. So the list goes in a file on the server, which sits
    # there until somebody deals with it, and the warning below only points at it.
    #
    # No secret values here or in the file. This output can reach a public CI log.
    cat > "$REPO_ROOT/POST-INSTALL.md" <<POSTINSTALL
# memship — before this instance is really yours

Written by \`scripts/install.sh\` at first install. Nothing below can be done
for you by the installer. **Delete this file once you have worked through it.**

## 1. Copy \`.env\` off this server — do this before anything else

\`$ENV_FILE\` holds \`SECRET_KEY\` and \`MEMSHIP_SECRET_KEY\`. They were generated
here, they are never regenerated, and no other copy exists. They decrypt the
payment-provider, SSO and mail credentials stored in your database, so a
perfect database dump restored without them gives those back as unreadable
ciphertext. Uploads are in no database dump at all.

From your own machine, not from this server:

\`\`\`bash
scp -P <ssh-port> $USER@<this-host>:$ENV_FILE ~/memship-env-backup
chmod 600 ~/memship-env-backup
\`\`\`

Then put it in a password manager a second administrator can also reach. A
recovery that depends on one person's laptop stalls exactly when you need it.

## 2. Create your organization and super admin

\`\`\`bash
cd $REPO_ROOT
docker compose exec -it api python -m app.cli.seed
\`\`\`

It prompts, so it needs a terminal — keep the \`-it\`.

## 3. Set up backups, and get them off this machine

\`scripts/db-backup.sh\` dumps the database into \`$DATA_ROOT/backups\`, which is
the same disk as the database it protects. That covers a bad migration and
nothing worse.

\`scripts/push-backup.sh\` takes a fresh dump and pushes it, with \`.env\` and the
uploads, to another host over SSH or to S3-compatible storage, keeping 30 days
there. Set \`BACKUP_TARGET\` in \`.env\`, then schedule it:

\`\`\`cron
MAILTO=you@example.org
30 3 * * *  cd $REPO_ROOT && ./scripts/push-backup.sh
\`\`\`

It exits non-zero and says PUSH FAILED when a push does not complete.
\`scripts/pull-backup.sh\` is the alternative that runs on **your** machine and
pulls from this one instead.

Read \`docs/en/self-hosting/backups-and-restore.md\` before you go live, and test a
restore once. A backup you have never restored is a guess.

## 4. Configure email

Until a transport is set, registration, password-reset and receipt emails are
**dropped silently**. Fill in either the Resend key or the SMTP block in
\`.env\`, or configure it from Settings. See \`docs/en/self-hosting/email.md\`.

The installer leaves the sending address blank. Choose it before you
configure the provider: it is usually on the domain your organisation already
sends mail from (\`no-reply@myclub.org\`), not on this site's hostname, and the
provider's SPF and DKIM records go on **that** domain. A domain has one SPF
record — add the provider's \`include:\` to the one that exists rather than
publishing a second. See "Email is a separate domain decision" in
\`docs/en/self-hosting/domain-and-dns.md\`.

## Where things are

| | |
|---|---|
| Deployment | \`$REPO_ROOT\` |
| Owned by | \`$USER\` — refresh it and upgrade as this account, never as root |
| Secrets | \`$ENV_FILE\` (mode 600) |
| Data root | \`$DATA_ROOT\` |
| Address | \`${SITE:-http://localhost}\` |
| Version | \`$NEW_TAG\` |

Upgrading: refresh this directory from the release you want, then
\`./scripts/upgrade.sh <version>\`. See \`docs/en/self-hosting/upgrading.md\`.
POSTINSTALL
    chmod 644 "$REPO_ROOT/POST-INSTALL.md"

    warn "Not finished yet — read $REPO_ROOT/POST-INSTALL.md

    It lists what this installer cannot do for you, starting with the one that
    cannot be recovered later: $ENV_FILE holds SECRET_KEY and
    MEMSHIP_SECRET_KEY, generated just now, never regenerated, copied nowhere.
    Lose this host without a copy of that file and a perfect database dump
    still restores your payment-provider, SSO and mail credentials as
    unreadable ciphertext.

    The values are not printed here on purpose — this script also runs from a
    deploy pipeline whose log may be public."
fi

# Applying --domain or --tag to an existing .env, in place.
if [ -n "$DOMAIN" ]; then
    sed -i "s|^SITE_ADDRESS=.*|SITE_ADDRESS=$DOMAIN|" "$ENV_FILE"
    info "SITE_ADDRESS=$DOMAIN"

    # SITE_ADDRESS alone is not enough. Installing on plain HTTP first and adding
    # a domain later is the normal order — you cannot get a certificate before
    # DNS resolves — and these three would otherwise still say http://localhost:
    # email links would point at localhost, CORS would reject the real origin,
    # and BACKEND_PUBLIC_URL builds the SSO callback, which must match the
    # provider's registered redirect URI exactly or sign-in fails.
    for var in FRONTEND_URL CORS_ORIGINS BACKEND_PUBLIC_URL; do
        current="$(grep -E "^$var=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
        if [ "$current" != "https://$DOMAIN" ]; then
            sed -i "s|^$var=.*|$var=https://$DOMAIN|" "$ENV_FILE"
            info "$var=https://$DOMAIN (was ${current:-unset})"
        fi
    done
fi
if [ -n "$IMAGE_TAG" ]; then
    # sed changes nothing when there is no line to change, and reporting the tag
    # anyway brought the stack up on ${IMAGE_TAG:-latest} instead. An .env made
    # with `cp .env.example .env` has the line commented out, so this was
    # reachable. Backfill it, the way MEMSHIP_DATA_ROOT and HOST_UID do below.
    if grep -qE '^IMAGE_TAG=' "$ENV_FILE"; then
        sed -i "s|^IMAGE_TAG=.*|IMAGE_TAG=$IMAGE_TAG|" "$ENV_FILE"
    else
        printf 'IMAGE_TAG=%s\n' "$IMAGE_TAG" >> "$ENV_FILE"
    fi
    info "IMAGE_TAG=$IMAGE_TAG"
fi
grep -qE '^MEMSHIP_DATA_ROOT=' "$ENV_FILE" || printf 'MEMSHIP_DATA_ROOT=%s\n' "$DATA_ROOT" >> "$ENV_FILE"

# Upgrades from a pre-bind-mount install have no HOST_UID. Add it, and take
# ownership of storage/ so the now-non-root backend can still write there.
if ! grep -qE '^HOST_UID=' "$ENV_FILE"; then
    printf 'HOST_UID=%s\nHOST_GID=%s\n' "$(id -u)" "$(id -g)" >> "$ENV_FILE"
    info "added HOST_UID/HOST_GID for the non-root backend"
fi
if [ -n "$(find "$DATA_ROOT/storage" ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
    warn "$DATA_ROOT/storage contains files owned by another user — left from when the
    backend ran as root. The container cannot write them now. Fix with:
      sudo chown -R $(id -u):$(id -g) $DATA_ROOT/storage"
fi

# ---------------------------------------------------------------- DNS check

SITE_NOW="$(grep -E '^SITE_ADDRESS=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"

if [ -n "$SITE_NOW" ] && [ "$SKIP_DNS_CHECK" -eq 0 ]; then
    step "Checking DNS for $SITE_NOW"

    # Caddy validates over HTTP-01 before issuing. If the record does not resolve
    # here yet, every attempt fails and Let's Encrypt rate-limits failed
    # validations (5 per hostname per hour) — so check rather than discover.
    RESOLVED="$(getent ahostsv4 "$SITE_NOW" 2>/dev/null | awk '{print $1; exit}' || true)"
    PUBLIC_IP="$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)"

    if [ -z "$RESOLVED" ]; then
        warn "$SITE_NOW does not resolve yet.
    Create a DNS A record pointing it at this host, wait for it to propagate,
    then re-run. Starting now would burn Let's Encrypt validation attempts.
    Override with --skip-dns-check if you know what you are doing."
        die "aborting before certificate issuance would fail"
    elif [ -n "$PUBLIC_IP" ] && [ "$RESOLVED" != "$PUBLIC_IP" ]; then
        warn "$SITE_NOW resolves to $RESOLVED but this host's public IP is $PUBLIC_IP.
    If your DNS provider proxies traffic (Cloudflare's orange cloud), turn it off
    for this record — HTTP-01 validation needs to reach this box directly."
    else
        info "$SITE_NOW -> $RESOLVED (matches this host)"
    fi
else
    info "SITE_ADDRESS is empty — serving plain HTTP on :80"
fi

# ---------------------------------------------------------------- bring it up

step "Pulling images"
cd "$REPO_ROOT"
docker compose pull

step "Starting"
docker compose up -d

# Caddy's configuration is a bind-mounted file, not part of its image, so Compose
# sees nothing to change when the Caddyfile's contents change and leaves the
# container running the old one. That makes re-running this script — the
# documented way to upgrade — silently skip any proxy change a release ships,
# which is how a 2.3.0 upgrade could end up serving no security headers.
#
# Only when Caddy is part of this stack. Behind an external proxy the overlay
# parks it in a profile nobody activates, and naming a service explicitly starts
# it whatever its profile says: this line would bring Caddy up on 80/443 next to
# the operator's own proxy. `config --services` lists only the active ones.
if docker compose config --services | grep -qx caddy; then
    step "Reloading the proxy"
    docker compose up -d --force-recreate caddy
else
    info "the bundled Caddy is off (external proxy), not starting it"
fi

step "Done"
cat <<EOF

  Data root:  $DATA_ROOT
  Config:     $ENV_FILE  (contains your secrets — back it up)
  Address:    ${SITE_NOW:-http://localhost}
  Version:    $(grep -E '^IMAGE_TAG=' "$ENV_FILE" | tail -1 | cut -d= -f2-)
EOF

# Re-running is the documented way to add a domain or move IMAGE_TAG, so this is
# the normal path on an install that was seeded long ago. Telling its operator to
# "create your super admin" invites a password reset nobody asked for. Ask the
# database instead. Anything unreadable — migrations still running, db not up
# yet — falls through to printing the instructions, which is the safe default.
if docker compose exec -T db psql -U memship -d memship_db -tAc \
        'select 1 from users limit 1' 2>/dev/null | grep -q 1; then
    cat <<EOF

  This instance is already set up. To reset the super admin password:

    MEMSHIP_ADMIN_PASSWORD='...' docker compose exec -T -e MEMSHIP_ADMIN_PASSWORD \\
      api python -m app.cli.seed --admin-email you@example.org
EOF
else
    cat <<EOF

  Run the setup — it creates your super admin and your organization.
  It prompts, so keep the -it:

    docker compose exec -it api python -m app.cli.seed
EOF
fi

cat <<EOF

  Then:  docker compose ps       # check everything is up
         docker compose logs -f  # watch it start

  Upgrading later: refresh this directory from the release you want, then
                   ./scripts/upgrade.sh <version>
                   Pulling images alone is a half-upgrade: part of a release
                   ships here, beside the images — this Compose file, the
                   Caddyfile, these scripts.
                   Full procedure: docs/en/self-hosting/upgrading.md
  Backups: docs/en/self-hosting/backups-and-restore.md

EOF
