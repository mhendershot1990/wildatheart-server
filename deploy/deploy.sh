#!/bin/bash
# Install, roll back or inspect wah-server releases on the server Mac (dev-docs/09).
#
#   deploy.sh install vX.Y.Z --tarball /path/wah-server-vX.Y.Z.tar.gz
#   deploy.sh rollback [vX.Y.Z] [--strategy downgrade|restore]
#   deploy.sh status
#   deploy.sh software-sync
#
# Runs as root: from the deploy workflow via sudo, or by an admin by hand. Releases are named
# after the git tag (vX.Y.Z); the server itself reports the pyproject version (X.Y.Z).
# Every path and command below can be overridden through the environment (used by the tests;
# sudo's env_reset means production always gets the defaults).
set -euo pipefail
umask 022

: "${WAH_ROOT:=/opt/wah}"
: "${WAH_SERVICE_USER:=_wahdb}"
: "${WAH_ENV_FILE:=/Library/Application Support/WildAtHeart/.env}"
: "${WAH_LOG_DIR:=/Library/Logs/WildAtHeart}"
: "${WAH_LABEL:=com.wildatheart.wah-server}"
: "${WAH_PLIST:=/Library/LaunchDaemons/com.wildatheart.wah-server.plist}"
: "${WAH_HEALTH_URL:=https://wah-db.local/api/v1/health}"
: "${WAH_HEALTH_CACERT:=/var/root/Library/Application Support/Caddy/pki/authorities/local/root.crt}"
: "${WAH_HEALTH_TIMEOUT:=60}"
: "${WAH_HEALTH_INTERVAL:=2}"
: "${WAH_KEEP_RELEASES:=5}"
: "${WAH_MIN_FREE_MB:=2048}"
: "${WAH_LAUNCHCTL:=/bin/launchctl}"
: "${WAH_SUDO:=/usr/bin/sudo}"
: "${WAH_CURL:=/usr/bin/curl}"
: "${WAH_UV:=/usr/local/bin/uv}"

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
LIB="$(dirname "$SELF")/lib"
# shellcheck source=lib/common.sh
source "$LIB/common.sh"
# shellcheck source=lib/rollback.sh
source "$LIB/rollback.sh"

usage() {
  sed -n '4,7p' "$SELF" | sed 's/^# *//' >&2
  exit 64
}

# --- install steps --------------------------------------------------------------------

verify_tarball() {
  local expected actual
  [[ -f $1 && -f $1.sha256 ]] || die "need $1 and $1.sha256"
  expected="$(awk '{ print $1; exit }' "$1.sha256")"
  actual="$(shasum -a 256 "$1" | awk '{ print $1 }')"
  [[ -n $expected && $expected == "$actual" ]] || die "sha256 mismatch for $1"
  log "Tarball sha256 OK: $actual"
}

check_disk_space() {
  local free_kb
  free_kb="$(df -Pk "$WAH_ROOT" | awk 'NR == 2 { print $4 }')"
  ((free_kb / 1024 >= WAH_MIN_FREE_MB)) || die "less than ${WAH_MIN_FREE_MB} MB free on $WAH_ROOT"
}

unpack_release() {  # release tarball
  local dir
  dir="$(release_dir "$1")"
  if [[ -e $dir ]]; then
    log "Replacing the earlier unpack of $1"
    rm -rf -- "${WAH_ROOT:?}/releases/$1"
  fi
  mkdir -p "$dir"
  tar --no-same-owner -xzf "$2" -C "$dir"
  grep -qx "version = \"$(app_version "$1")\"" "$dir/pyproject.toml" ||
    die "$2 does not contain version $(app_version "$1") (pyproject.toml)"
  log "Unpacked $1, installing dependencies"
  # only-managed: always the exact pinned Python, downloaded by the pinned uv into
  # $WAH_ROOT/python (root-owned), never whatever Python happens to be on the Mac.
  (cd "$dir" && env UV_PYTHON_INSTALL_DIR="$WAH_ROOT/python" UV_CACHE_DIR="$WAH_ROOT/uv-cache" \
    UV_PYTHON_PREFERENCE=only-managed "$WAH_UV" sync --frozen --no-dev --extra menubar)
}

# Nothing has changed yet, so a failed backup simply stops the deploy.
backup_before_migration() {  # new_release old_release
  local output file
  if [[ -z $2 ]]; then
    log "First install: no database yet, no pre-migration backup needed"
    return 0
  fi
  log "Taking the pre-migration backup"
  if ! output="$(wah "$1" backup run --kind pre_migration 2>&1)"; then
    log "$output"
    die "Pre-migration backup FAILED. Deploy stopped; nothing was changed."
  fi
  file="$(echo "$output" | sed -n 's/^Backup OK: \([^ ]*\) .*/\1/p' | tail -n 1)"
  [[ -n $file ]] || die "Could not read the backup file name from: $output"
  save_state "$1" "$file" "$2"
  log "Pre-migration backup: $file"
}

# The deploy may be the fix for a broken server, so this only warns.
warn_if_unhealthy() {  # current_release (may be empty)
  [[ -n $1 ]] || return 0
  health_matches "$(app_version "$1")" "$(schema_head "$1")" ||
    log "WARNING: $1 is not healthy before the deploy; continuing"
}

# A first install has no admins and no backups yet, so selfcheck can only warn there.
run_selfcheck() {  # release old_release
  if wah "$1" selfcheck; then
    return 0
  fi
  if [[ -n $2 ]]; then
    log "selfcheck FAILED (see the FAIL lines above)"
    return 1
  fi
  log "selfcheck reported problems (expected before the first admin and backup exist)"
}

prune_releases() {
  local current previous name count=0
  current="$(link_target current)"
  previous="$(link_target previous)"
  while IFS= read -r name; do
    [[ $name =~ ^v[0-9] ]] || continue
    count=$((count + 1))
    if ((count <= WAH_KEEP_RELEASES)) || [[ $name == "$current" || $name == "$previous" ]]; then
      continue
    fi
    log "Pruning old release $name"
    rm -rf -- "${WAH_ROOT:?}/releases/$name"
  done < <(ls -1t "$WAH_ROOT/releases")
}

cmd_install() {
  local new old tarball
  [[ $# -eq 3 && $2 == --tarball ]] || usage
  new="$(release_name "$1")"
  tarball=$3
  old="$(link_target current)"
  [[ $new != "$old" ]] || die "$new is already the current release"
  log "=== install $new (current: ${old:-none}) ==="

  verify_tarball "$tarball"
  check_disk_space
  warn_if_unhealthy "$old"
  unpack_release "$new" "$tarball"
  backup_before_migration "$new" "$old"

  stop_server
  wah "$new" migrate || roll_back_install pre_traffic "$new" "$old" "$(read_state "$new" backup)"
  log "Switching current -> $new"
  { point_link current "$new" && start_server; } ||
    roll_back_install pre_traffic "$new" "$old" "$(read_state "$new" backup)"
  { wait_healthy "$new" && run_selfcheck "$new" "$old"; } ||
    roll_back_install post_traffic "$new" "$old" ""

  [[ -z $old ]] || point_link previous "$old"
  touch "$(release_dir "$new")"  # prune keeps the most recently installed releases
  prune_releases
  log "=== deploy.completed $new ==="
}

# --- rollback and status --------------------------------------------------------------

cmd_rollback() {
  local current target="" requested="" current_head target_head strategy backup=""
  while [[ $# -gt 0 ]]; do
    case $1 in
      --strategy)
        [[ $# -ge 2 ]] || usage
        requested=$2
        shift 2
        ;;
      *)
        target=$1
        shift
        ;;
    esac
  done
  [[ -z $requested || $requested == downgrade || $requested == restore ]] || usage
  current="$(link_target current)"
  [[ -n $current ]] || die "no current release"
  target="$(release_name "${target:-$(link_target previous)}")"
  [[ -d "$(release_dir "$target")" ]] || die "release $target is not on this machine"
  [[ $target != "$current" ]] || die "$target is already the current release"

  current_head="$(schema_head "$current")"
  target_head="$(schema_head "$target")"
  strategy="$(pick_strategy "$requested" "$current_head" "$target_head")"
  if [[ $strategy == restore ]]; then
    backup="$(read_state "$current" backup)"
    [[ -n $backup ]] || die "no pre-migration backup recorded for $current"
    confirm_restore "$current" "$backup"
  fi
  log "=== rollback $current -> $target (strategy: $strategy) ==="

  stop_server
  if ! apply_strategy "$strategy" "$current" "$target" "$target_head" "$backup"; then
    log "$strategy failed; starting $current again"
    start_server || true
    die "rollback to $target failed"
  fi
  switch_and_start "$target" || rollback_failed "$target did not come up healthy"
  point_link previous "$current"
  log "=== deploy.rolled_back $current -> $target ==="
}

cmd_status() {
  echo "current:  $(link_target current)"
  echo "previous: $(link_target previous)"
  echo "releases: $(ls -1t "$WAH_ROOT/releases" 2>/dev/null | tr '\n' ' ')"
  echo "health:   $(fetch_health 2>&1 || true)"
}

cmd_software_sync() {  # pull new launcher/plugin builds onto the NAS (dev-docs/07)
  local current
  current="$(link_target current)"
  [[ -n $current ]] || die "no release is installed"
  wah "$current" software sync
}

main() {
  [[ $# -ge 1 ]] || usage
  mkdir -p "$WAH_LOG_DIR" "$WAH_ROOT/releases"
  local command=$1
  shift
  case $command in
    install) cmd_install "$@" ;;
    rollback) cmd_rollback "$@" ;;
    status) cmd_status ;;
    software-sync) cmd_software_sync ;;
    *) usage ;;
  esac
}

main "$@"
