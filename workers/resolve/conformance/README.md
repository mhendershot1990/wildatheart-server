# Resolve job conformance cases

The headless worker (Python, `workers/resolve`) and the headed worker (TypeScript, in the Resolve plugin) are two implementations of the same Resolve job rules ([dev-docs/10](../../../../dev-docs/10-resolve-jobs.md)). Each file in `cases/` describes one job: the job spec input, the Resolve state before the job, and what must be true afterwards. Both implementations run every case against their own fake Resolve. The Python runner is `tests/conformance.py` with `tests/test_conformance.py`.

Expected values were worked out by hand from the rules, not copied from either implementation. Each case's `description` shows the arithmetic.

## Case file

```jsonc
{
  "name": "short title",
  "description": "what the case proves, with the arithmetic behind the expected frames",
  "job": { /* a job spec, exactly as the server sends it (see ../README.md#job-spec) */ },
  "resolve": { /* starting state, below */ },
  "expect": { /* assertions, below; only the keys present are checked */ }
}
```

### Placeholder

`{out}` in the **job** is a scratch directory. The runner replaces it with a real temporary directory before running, and swaps it back to `{out}` in the observed values. `expect` always uses `{out}` literally.

### `resolve`: starting state

| Key | Meaning |
|---|---|
| `databases` | `[{DbType, DbName}]` known to the project manager. `Disk`/`Local Database` always exists. |
| `current_database` | `{DbType, DbName}` Resolve is on at the start. Default `Disk`/`Local Database`. |
| `folders` | Extra project-manager folder paths that exist (`"Podcasts/CAP"`). |
| `projects` | Local projects: `{database?, folder, name, timeline_rate, bins, timelines, render_presets}`. `database` defaults to the current one. |
| `cloud_projects` | Cloud projects that `LoadCloudProject` can find: `{name, timeline_rate, bins, timelines, render_presets}`. |
| `…bins` | `{"bin/path": ["/abs/file", …]}`: bins, and clips already in them. A bin and every bin above it exist before the job. |
| `…timelines` | `[{name, bin}]`: timelines that exist before the job. The job must never edit these. |
| `…render_presets` | Names of render presets Resolve already has. |
| `…timeline_rate` | The project's `timelineFrameRate` setting, e.g. `"25"` or `"29.97 DF"`. Default `"24"`. |
| `new_project_timeline_rate` | Rate of projects the job creates. Default `"24"`. |
| `preset_files` | `{"/abs/preset.xml": "Preset Name"}`: what `ImportRenderPreset(path)` adds. |
| `missing_files` | Paths that `ImportMedia` silently skips (file Resolve can't import). |
| `media_frames` | `{"/abs/file": frames}`: the `Frames` clip property. The runner also fills it from every spec clip's `duration_frames`. |

### Fake Resolve behaviour both implementations must share

- **Constants.** `resolve.CLOUD_SETTING_*`, `CLOUD_SYNC_*`, `AUDIO_SYNC_*` are strings equal to their own names; `AUDIO_SYNC_CHANNEL_AUTOMATIC` is `-1` and `AUDIO_SYNC_CHANNEL_MIX` is `-2`. Settings dicts in `expect` are keyed by those names.
- **Databases.** `SetCurrentDatabase` closes the current project. It fails for a database that isn't in `databases`.
- **ImportMedia** imports into the current media-pool folder and returns the new items, leaving out `missing_files`. A file ending `.wav/.bwf/.aif/.aiff/.mp3` is audio; anything else is video.
- **AutoSyncAudio** returns true when the list has at least one video and one audio item.
- **Timelines.**
  - `CreateEmptyTimeline` creates the timeline in the current folder, makes it current and returns it; it returns nothing if the name is taken.
  - A new timeline has 1 video and 1 audio track, named `V1`/`A1`, and starts at `01:00:00:00`.
  - `GetStartFrame()` is the start timecode in frames at the timeline rate (frames since `00:00:00:00`).
- **AppendToTimeline.**
  - With clip-info dicts, it places the item at `recordFrame` on track `trackIndex`: a video track for `mediaType` 1 or absent, an audio track for 2. It returns `[]` if the track doesn't exist or the item would overlap another on that track.
  - With bare media-pool items, it appends each to the end of video track 1, as one item with `mediaType` null.
  - `endFrame` is inclusive. An item's `GetEnd()` is `recordFrame + endFrame - startFrame + 1`.
- **Render.**
  - `AddRenderJob` snapshots the current timeline, the loaded preset, the render mode and the render settings.
  - `StartRendering` completes every job and writes `TargetDir/CustomName.mov`.
  - `IsRenderingInProgress` is true once after starting, then false.
  - `SetRenderSettings` rejects keys other than `SelectAllFrames`, `MarkIn`, `MarkOut`, `TargetDir` and `CustomName`.
- **Edits.** Every mutating call on a timeline that existed before the job (`SetStartTimecode`, `AddTrack`, `SetTrackName`, `SetClipsLinked`, `AppendToTimeline` while it's current) is a **violation**.

### `expect`: assertions

Only the listed keys are compared, with two exceptions. Violations must always be empty. And `must_call` / `must_not_call` are checked whenever they're present. Clip file paths in observed values are replaced by the spec clip `id` before comparing. **Lists of strings compare as sets.** Every other list keeps its order.

| Key | Observed value |
|---|---|
| `status` | `completed` \| `completed_with_errors` \| `failed` |
| `flags` | `{item id: [flags]}` over all steps, deduplicated. Items without flags are left out. Flags: `no_timecode`, `no_audio_match`. |
| `project` | The open project after the job: `{kind: "local", name, folder, database: {DbType, DbName}}` or `{kind: "cloud", name}` |
| `cloud_settings` | Every settings dict passed to `LoadCloudProject`/`CreateCloudProject`, in call order |
| `bins_created` | Paths of media-pool bins the job created (every level) |
| `clips_per_bin` | `{bin path: [clip ids]}` for every bin holding clips after the job |
| `imported` | Clips the job imported (as opposed to reused) |
| `audio_sync` | `[{items: [ids], settings: {…}}]`, one per `AutoSyncAudio` call |
| `timelines` | Timelines the job **created**, in creation order: `{name, bin, start_timecode, tracks: {video: [{name, items}], audio: [...]}, links}`. Tracks are in index order. Each item is `{clip, recordFrame, startFrame, endFrame, mediaType}`, ordered by `recordFrame`. `links` is a list of `[clip ids]` per `SetClipsLinked` call. |
| `render_jobs` | Queued jobs in order: `{timeline, preset, mode, status, …render settings}` |
| `preset_imports` | Paths passed to `ImportRenderPreset` |
| `proxy_links` | `{clip id: proxy path}` from `LinkProxyMedia` |
| `must_call` | Call names (`"ProjectManager.CreateProject"`, …) that must appear in the call log |
| `must_not_call` | Call names that must not appear |

Call names in the log: `ProjectManager.{SetCurrentDatabase, CreateFolder, LoadProject, CreateProject, LoadCloudProject, CreateCloudProject, SaveProject}`, `MediaPool.{AddSubFolder, ImportMedia, AutoSyncAudio, CreateEmptyTimeline}`, `Project.{LoadRenderPreset, AddRenderJob, StartRendering}`, `Resolve.ImportRenderPreset`, `MediaPoolItem.LinkProxyMedia`, and `Timeline.<method> on <name>` for timeline edits.

## Cases

| File | Covers |
|---|---|
| 01 | Two cameras, one recorder (primary): bins, sync, per-camera tracks, linked audio, start TC |
| 02 | Two recorders, `audio_sources: all`: per-recorder audio tracks, earliest start includes audio |
| 03 | Two recorders, `primary`: only the primary is synced |
| 04 | Clip without timecode: imported, not synced, not placed, `no_timecode` |
| 05 | Clip without audio match: `no_audio_match`, still placed |
| 06 | 29.97 drop-frame record frames and `;` start timecode |
| 07 | Rebuild creates `_v02`, existing timeline untouched, nothing re-imported |
| 08 | Clips already in their bin are reused |
| 09 | Local open: switch database, create folders and project |
| 10 | Cloud open: load existing, sync mode `none` |
| 11 | Cloud open: create missing (collab, `proxy_only`) |
| 12 | Render per clip: preset import fallback, render timeline, mark in/out, `LinkProxyMedia` |
| 13 | Render the day timeline whole with an existing preset |
| 14 | Audio with `sync: false` is only imported; a render with `clips` renders only those |
