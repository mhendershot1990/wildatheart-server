# wah-resolve-worker

The **headless Resolve worker**: a Python library that runs "Resolve job" steps (`open_project`, `import`, `sync_audio`, `build_timeline`, `render`) inside DaVinci Resolve Studio. Design: [`dev-docs/10-resolve-jobs.md`](../../../dev-docs/10-resolve-jobs.md). Resolve is the transcoder; nothing here runs ffmpeg.

Two commands: `wah-resolve-run` runs one job spec (a JSON file) against the local Resolve, and `wah-resolve-worker` claims jobs from the wah-server and runs them (see [The job loop](#the-job-loop)). The headed path (an editor's open Resolve) is a separate TypeScript implementation inside the Resolve plugin. Both run the same [conformance cases](conformance/README.md).

## Python version

Python **3.14** (`.python-version` 3.14.7, the same as the server). Resolve's README asks for "Python >= 3.6 64-bit". `fusionscript.so` (Resolve 20.2) is a universal CPython extension that doesn't link a particular libpython, and it imports cleanly under 3.14.7, so there's no reason to drop to an older Python.

## Try it against your Resolve

1. **Resolve Studio** running on this Mac. In **Preferences → System → General**, set **External scripting using** to **Local**, then restart Resolve.
2. Headless (no UI) instead: quit Resolve, then start it with `-nogui`:
   ```bash
   "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/MacOS/Resolve" -nogui &
   ```
   Scripting works the same way. Stop it with `kill` or from a script with `resolve.Quit()`.
3. Copy `job.example.json`. Point `clips[].path` / `audio_clips[].path` at real media, set each clip's `timecode`, `fps` and `duration_frames`, and set the preset name, preset XML path and output paths. The example creates a **test project** `CAP_WAH_Test` in the project-manager folder `WAH Tests` of the `Local Database`, so it can't touch a real project.
4. Check the plan (this never calls Resolve), then run it:
   ```bash
   cd workers/resolve
   uv run wah-resolve-run my-job.json --dry-run
   uv run wah-resolve-run my-job.json        # prints the JobResult JSON; exit 0 completed, 1 with errors, 2 couldn't run
   ```

The module is found the way Resolve's own `python_get_resolve.py` example does it. First `import DaVinciResolveScript` from `PYTHONPATH`. If that fails, `$RESOLVE_SCRIPT_API/Modules/DaVinciResolveScript.py`, or the platform default (`/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting` on macOS). That module finds `fusionscript` itself, using `RESOLVE_SCRIPT_LIB` or the default install path.

## Layout

```
src/wah_resolve/
  api.py            typed Protocols for the Resolve API surface used (README functions only)
  session.py        ResolveSession: locate DaVinciResolveScript, connect, constants
  spec.py           job spec dataclasses + parse_job (what the server will send)
  timecode.py       pure timecode maths (DF 29.97/59.94, retiming between rates)
  layout.py         pure day-timeline layout (tracks per camera/recorder, record frames)
  clipinfo.py       usable timecode, clip length, audio selection, overlap
  bins.py           media-pool bins: find/create bin path, find clip by path, import
  naming.py         name templates, _v02 versioning, find timeline by name
  timeline_write.py create a new timeline, add tracks, AppendToTimeline, link
  render_queue.py   presets (Load → Import fallback), render jobs, polling, output file
  steps/            open_project, import_media, sync_audio, build_timeline, render
  runner.py         run_job: steps in order, stop at the first failing step, SaveProject
  plan.py, cli.py   --dry-run plan and the wah-resolve-run command
  server.py         the server's worker API over urllib (claim, heartbeat, steps, items, outputs, complete)
  server_job.py     claimed JobDetail -> job spec (item uuids become clip ids)
  presets.py        preset XML from the server, cached; force_import when its sha256 changed
  outputs.py        ask the server where each render goes; what to report once written
  reporting.py      step and item reports; heartbeat.py: side-thread heartbeat, cancel
  jobrun.py, worker.py, worker_cli.py   one claimed job; the loop; the wah-resolve-worker command
tests/fake/         in-memory fake Resolve (recorded calls, never-edit-existing violations)
conformance/        language-neutral JSON cases shared with the TypeScript plugin
```

Each step is `fn(session, job, options, state) -> StepResult`. A `StepResult` holds per-item rows (`id`, `status` ok|skipped|failed, `flags`, `detail`, `output`) and step `info`. `JobState` carries the opened project, media-pool items by clip id and the new timeline from one step to the next. Errors that stop the job (`StepError`, bad spec or options, Resolve unreachable) end the run with a failed step. Per-item failures give `completed_with_errors`.

## Job spec

```jsonc
{
  "id": "…", "project_code": "CAP", "project_root": "/Volumes/NAS/Projects/CAP",
  "session": "D03", "date": "2026-12-10",            // one shoot day per job
  "resolve_project": {                                 // resolve_projects row, resolved for this worker
    "kind": "local" | "cloud", "project_name": "…", "create_if_missing": false,
    "db_type": "Disk" | "PostgreSQL", "db_name": "…", "db_ip": null, "folder_path": "Podcasts/CAP",   // local
    "cloud_media_path": "/Volumes/LucidLink/CAP", "cloud_sync_mode": "none", "cloud_is_collab": false   // cloud
  },
  "clips": [{"id", "path", "folder", "camera", "roll", "timecode", "fps", "duration_frames"}],
  "audio_clips": [{"id", "path", "folder", "recorder", "timecode", "fps", "duration_frames", "sync": true}],
  "audio_sources": "all" | "primary", "primary_recorder": "MixPre",
  "steps": [{"type": "open_project" | "import" | "sync_audio" | "build_timeline" | "render", "options": {}}],
  "render_presets": {"<key>": {"resolve_preset_name", "preset_file", "force_import"}},
  "outputs": {"<preset key>": {"clips": {"<clip id>": "/abs/out.mov"}, "timeline": "/abs/day.mov"}}
}
```

- `path` is absolute on this worker. `folder` is the clip's folder under the project root, and becomes its bin path. `fps` is `"25"`, `"23.976"`, `"29.97 DF"`, and so on. A clip with `timecode` null (or unusable) is flagged `no_timecode`. `duration_frames` is optional; Resolve's `Frames` clip property is used when it's missing.
- `outputs` are the paths the server allocated (`POST /projects/{uuid}/paths/resolve`). The worker uses the directory as `TargetDir` and the file stem as `CustomName`; the extension comes from the preset.
- Step options:
  - `sync_audio`: `mode` timecode|waveform, `channel` auto|mix|N, `retain_embedded_audio`, `retain_video_metadata`. Audio with `"sync": false` is imported, but neither synced nor placed on the timeline.
  - `build_timeline`: `name_template` (`{session}_{date}`), `bin_template` (`Timelines/{session}`), `audio_track_type` (`stereo`). Templates can use `{session} {date} {project_code} {job_id}`.
  - `render`: `preset`, `output` clip|timeline, `clips` (ids; left out: every clip), `link_as_proxy`, `name_template`/`bin_template` (where the render timeline goes), `poll_seconds`, `timeout_seconds`.
  - Unknown options fail the step, so typos don't pass silently.

## What each step does (Resolve API calls)

| Step | Calls |
|---|---|
| open_project, local | `ProjectManager.GetCurrentDatabase`; `SetCurrentDatabase` only if different (it closes the open project); `GotoRootFolder`, `GetFolderListInCurrentFolder`, `CreateFolder` (if create_if_missing), `OpenFolder`; `GetProjectListInCurrentFolder`, `LoadProject` or `CreateProject` |
| open_project, cloud | `LoadCloudProject({CLOUD_SETTING_PROJECT_NAME, …_MEDIA_PATH, …_IS_COLLAB, …_SYNC_MODE})`, then `CreateCloudProject(same)` if missing and allowed |
| import | `MediaPool.GetRootFolder`, `Folder.GetSubFolderList`/`GetName`, `MediaPool.AddSubFolder`, `Folder.GetClipList` + `MediaPoolItem.GetClipProperty("File Path")` to reuse clips already in the bin, `MediaPool.SetCurrentFolder`, `MediaPool.ImportMedia(paths)` |
| sync_audio | `MediaPool.AutoSyncAudio(items, {AUDIO_SYNC_MODE, AUDIO_SYNC_CHANNEL_NUMBER, AUDIO_SYNC_RETAIN_EMBEDDED_AUDIO, AUDIO_SYNC_RETAIN_VIDEO_METADATA})` |
| build_timeline | `Project.GetSetting("timelineFrameRate")`, `GetTimelineCount`/`GetTimelineByIndex`/`Timeline.GetName` (to pick `_v02`), `MediaPool.SetCurrentFolder` + `CreateEmptyTimeline`, `Project.SetCurrentTimeline`, `Timeline.SetStartTimecode`, `GetTrackCount`/`AddTrack`/`SetTrackName`, `GetStartFrame`, `MediaPool.AppendToTimeline([{mediaPoolItem, startFrame, endFrame, recordFrame, trackIndex, mediaType}])`, `Timeline.SetClipsLinked` |
| render | `Project.LoadRenderPreset`; if missing (or `force_import`) `Resolve.ImportRenderPreset(file)` then `LoadRenderPreset` again; per clip `CreateEmptyTimeline` + `SetStartTimecode(clip's Start TC)` + `AppendToTimeline`; `SetCurrentRenderMode(1)`, `SetRenderSettings({TargetDir, CustomName, SelectAllFrames})`, `AddRenderJob`, `StartRendering([ids])`, poll `IsRenderingInProgress`, `GetRenderJobStatus`; per clip, `MediaPoolItem.LinkProxyMedia(output)` when `link_as_proxy` |
| end of job | `ProjectManager.SaveProject` |

### Rules the code follows

- **Bins** mirror `folder`. A clip whose file path is already in its bin is reused, not imported again.
- **Sync** (timecode mode): a video clip is matched if its timecode span overlaps a selected recorder's span. The spans are compared in timecode-label seconds, so clips at different rates line up. Matched videos and the selected audio go to one `AutoSyncAudio` call. Unmatched videos are flagged `no_audio_match`, and clips without timecode are flagged `no_timecode`; neither kind goes to sync. Waveform mode can't predict matches, so it passes every video with timecode.
- **Timeline**: always a new one. The name comes from the template; if it's taken, the next free `_v02`, `_v03`, …. Existing timelines are only read. The start is the earliest placed clip's timecode. Each clip's record frame is its own timecode at the timeline rate (label-aligned, half-up rounding of the frame part when the rates differ), offset by `Timeline.GetStartFrame()`. Video goes on one video track per camera, video only (`mediaType` 1), cameras in alphabetical order. A camera whose clips overlap gets an extra track (`A 2`).
  - `audio_sources: primary`, or no recorders: each video's own (synced) audio is placed with `mediaType` 2 on the audio track with the same number as its video track, then linked to the video.
  - `audio_sources: all`: each recorder's files go on their own audio tracks (`MixPre`, `Zoom`, …) at their own timecode. In this mode the video's embedded audio isn't placed.
- **Render per clip**: each clip goes on its own new `{name}_render_{output stem}` timeline (in the timeline bin) that starts at the clip's source timecode (Resolve's `Start TC`, else the job's), rendered whole. A clip doesn't need timecode to get a proxy. **Per day**: renders the timeline this job built, or the newest existing version of the day timeline, whole.

## What the Resolve API couldn't do as the design assumed

These are gaps in the API, or behaviour the README doesn't specify and only a real Resolve can confirm:

1. **AutoSyncAudio reports only one Bool for the whole call.** It doesn't say which clips matched. `no_audio_match` is therefore worked out by the worker from timecode overlap, not reported by Resolve. In waveform mode the worker can't flag anything.
2. **No control over where synced audio lands with several recorders.** `AutoSyncAudio` links audio into the video clip; the API can't put "each recorder on its own audio tracks" for a synced clip. So `all` places the recorder files themselves on per-recorder tracks, and the camera clips go on as video only. `primary` uses the synced clip's audio.
3. **Per-clip renders need a timeline.** There's no "render this media pool clip" call, and `CustomName` only applies to a single-file render. So per-clip output uses a new `_render_…` timeline per clip. One shared timeline with `MarkIn`/`MarkOut` doesn't work: the render takes the timeline's timecode, and on Resolve 20.2 `LinkProxyMedia` refuses a proxy whose timecode (or frame rate) differs from its source clip. So each render timeline starts at its clip's timecode, and the project's timeline rate must match the footage for proxies to link. Rendering the day timeline per clip isn't an option: cameras overlap there.
4. **Timelines can't be created in a chosen bin directly.** `CreateEmptyTimeline` uses the current media-pool folder, so the worker calls `SetCurrentFolder` first. There's also no `MoveTimeline`.
5. **No timeline lookup by name.** The worker scans `GetTimelineByIndex`.
6. **Timeline frame rate:** read from the project's `timelineFrameRate` (`"29.97 DF"` style). The worker doesn't change it: the README documents `SetSetting("timelineFrameRate")` for projects, but Resolve only lets it change while the project has no timelines. A day shot at a different rate is retimed by label onto the project rate.
7. **Render preset freshness:** there's no API that gives a preset's contents or hash. So the "re-import when the server's hash differs" rule needs the server to send `force_import`. `ImportRenderPreset` with a name that already exists isn't documented: it might replace the preset or add a duplicate.
8. **Render output file name:** Resolve picks the extension from the preset, so after rendering the worker looks for `TargetDir/CustomName.*` before calling `LinkProxyMedia`.
9. **Cloud first-load caveat** (from the README): only the first `LoadCloudProject` on a machine honours the media path and sync mode, and `IS_COLLAB` is honoured only by `CreateCloudProject`. The worker always sends all four. The server tracks first loads (`worker_cloud_loads`).
10. **Not documented, assumed** (confirm on a real Resolve; the fake follows these assumptions):
    - `AppendToTimeline`'s `endFrame` is inclusive: Resolve's example 7 adds frames 0..23 as "the first 24 frames".
    - `recordFrame` and `GetStartFrame()` share one frame scale, so record = own TC frames − day start frames + `GetStartFrame()`.
    - A new timeline has 1 video and 1 audio track.
    - `mediaType` 2 on a synced clip places the synced audio.
    - `AddTrack("audio", "stereo")` suits the recorders' files (configurable via `audio_track_type`).
    - `GetRenderJobStatus(...)["JobStatus"] == "Complete"` means success.
    - The clip property keys `"File Path"` and `"Frames"`.
11. **Midnight-crossing days** aren't handled: the timeline starts at the earliest label, and labels wrap at 24 h.

## The job loop

`wah-resolve-worker` is the headless worker (dev-docs/10, Phase 5 of dev-docs/12). It authenticates with an API key with scopes `resolve:work` and `projects:read`, bound to this machine's workstation (a render node), and sends `X-WAH-Workstation` on every request:

```bash
export WAH_SERVER_URL=http://127.0.0.1:8000 WAH_WORKSTATION=<workstation uuid>
export WAH_API_KEY=...            # from Admin > API keys; never on the command line
export WAH_CLOUD_READY=1          # only if this Resolve is signed in to Blackmagic Cloud
uv run wah-resolve-worker --dry-run --max-jobs 1   # claim one job, report its plan, touch no Resolve
uv run wah-resolve-worker                          # run jobs until stopped
```

1. `POST /resolve-jobs/claim` with `worker_kind: headless`, `cloud_ready` and the Resolve version. 204: wait `--poll-seconds` (10). Resolve unreachable: don't claim. The server only hands out jobs for this workstation (or any render node), and no cloud project's job without `cloud_ready`.
2. The JobDetail becomes the job spec (`server_job.py`): paths are the project folder on this workstation plus each item's files; an image sequence (many files in one folder) is imported as its folder. Item uuids are the clip ids.
3. Each step: `POST …/steps/{i}` running, run it, `PATCH …/items/{uuid}` for every item it touched (flags, failure, progress), then the step completed or failed. A failed step ends the job.
4. Before a render step the preset is loaded (its XML downloaded from `GET /render-presets/{uuid}/file` and imported when the server's sha256 differs from the last import here), its format gives the extension, and `POST …/outputs` gives each clip's path (reserved as a project asset). After rendering, each item reports its output written (size, `linked_in_resolve`), so the server registers the asset and its `proxies` row.
5. `POST …/complete` (with `error` if a step failed); items that didn't fail are marked completed.

A side thread heartbeats every 60 s. If the server answers `job_canceled` (or the job was taken back), the worker stops before the next step, or during render polling, where it calls `StopRendering`. A worker that dies just stops heartbeating: the server's lease sweeper requeues the job after 5 minutes, and the next run reuses clips already imported. `--dry-run` reports every step `skipped` with its plan and never connects to Resolve.

## Develop

```bash
cd workers/resolve
uv sync
uv run pytest --cov=wah_resolve
uv run ruff check . && uv run ruff format --check .
uv run pyright                                   # strict
python3 ../../scripts/check_size.py "$PWD/src" "$PWD/tests"
```

CI runs these in the `resolve-worker` job.
