---
name: deploy-server
description: Release and deploy wah-server to the studio server Mac through the GitHub pipeline — preflight checks, migration review, version tag, watch the deploy, verify health; also status and rollback. Only run when a person types /deploy-server.
disable-model-invocation: true
argument-hint: "[status | rollback [version]]"
---

# /deploy-server

> **Draft.** This skill relies on `deploy/deploy.sh`, `.github/workflows/deploy.yml` and the `wah-server` CLI. They exist and are tested locally, but have not yet run against the real server Mac, launchd or the self-hosted runner. Check every step on the first real release, then remove this note. Design: `dev-docs/09-ci-cd.md`.

Versions: the git tag and release are `vX.Y.Z`; the server reports its `pyproject.toml` version `X.Y.Z` (no `v`) in `/health`. The tag must match `pyproject.toml`, or the build job fails.

You are releasing the studio's central database server. A bad deploy can block offloads or lose data, so be careful and explicit, and stop at the first failed check.

## Hard rules — never break these

- **Never approve** the `production` environment, or any deployment review, yourself. A person approves it in GitHub.
- **Never** force-push, delete, move or re-create tags, or push to `main` directly.
- **Never** deploy from anything other than a commit on `origin/main`, and never with failing or pending CI.
- **Never** connect to the server Mac, edit the production DB, or skip or work around the pre-migration backup.
- **Never** pass `--strategy restore` to a rollback without the user explicitly confirming the data-loss warning in this session.
- If something is unclear or a check fails, **stop and report**. Don't improvise a workaround.

Tools you use: `git`, `gh`, `uv`, `curl`, all on this machine. The server URL is `https://wah-db.local`.

Read the argument: none → **Release**. `status` → **Status**. `rollback [version]` → **Rollback**.

---

## Release

### 1. Preflight (stop on any failure)

```bash
git fetch origin --tags
git status --porcelain               # must be empty
git rev-parse --abbrev-ref HEAD      # must be main
git rev-parse HEAD origin/main       # must be equal
uv lock --check
uv run alembic check                 # models and migrations in sync
gh run list --branch main --commit "$(git rev-parse HEAD)" --workflow ci.yml --json status,conclusion
```

The CI run for HEAD must be `completed` / `success`. If it's still running, offer to wait with `gh run watch`. Also run `curl -s https://wah-db.local/api/v1/health` and note the current version. If the server is currently unhealthy, tell the user before going on.

### 2. Summarize what will ship

```bash
LAST=$(git describe --tags --abbrev=0 --match 'v*')
git log --oneline "$LAST"..HEAD
git diff --name-only "$LAST"..HEAD -- migrations/
```

For each migration file in range, read it and list what it does in plain words. Flag it as **destructive** if `upgrade()` drops or renames a table or column, changes a column type, deletes or rewrites data, or its `downgrade()` is missing or marked `# irreversible`. Destructive migrations need the user to confirm explicitly, mentioning the migration by name. Remind them of the policy: drops should come one release after the code stops using the column.

### 3. Propose version and notes

- Major: breaking API change (`/api/v2`) or a destructive migration.
- Minor: new features or additive migrations.
- Patch: fixes only.

Show the proposed `vX.Y.Z` and the release notes (grouped Added / Changed / Fixed / Migrations). **Wait for the user to confirm or edit.** If `CHANGELOG.md` needs updating, that goes through a normal PR first. Don't commit to `main`.

### 4. Tag and push

```bash
git tag -a vX.Y.Z -m "vX.Y.Z" -m "<release notes>"
git push origin vX.Y.Z
```

### 5. Hand over for approval

```bash
gh run list --workflow deploy.yml --limit 1 --json databaseId,url,status
```

`deploy.yml` has three jobs: `resolve`, `build` (re-runs every CI check, builds `wah-server-vX.Y.Z.tar.gz` + `.sha256`, creates the GitHub Release) and `deploy` (self-hosted runner, waits for approval). Tell the user: *"The build is running. The deploy is waiting for approval in the `production` environment: <run URL>. Approve it in GitHub when you're ready."* Don't approve it, and don't call any API that would.

### 6. Watch

```bash
gh run watch <run id> --exit-status
```

If it fails: `gh run view <run id> --log-failed`. Summarize which step failed and what `deploy.sh` logged:
- `Pre-migration backup FAILED. Deploy stopped; nothing was changed.` → the old release is still running untouched.
- `Rolled back to vA.B.C automatically.` → the old release is back and healthy. Before the new server started, the pre-migration backup was restored (only if the schema changed); after it started, the migrations were downgraded instead, so no data was lost.
- `ROLLBACK FAILED` → the server is down or in an unknown state. Tell the user it needs a person on the server Mac (`dev-docs/06` restore runbook). Don't try to fix it from here.

### 7. Verify

```bash
curl -s https://wah-db.local/api/v1/health
```

Check that `version == X.Y.Z` (the tag without the `v`), `db_ok == true`, `schema_revision` matches the newest migration (`uv run alembic heads`), and `last_backup_at` is less than 2h old. In the run log, find the line `Pre-migration backup: <file>` and note the filename (a first install has none). The log ends with `=== deploy.completed vX.Y.Z ===` and a `status` step showing `current` and `previous`.

### 8. Report

Report the version deployed, migrations applied, the pre-migration backup file, the health result and any warnings. If the deploy failed, say what state the server is in now (rolled back automatically, or still down). Offer **Rollback** only as an option for the user to choose.

---

## Status

```bash
curl -s https://wah-db.local/api/v1/health
gh release list --limit 5
gh run list --workflow deploy.yml --limit 5 --json displayTitle,conclusion,createdAt,url
```

Report: deployed version and schema revision, health, last backup time and status, and the last 5 deploys with their results.

---

## Rollback

1. Find the current version (`/health`) and the target (argument, or the release before it: `gh release list`).
2. Compare migrations: `git diff --name-only <target>..<current> -- migrations/`.
   - **None** → explain that rollback is just a code switch, with no data loss. Use strategy `downgrade` (with no schema change `deploy.sh` only switches the code).
   - **Some, all with tested downgrades** → strategy `downgrade`. List what each downgrade removes. Warn if any of them drops a column that may already hold new data.
   - **Any irreversible** → only strategy `restore` is possible. It restores the pre-migration backup taken when the *current* release was deployed. Say plainly: *"This restores the pre-migration backup from <time>. Everything written since then (offloads, issues, metadata, proxy jobs) is lost and has to be re-done from the launcher."*
3. Get explicit confirmation of the target and the strategy.
4. Trigger it (it still needs approval in GitHub):
   ```bash
   gh workflow run deploy.yml --ref <target> -f action=rollback -f version=<target> -f strategy=<downgrade|restore>
   ```
   `--ref` must be a tag: the `production` environment only accepts deployments from tags. The target must still be on the server (`deploy.sh` keeps the last 5 releases); otherwise stop and tell the user. To redeploy an existing release instead, use `-f action=deploy -f version=<tag>` with the same `--ref`.
5. Continue from Release steps **5–8** (approval, watch, verify, report).
