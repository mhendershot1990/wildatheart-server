# shellcheck shell=bash
# Going back to an earlier release: used by `deploy.sh rollback` and by a failed install.
# Sourced by deploy.sh after common.sh.

# Restore a pre-migration backup with the code of the release we are going back to,
# so the restored schema is one that release understands. The server must be stopped.
restore_backup() {  # release_to_run backup_file
  local path
  path="$(backup_dir)/$2" || return 1
  log "Restoring pre-migration backup $2 (using $1)"
  wah "$1" restore "$path"
}

# Undo the newer release's migrations with its own Alembic scripts (the older one lacks them).
downgrade_schema() {  # newer_release target_revision
  local dir
  dir="$(release_dir "$1")"
  log "Downgrading schema to $2 (using $1's migrations)"
  as_service "$dir/.venv/bin/alembic" -c "$dir/alembic.ini" downgrade "$2"
}

switch_and_start() {  # release
  log "Switching current -> $1"
  point_link current "$1" && start_server && wait_healthy "$1"
}

# A failed install. Before the new server started nobody can have written to the new schema,
# so the pre-migration backup is restored; after it started, data may exist, so downgrade.
# Either is needed only if the schema changed. Always exits non-zero.
roll_back_install() {  # failed_stage(pre_traffic|post_traffic) new_release old_release backup
  local stage=$1 new=$2 old=$3 backup=$4 old_head
  log "Install of $new FAILED ($stage)"
  [[ -n $old ]] || die "First install failed; there is no earlier release to go back to"
  stop_server || log "Could not stop the server; trying to roll back anyway"
  old_head="$(schema_head "$old")"
  if [[ $old_head != "$(schema_head "$new")" ]]; then
    if [[ $stage == pre_traffic ]]; then
      restore_backup "$old" "$backup" || rollback_failed "restore of $backup failed"
    else
      downgrade_schema "$new" "$old_head" || rollback_failed "downgrade to $old_head failed"
    fi
  fi
  switch_and_start "$old" || rollback_failed "$old did not come back healthy"
  log "Rolled back to $old automatically. Install of $new failed."
  exit 1
}

rollback_failed() {
  log "ROLLBACK FAILED: $*. The server needs manual attention (dev-docs/06 restore runbook)."
  exit 2
}

# Show what a restore loses and, when a person is at the terminal, make them confirm.
confirm_restore() {  # release_whose_backup backup_file
  log "WARNING: strategy 'restore' puts back $2, taken $(read_state "$1" backup_at)"
  log "WARNING: everything written since that backup is LOST and must be re-done."
  [[ -t 0 ]] || return 0  # from the workflow: the production approval is the confirmation
  local answer
  read -r -p "Type 'restore' to continue: " answer
  [[ $answer == restore ]] || die "Rollback cancelled"
}

# How to get from one release's schema to another's. An explicit restore is always honoured
# (it can also undo bad data); otherwise the same schema needs only a code switch.
pick_strategy() {  # requested current_head target_head
  if [[ $1 == restore ]]; then
    echo restore
  elif [[ $2 == "$3" ]]; then
    echo switch
  else
    echo downgrade
  fi
}

# Bring the database to the target release's schema. The server must be stopped.
apply_strategy() {  # strategy current target target_head backup
  case $1 in
    switch) log "Same schema in $2 and $3: code switch only, no data change" ;;
    downgrade) downgrade_schema "$2" "$4" ;;
    restore) restore_backup "$3" "$5" ;;
  esac
}
