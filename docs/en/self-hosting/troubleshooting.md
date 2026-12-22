# Troubleshooting

Symptoms an operator actually hits, and what causes them. If something here is wrong or missing,
[open an issue](https://github.com/marcandreuf/memship/issues/new/choose), this page is built from real
installs, not from theory.

> **En español:** [Resolución de problemas](../../es/self-hosting/troubleshooting.md).
> **En català:** [Resolució de problemes](../../ca/self-hosting/troubleshooting.md).

First, two commands worth running before anything else:

```bash
docker compose ps                       # what is up, and what is restarting
curl -s http://localhost/api/v1/health  # {"status":"healthy","version":"2.19.0",...}
```

`version` is the image tag you are on. If it reads `latest` you are on an unpinned install and
cannot tell what is running, pin it with `./scripts/upgrade.sh <version>`, which checks the
release against your data before replacing anything. `install.sh` refuses to run against an
instance that is already up, precisely so that check is not skipped.

## The stack will not start

### `no matching manifest for linux/arm64/v8 in the manifest list entries`

The host is arm64, an Apple Silicon Mac or an arm64 server, and memship's images are published
for `linux/amd64` only. Nothing was downloaded.

The message is easy to pin on the wrong service. `docker compose pull` fetches every image at
once and abandons the whole batch as soon as one of them fails, so the rest report
`Interrupted` and the failure looks like it belongs to whichever service is named beside it.
The images that fail are always `memship-backend` and `memship-frontend`; every third-party
image in the stack already publishes arm64.

To evaluate memship on that machine anyway, take the x86 images and run them under emulation.
From the quick start's own folder:

```bash
echo "DOCKER_DEFAULT_PLATFORM=linux/amd64" >> .env
```

For a real deployment, use an x86_64 host. Publishing arm64 images is tracked in
[issue #599](https://github.com/marcandreuf/memship/issues/599).

### `failed to read .env: line 1: unexpected character`

The `.env` file is saved as UTF-16. Windows PowerShell 5.1 writes that encoding by default, so
`echo "STACK_PREFIX=..." > .env` leaves a file Compose cannot parse, and every `docker compose`
command in that folder refuses to run.

Save it again as UTF-8, or do the whole quick start inside a WSL2 shell, where the documented
commands are correct as written. A UTF-8 byte-order mark is harmless; Compose skips it.

### `Conflict. The container name "/memship-db" is already in use`

Another memship instance is already running on this host. The Compose file names its containers
explicitly, and those names are global to the Docker daemon, so a second copy collides even from a
different directory with a different data root and a different Compose project name.

```bash
docker ps -a --filter name=memship-      # find the other instance
```

Run the second instance on another host or VM. If the other one is dead and you want its name back,
`docker rm` the leftover containers.

### Containers restart in a loop, logs say permission denied

Almost always the data root. Docker creates a missing bind-mount source **as root**, and the
backend runs as your uid, so it cannot write into a directory Docker made for it:

```bash
ls -l "$MEMSHIP_DATA_ROOT"     # storage/ and celerybeat/ should be yours, postgres/ uid 70
sudo chown -R "$(id -u):$(id -g)" "$MEMSHIP_DATA_ROOT"/{storage,celerybeat,caddy,backups}
```

`postgres/` is different: mode `0700` owned by uid 70, unreadable by you. That is correct, read
the database with `./scripts/db-backup.sh`, not with `ls`.

If you are upgrading from a release where the backend ran as root, see the note in
[Upgrading](upgrading.md).

This is the data root and the uid the backend runs as. `tar` refusing to write during an upgrade
refresh is a different problem with a different cause, see
[Upgrading](#upgrading) below.

### A migration refused to run and the API will not start

After an upgrade, `verify-deployment.sh` fails and the API never answers. `docker compose ps`
shows `api` restarting, and its logs end in a report rather than a stack trace you have to
interpret:

```
Cannot normalise email addresses: 1 address(es) are held by more than one account,
differing only by case or surrounding whitespace.

  marc@example.com
    34 <Marc@Example.com> [last signed in 2026-09-01] [has a member record]
    35 <marc@example.com> [inactive] [never signed in]

Decide which account keeps each address and remove or change the others, then run
the upgrade again.
Nothing has been changed, this migration made no writes.
```

**This is deliberate, not a broken release.** Some migrations inspect the data before changing it
and stop when they find something only a person should decide about. The guard wrote nothing, so
the database is exactly as it was. **Do not restore the pre-upgrade snapshot**, there is nothing
to undo, and restoring it loses anything written since it was taken.

If the report scrolled past, read it again with:

```bash
docker compose logs api --tail 40
```

**Fix it by changing a row, not by deleting one.** Deleting the duplicate account is the obvious
move and the wrong one: `members.user_id` is `ON DELETE SET NULL`, so removing the account
detaches that person's membership and leaves no way to reconnect it, and if the account ever
triggered a billing run or created an announcement, the delete fails outright on a foreign key.

Pick the account to retire using the report's annotations, when it last signed in, whether it
holds a member record, and give it a different address:

```bash
docker compose exec -T db psql -U memship -d memship_db \
  -c "UPDATE users SET email = 'retired-35-' || email WHERE id = 35;"
```

That is reversible, touches nothing else, and satisfies the guard. Then let the migration run:

```bash
docker compose restart api
./scripts/verify-deployment.sh "$MEMSHIP_VERSION"
```

Once the instance is back, sort the duplicate out properly in **Settings → Accounts**, where you
can see both accounts and lock or re-address the one you do not want. Doing it there rather than in
SQL means the change is audited.

If the report names more accounts than you can work through quickly, note that the instance stays
down throughout, the check runs after the stack has been replaced. Moving it earlier is
[issue #194](https://github.com/marcandreuf/memship/issues/194).

### Postgres will not start on RHEL, Fedora, Rocky or AlmaLinux

SELinux. Bind mounts need relabelling, see the SELinux section of
[Installation](../getting-started/installation.md).

### `port is already allocated`

Something else holds 80 or 443:

```bash
sudo ss -ltnp | grep -E ':(80|443)\b'
```

Stop it, or set `HTTP_PORT` / `HTTPS_PORT` in `.env` and recreate. Note that automatic HTTPS needs
port 80 reachable from the internet, Let's Encrypt validates over HTTP-01.

## Upgrading

### `tar: ... Cannot utime: Operation not permitted` / `tar: ... Cannot open: File exists`

Hundreds of lines of them, one per path, mixed with `Cannot change mode to rwxr-xr-x` and
`Cannot open: Permission denied`, ending in `tar: Exiting with failure status due to previous
errors` and an exit status of 2.

The refresh command at the top of the [upgrade procedure](upgrading.md#upgrade-procedure) is being
run by an account that does not own the install directory. An install that followed the guide gives
that directory to the deploy user, and the sudo-capable account you log in with is a different one.
`tar` writes the paths it can, refuses the ones it cannot, and leaves the directory refreshed part
of the way. Which account owns it:

```bash
stat -c '%U' /srv/openmemship/app
```

**`sudo curl ... | tar` changes nothing.** `curl` is not what writes into the install directory,
`tar` is, at the other end of the pipe, and it keeps the uid of the shell that started it. The
error wall is identical.

The recovery is to become the owning account and run the refresh again:

```bash
su - deploy                        # or: sudo -iu deploy
```

If that account cannot be logged into, put `sudo` where the writing actually happens and hand the
files back afterwards:

```bash
MEMSHIP_VERSION=3.7.0
MEMSHIP_APP=/srv/openmemship/app

curl -fsSL "https://github.com/marcandreuf/memship/archive/refs/tags/v${MEMSHIP_VERSION}.tar.gz" \
  | sudo tar -xz -C "$MEMSHIP_APP" --strip-components=1
sudo chown -R deploy:deploy "$MEMSHIP_APP"
```

The `chown` is not optional. Without it the install directory is left root-owned, and the deploy
user cannot write `.env` or run the next upgrade at all.

Either way, run the refresh to completion **before** `./scripts/upgrade.sh`. A part-refreshed
directory can hold a new `docker-compose.yml` beside the previous release's `scripts/`, and the
deployment-file check in step 6 of the upgrade procedure names each file it finds that way: it
compares `docker-compose.yml`, the `Caddyfile` and every file in `scripts/` by checksum.

## It is running but I cannot reach it

**Check where you are looking from.** Every `localhost` URL in the docs is *from the server*. The
API and database are deliberately bound to `127.0.0.1`, so from your laptop only the frontend and
`/api/...` through the proxy are reachable, at the server's domain or IP.

**`ufw` does not constrain Docker.** Docker writes its iptables rules ahead of the firewall's, so a
port published on `0.0.0.0` stays internet-reachable even while `ufw` denies it. Verify from
another machine rather than trusting `ufw status`:

```bash
nmap -Pn -p 22,80,443,5433,8003 your-host
```

8003 and 5433 should be closed. If they are open, something set `API_BIND` or `DB_BIND` to
`0.0.0.0`, or added a `ports:` entry.

## HTTPS and certificates

### No certificate is issued

Caddy validates over HTTP-01, so the hostname must already resolve to this server and port 80 must
be open. `install.sh` refuses to start when DNS does not match, because failed validations are
rate-limited at 5 per hostname per hour.

### "Too many certificates already issued"

Let's Encrypt allows **5 certificates per week for the same set of hostnames**. The issued
certificate lives in `<data-root>/caddy/data`; deleting that directory, as a full teardown does,
makes the next start request a *new* certificate instead of renewing. Preserve `caddy/data` across
rebuilds, and rehearse installs without `--domain`.

### Security headers are missing after an upgrade

The `Caddyfile` is bind-mounted, so changing its contents does not change the running container's
configuration, and `docker compose up -d` sees no reason to recreate it:

```bash
docker compose ps caddy                          # "Up 3 days" after an upgrade is the tell
docker compose up -d --force-recreate caddy
curl -sI https://your-host/api/v1/health | grep -i -E 'content-security|x-frame|strict-transport'
```

Check the headers on an **API** path, not just the homepage. The frontend sets some of its own, so
`/` can look protected while every API response is bare.

## Setup and login

### `--admin-email needs the password in MEMSHIP_ADMIN_PASSWORD`

`docker compose exec` does not forward your shell's environment into the container. Name the
variable after `-e`:

```bash
MEMSHIP_ADMIN_PASSWORD='...' docker compose exec -T -e MEMSHIP_ADMIN_PASSWORD \
  api python -m app.cli.seed --admin-email you@example.org
```

### Nobody can log in / the super admin password is lost

Reset it from the host with the same command. It is deliberately the only way in, there is no
recovery through the web interface for a super admin, and every reset is written to the audit log
with no acting user, since whoever ran it had shell access.

### A member cannot sign in: "Confirm your email address before signing in"

Signing in requires a confirmed address, so an account that never followed its confirmation link
is locked out. Normally they request a new link from the sign-in page, but that needs a working
mail transport, and a mail transport that had been failing silently is the usual reason the
address was never confirmed in the first place.

Confirm it from the host instead, once you know who the person is:

```bash
docker compose exec -T api python -m app.cli.verify_email --list
docker compose exec -T api python -m app.cli.verify_email --email member@example.org
```

`--list` shows every account in this state, which is also the quickest way to tell whether your
email delivery has been broken for a while. After fixing delivery you can clear the backlog in one
go:

```bash
docker compose exec -T api python -m app.cli.verify_email --all-unverified --yes
```

That confirms addresses **without anyone proving they own them**, which is why it insists on
`--yes`. Use it when you know the accounts are genuine and the mail was the problem; use `--email`
one at a time when you are not sure.

The command never sends anything, it is for the case where sending is what is broken.

### A member says they cannot sign in and the password is right

Check whether the account is locked. A locked account is refused with the same "Invalid email or
password" everyone else gets, deliberately: telling the person at the sign-in form that an account
is locked also tells anyone else that the address is registered. So a locked account looks exactly
like a forgotten password from the outside.

An administrator sees the lock, and the reason for it, in **Settings, Accounts**, and can unlock it
there. From the host:

```bash
docker compose exec -T api python -m app.cli.lock_account --list
```

That lists every locked account with its reason and the time it was locked.

### Locking or unlocking a super admin

A super admin's account cannot be locked or unlocked through the web interface by anyone, including
another super admin. It is done from the host:

```bash
docker compose exec -T api python -m app.cli.lock_account \
  --email super@example.org --lock --reason "Handover to the new committee" --yes
docker compose exec -T api python -m app.cli.lock_account --email super@example.org --unlock
```

This is the same reasoning as the password reset above: shell access to the machine running the
instance is the one credential memship can neither grant nor revoke, so that is where authority
over the account that owns the instance belongs. An ordinary administrator holding the accounts
permission can lock other members, which is the common case, and cannot reach a super admin.

A reason is required to lock, and it is shown to administrators only, never to the person locked
out. `--yes` is required when the target is a super admin, and the command warns first if it is the
last unlocked one, because afterwards nobody can administer the instance through a browser until
you unlock it here.

### `SECRET_KEY` is still the example value

The placeholder key shipped in `.env.example` and the Compose default are published in this
repository, and they sign the session token, the member-card QR HMAC and the OAuth state. So the
server treats a placeholder as no key at all: it generates one and persists it in
`storage/session.key`, as it does when `SECRET_KEY` is empty. Nothing breaks while that file
survives. Setting the key explicitly is what lets a rebuilt host, or a lost data root, keep
working sessions:

```bash
openssl rand -hex 32
```

## Backups and restore

### A restore failed

The script leaves the API stopped on purpose. Starting it would run migrations against the
half-restored database and give you an instance that reports `"healthy"` and contains nothing.

Restore the pre-restore dump named in the failure message, not simply the newest one, which after
a second failed attempt is a copy of the already-damaged database.

### A restore says there is no terminal

The backup picker and the typed confirmation both need one. From a script or cron, name the dump
and pass `--yes`:

```bash
./scripts/db-restore.sh --confirm --yes memship_20260819_141405.sql.gz
```

### "Restore complete" but the data is gone

Releases before 2.3.0 could report success after a failed restore, `psql` ran without
`ON_ERROR_STOP`, so a corrupt or truncated dump emptied the database and still printed a green
result. Upgrade, and re-test your restores. A backup you have never restored is a guess.

## Logs

```bash
docker compose logs -f api             # backend, including migrations on startup
docker compose logs -f celery-worker   # scheduled jobs and email sending
docker compose logs -f caddy           # TLS issuance and proxying
docker compose logs --since 10m        # everything, recent
```

Celery is the component that fails quietly, if reminders or emails stop, look there first.
