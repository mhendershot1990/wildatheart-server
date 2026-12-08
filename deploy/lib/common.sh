# shellcheck shell=bash
# Helpers for deploy.sh: logging, releases, the launchd service and the health check.
# Sourced by deploy.sh, never run on its own. Written for macOS /bin/bash 3.2.

log() {
  local line
  line="$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"
  echo "$line" >&2  # stderr, so messages survive inside $(...)
  echo "$line" >>"$WAH_LOG_DIR/deploy.log"
}

die() {
  log "ERROR: $*"
  exit 1
}

# --- versions and releases ------------------------------------------------------------

# Tag vX.Y.Z (or X.Y.Z) -> release name vX.Y.Z. Releases are named after the git tag.
release_name() {
  local name="v${1#v}"
  [[ $name =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "not a release version: '$1' (want vX.Y.Z)"
  echo "$name"
}

# Release vX.Y.Z -> the server's own version string X.Y.Z (pyproject.toml, shown by /health).
app_version() { echo "${1#v}"; }

release_dir() { echo "$WAH_ROOT/releases/$1"; }

# The release a link (current|previous) points to, or nothing.
link_target() {
  if [[ -L "$WAH_ROOT/$1" ]]; then
    basename "$(readlink "$WAH_ROOT/$1")"
  fi
}

# Point a link at a release atomically: rename(2) over the old link; mv can't portably do that.
point_link() {
  local link="$WAH_ROOT/$1"
  ln -sfn "releases/$2" "$link.new" || return 1
  perl -e 'rename($ARGV[0], $ARGV[1]) or die "rename failed: $!\n"' "$link.new" "$link"
}

# The newest Alembic revision a release ships (the schema it expects).
schema_head() {
  local dir
  dir="$(release_dir "$1")"
  "$dir/.venv/bin/alembic" -c "$dir/alembic.ini" heads | awk 'NR == 1 { print $1 }'
}

# Run a command as the service user, with the server's settings file, from a directory it
# can read (the caller's may be a private temp folder).
as_service() {
  (cd "$WAH_ROOT" && "$WAH_SUDO" -u "$WAH_SERVICE_USER" env "WAH_ENV_FILE=$WAH_ENV_FILE" "$@")
}

# Run a release's wah-server CLI as the service user.
wah() {
  local release=$1
  shift
  as_service "$(release_dir "$release")/.venv/bin/wah-server" "$@"
}

# --- deploy state: which pre-migration backup belongs to which deploy ------------------

state_file() { echo "$WAH_ROOT/deploy-state/$1"; }

save_state() {  # release backup_file previous_release
  mkdir -p "$WAH_ROOT/deploy-state"
  printf 'backup=%s\nbackup_at=%s\nprevious=%s\n' "$2" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$3" \
    >"$(state_file "$1")"
}

read_state() {  # release key
  local file
  file="$(state_file "$1")"
  if [[ -f $file ]]; then
    sed -n "s/^$2=//p" "$file" | tail -n 1
  fi
}

# WAH_BACKUP_DIR from the environment, else from the server's .env (root can read it).
backup_dir() {
  local dir="${WAH_BACKUP_DIR:-}"
  if [[ -z $dir && -r $WAH_ENV_FILE ]]; then
    dir="$(sed -n 's/^WAH_BACKUP_DIR=//p' "$WAH_ENV_FILE" | tail -n 1 | tr -d '"'"'")"
  fi
  [[ -n $dir ]] || die "WAH_BACKUP_DIR is not set in $WAH_ENV_FILE"
  echo "$dir"
}

# --- the launchd service --------------------------------------------------------------

server_loaded() { "$WAH_LAUNCHCTL" print "system/$WAH_LABEL" >/dev/null 2>&1; }

stop_server() {
  if ! server_loaded; then
    log "Server $WAH_LABEL is not loaded"
    return 0
  fi
  log "Stopping $WAH_LABEL"
  "$WAH_LAUNCHCTL" bootout "system/$WAH_LABEL"
}

start_server() {
  log "Starting $WAH_LABEL"
  "$WAH_LAUNCHCTL" bootstrap system "$WAH_PLIST"
}

# --- health ---------------------------------------------------------------------------

fetch_health() {
  if [[ -r $WAH_HEALTH_CACERT ]]; then
    "$WAH_CURL" -fsS --max-time 5 --cacert "$WAH_HEALTH_CACERT" "$WAH_HEALTH_URL"
  else
    "$WAH_CURL" -fsS --max-time 5 "$WAH_HEALTH_URL"
  fi
}

# True when /health reports db_ok, the given version and the given schema revision.
health_matches() {  # app_version schema_revision
  local body
  body="$(fetch_health 2>/dev/null)" || return 1
  "$WAH_ROOT/current/.venv/bin/python" -c '
import json, sys
h = json.loads(sys.argv[1])
ok = h.get("db_ok") is True and h.get("version") == sys.argv[2]
sys.exit(0 if ok and h.get("schema_revision") == sys.argv[3] else 1)
' "$body" "$1" "$2" 2>/dev/null
}

wait_healthy() {  # release
  local version revision deadline
  version="$(app_version "$1")"
  revision="$(schema_head "$1")"
  deadline=$((SECONDS + WAH_HEALTH_TIMEOUT))
  while ((SECONDS < deadline)); do
    if health_matches "$version" "$revision"; then
      log "Healthy: version $version, schema $revision"
      return 0
    fi
    sleep "$WAH_HEALTH_INTERVAL"
  done
  log "Not healthy after ${WAH_HEALTH_TIMEOUT}s (want version $version, schema $revision)"
  return 1
}
