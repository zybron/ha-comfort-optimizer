#!/usr/bin/env bash
# Run the full test suite in a Python 3.14 container on an SSH host with Docker.
#
# Usage: tools/test.sh [pytest args]
#
# Settings (both required; validated, anything unusual is rejected). Set them in
# the environment, or in tools/test.local.env (git-ignored), which is sourced
# when present:
#   COMFORT_TEST_HOST  SSH host to run on ([user@]host or an SSH alias)
#   COMFORT_TEST_DIR   absolute base directory on that host, at least two
#                      levels below /mnt/ (e.g. /mnt/user/<share>/<dir>).
#                      On Unraid everything outside /mnt/ is RAM-backed. The
#                      base's parent must already exist (only the base itself
#                      and runs/ are created), and the run refuses a base on
#                      tmpfs/ramfs/rootfs, which is what a stopped array or an
#                      unmounted /mnt/user leaves behind.
#
# Each run copies the working tree (tracked plus untracked, minus .gitignore'd
# files) to its own directory COMFORT_TEST_DIR/runs/<run id> and runs pytest in
# its own named container. The image is tagged by a hash of
# requirements_test.txt + Dockerfile.test (comfort-optimizer-test:<hash>) and
# built only when that tag is missing, so runs with different requirements use
# different images. On exit (including Ctrl-C) the run directory and container
# are removed. Each run also sweeps leftovers older than 24 h: run directories
# under runs/, run containers, and images of other hashes no container uses.
# A leftover the sweep cannot delete is reported as a warning, not an error.
#
# No remote process is ever signalled. Cleanup relies on fail-closed ordering
# instead: the run directory is removed first, so a late `docker run` fails on
# its --mount source (and the remote script's `cd` fails), then the container is
# force-removed. An image build already in progress at Ctrl-C may keep running
# on the host for a while (CPU only) and starts no container. It normally tags
# no image; if it does finish and tag one, that image is identical to what a
# normal build of the same files produces. Finished layers stay in the build
# cache.
#
# Exit status:
#   0-5      pytest's own exit code, passed through
#   1 or 2   can also come from a failed setup step (docker build, file
#            transfer, remote mkdir/cd) before pytest runs; the stderr
#            message says which.
#   64       missing or invalid COMFORT_TEST_HOST / COMFORT_TEST_DIR (EX_USAGE; nothing connected)
#   78       refused on the host: base parent missing, or base on RAM (EX_CONFIG)
#   125-127  from docker (e.g. 125: image missing or run dir already removed)
#   130/143  interrupted by Ctrl-C (SIGINT) / SIGTERM
#   255      ssh failure (cannot connect or authenticate)
set -euo pipefail
export LC_ALL=C # locale-independent [A-Za-z] in validation (and stable tool output)

die() { echo "tools/test.sh: $*" >&2; exit 64; } # EX_USAGE

LOCAL_ENV="$(dirname -- "${BASH_SOURCE[0]}")/test.local.env"
# shellcheck source=/dev/null
[[ -f $LOCAL_ENV ]] && source "$LOCAL_ENV"
[[ -n ${COMFORT_TEST_HOST-} ]] || die "set COMFORT_TEST_HOST (in the environment or tools/test.local.env)"
[[ -n ${COMFORT_TEST_DIR-} ]] || die "set COMFORT_TEST_DIR (in the environment or tools/test.local.env)"
REMOTE_HOST="$COMFORT_TEST_HOST"
REMOTE_BASE="$COMFORT_TEST_DIR"

# Validate overrides before they reach any remote shell string or ssh argv.
[[ $REMOTE_HOST =~ ^([A-Za-z0-9_][A-Za-z0-9._-]*@)?[A-Za-z0-9_][A-Za-z0-9._-]*$ ]] ||
    die "COMFORT_TEST_HOST must be [user@]host, each part matching [A-Za-z0-9_][A-Za-z0-9._-]* (got '$REMOTE_HOST')"
# At least two components below /mnt/, so a bare share or pool root (/mnt/user,
# /mnt/cache) is never used and `runs` can never become a new top-level share.
[[ $REMOTE_BASE =~ ^/mnt/[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+$ ]] ||
    die "COMFORT_TEST_DIR must be an absolute path at least two levels below /mnt/ (e.g. /mnt/user/<share>/<dir>) using only [A-Za-z0-9._/-]; on Unraid everything outside /mnt/ is RAM (got '$REMOTE_BASE')"
case "$REMOTE_BASE/" in
    *//* | */./* | */../*) die "COMFORT_TEST_DIR must not contain empty, '.' or '..' components (got '$REMOTE_BASE')" ;;
esac

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10)
IMAGE="comfort-optimizer-test"
HASH_LABEL="comfort-optimizer.reqhash"
STALE_MIN=1440 # 24 h

# Unique across clients: timestamp, local PID and 30 random bits. The remote
# `mkdir` (no -p) fails on the unlikely collision, and this run then owns nothing.
RUN_ID="$(date +%Y%m%d%H%M%S)-$$-$RANDOM$RANDOM"
RUN_ID_RE='[0-9]{14}-[0-9]+-[0-9]+' # shape of RUN_ID, used by the stale sweeps
BASE_PARENT="${REMOTE_BASE%/*}"
RUNS_DIR="$REMOTE_BASE/runs"
RUN_DIR="$RUNS_DIR/$RUN_ID"
CONTAINER="$IMAGE-$RUN_ID"

cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"

# Image hash over LF-normalised content, so line endings never force a rebuild.
want_hash="$(cat requirements_test.txt Dockerfile.test | tr -d '\r' | sha256sum | cut -d' ' -f1)"
IMAGE_TAG="$IMAGE:${want_hash:0:16}"

owned=0       # set once this run has created RUN_DIR; cleanup deletes nothing otherwise
interrupted=0 # set by the INT/TERM traps themselves

# Terminate this script's own background jobs (the local ssh client; nothing
# remote). A background job ignores SIGINT, so it needs an explicit signal.
# Retried for up to 2 s: under Git Bash a signal sent while the child is still
# starting up can be lost. The job list is re-read every time, so a reaped job's
# (possibly recycled) PID is never signalled.
kill_local_jobs() {
    local pids i
    for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
        pids="$(jobs -pr)"
        [ -n "$pids" ] || return 0
        kill $pids 2>/dev/null || true
        sleep 0.1
    done
    pids="$(jobs -pr)"
    [ -z "$pids" ] ||
        echo "tools/test.sh: warning: local background job(s) $(echo $pids) did not exit" >&2
}

cleanup() {
    status=$?
    trap - EXIT INT TERM
    kill_local_jobs
    if [ "$owned" = 1 ]; then
        # Run dir first (a late `docker run` then fails on its --mount), then the
        # container; if interrupted, once more after a pause for an in-flight create.
        recheck=""
        if [ "$interrupted" = 1 ]; then
            recheck="sleep 5; docker rm -f '$CONTAINER' >/dev/null 2>&1"
        fi
        if ! "${SSH[@]}" -n -- "$REMOTE_HOST" "
            rm -rf '$RUN_DIR'
            docker rm -f '$CONTAINER' >/dev/null 2>&1
            $recheck
            [ ! -e '$RUN_DIR' ]"; then
            echo "tools/test.sh: warning: remote cleanup on $REMOTE_HOST failed;" \
                "remove $RUN_DIR and container $CONTAINER by hand" >&2
        fi
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'interrupted=1; exit 130' INT
trap 'interrupted=1; exit 143' TERM

# Files present in the working tree that git would not ignore.
list_files() {
    git ls-files -z --cached --others --exclude-standard |
        while IFS= read -r -d '' f; do
            # `if` (not `&&`) so a missing last path cannot fail the loop
            # and kill the script under `set -e -o pipefail`.
            if [ -f "$f" ]; then printf '%s\0' "$f"; fi
        done
}

# Check the base is on real storage (read-only: stat only), create at most the
# base itself and runs/, sweep leftovers older than 24 h (only run-id-shaped
# entries directly inside runs/, and run-id-named containers), then create this
# run's directory. Sweep failures only warn.
"${SSH[@]}" -n -- "$REMOTE_HOST" "
    set -e
    refuse() { echo \"tools/test.sh: refusing to run on $REMOTE_HOST: \$*\" >&2; exit 78; } # EX_CONFIG
    warn() { echo \"tools/test.sh: warning: \$*\" >&2; }
    # A stopped array or an unmounted /mnt/user leaves plain directories on
    # rootfs, which on Unraid is RAM.
    check_not_ram() {
        t=\$(stat -f -c %T \"\$1\") || refuse \"cannot stat \$1\"
        case \"\$t\" in
            tmpfs | ramfs | rootfs) refuse \"\$1 is on \$t (RAM); is the array stopped or /mnt/user unmounted?\" ;;
        esac
    }
    if [ ! -d '$REMOTE_BASE' ]; then
        [ -d '$BASE_PARENT' ] ||
            refuse \"parent directory $BASE_PARENT does not exist; create it by hand if intended (is the array stopped or /mnt/user unmounted?)\"
        check_not_ram '$BASE_PARENT'
        # A concurrent first run may have created it meanwhile.
        mkdir '$REMOTE_BASE' || [ -d '$REMOTE_BASE' ]
    fi
    check_not_ram '$REMOTE_BASE'
    mkdir -p '$RUNS_DIR'
    find '$RUNS_DIR' -mindepth 1 -maxdepth 1 -regextype posix-extended \
        -regex '$RUNS_DIR/$RUN_ID_RE' -mmin +$STALE_MIN -exec rm -rf {} + ||
        warn 'could not remove some run directories older than 24 h under $RUNS_DIR'
    now=\$(date +%s)
    stale=\$(docker ps -aq --filter 'name=^$IMAGE-$RUN_ID_RE\$') ||
        warn 'could not list old run containers'
    for c in \$stale; do
        created=\$(docker inspect -f '{{.Created}}' \"\$c\" 2>/dev/null) || continue
        ts=\$(date -d \"\$created\" +%s 2>/dev/null) || continue
        if [ \$(( now - ts )) -gt $((STALE_MIN * 60)) ]; then
            docker rm -f \"\$c\" >/dev/null || warn \"could not remove old run container \$c\"
        fi
    done
    docker image prune -a -f --filter 'label=$HASH_LABEL' --filter 'label!=$HASH_LABEL=$want_hash' --filter 'until=24h' >/dev/null ||
        warn 'could not prune old test images'
    mkdir '$RUN_DIR'"
owned=1

# Stream the tree into the fresh run directory (no stale files possible).
# `tar -x -m` skips restoring mtimes (avoids clock-skew "time stamp in the future" noise).
list_files | tar -c --null -T - -f - |
    "${SSH[@]}" -- "$REMOTE_HOST" "tar -x -m -C '$RUN_DIR'"

# Quote pytest args for the remote shell.
pytest_args=""
if [ "$#" -gt 0 ]; then
    pytest_args="$(printf '%q ' "$@")"
fi

# Run in the background and `wait`, so INT/TERM interrupt us immediately and the
# cleanup trap runs instead of waiting for pytest to finish.
"${SSH[@]}" -- "$REMOTE_HOST" bash -s <<EOF &
set -euo pipefail
cd '$RUN_DIR'
if ! docker image inspect '$IMAGE_TAG' >/dev/null 2>&1; then
    echo "Building $IMAGE_TAG (requirements changed)..." >&2
    docker build --label '$HASH_LABEL=$want_hash' -t '$IMAGE_TAG' -f Dockerfile.test . >&2
fi
# --mount (not -v) fails if cleanup already removed the run directory;
# --pull=never so a missing tag can never trigger a registry pull.
docker run --rm --pull=never --name '$CONTAINER' -e PYTHONDONTWRITEBYTECODE=1 \
    --mount 'type=bind,source=$RUN_DIR,target=/src' '$IMAGE_TAG' \
    pytest -p no:cacheprovider $pytest_args
EOF
rc=0
wait "$!" || rc=$?
exit "$rc"
