#!/usr/bin/env bash
#
# The release image's manifest and the Deploy workflow — do they name the same
# files?
#
# upgrade.sh refuses an instance that is missing a file the image's manifest
# lists. The Deploy workflow leaves three workstation scripts off the server, so
# a manifest that lists them stops every deploy with "missing: scripts/dev.sh
# …". The two lists live in two workflow files and nothing else compares them.

# shellcheck source=tests/shell/lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

# The names each side leaves out, one per line, sorted.
not_delivered() {
    grep -oE -- "--exclude '[^']+'" "$REPO_ROOT/.github/workflows/deploy.yml" \
        | cut -d"'" -f2 | LC_ALL=C sort
}

not_in_manifest() {
    sed -n '/DEPLOYMENT_PATHS="\$(printf/,/| LC_ALL=C sort)"/p' \
        "$REPO_ROOT/.github/workflows/build-images.yml" \
        | grep -oE '! -name [^ )|]+' | awk '{print $3}' | LC_ALL=C sort
}

it "leaves out of the manifest exactly what the deploy leaves off the server"
delivered="$(not_delivered)"
listed="$(not_in_manifest)"
[ -n "$delivered" ] || fail "found no --exclude in deploy.yml; has its rsync changed?"
[ "$delivered" = "$listed" ] \
    || fail "deploy.yml skips [$(echo $delivered)], the manifest skips [$(echo $listed)]"
done_case


it "upgrades an instance that holds only what the deploy delivers"
new_sandbox up-delivered
write_env 2.13.0
for name in $(not_delivered); do rm "$SANDBOX/scripts/$name"; done
# The label as a release build writes it, from the whole repository.
skip=()
for name in $(not_in_manifest); do skip+=(! -name "$name"); done
STUB_LABEL="$(cd "$REPO_ROOT" && for f in docker-compose.yml Caddyfile \
    $(find scripts -type f "${skip[@]}" | LC_ALL=C sort); do
    printf '%s:%s ' "$f" "$(sha256sum <"$f" | cut -d' ' -f1)"
done)"
export STUB_LABEL
STUB_HEALTH_VERSION=2.14.0 run_script scripts/upgrade.sh 2.14.0
assert_status 0
assert_silent_about "missing:"
done_case

summary
