# Changes — 2026.12.09

Squash of the outstanding primary-branch work: 18 files modified, 6 new,
~4.8k insertions (mostly the regenerated `plugins.json` manifest).
This document is a developer-facing inventory of what changed and where.
It also covers the four fix commits that landed since `2026.11.21` and were
not part of a release yet (section 9).

---

## 1. Installer and runner (new)

* `install.py` (new) — one-command public install for Windows and Linux:
  * Checks Python 3.11/3.12 (installer), git ≥ 2, node ≥ 20.19, npm ≥ 7.
  * Clones `LimitedMediaServer` → `server/` and `LimitedMediaServerSite` → `site/` (depth 1), creates `server/.venv`.
  * Writes `start.py` (the runner, embedded as a string) and runs `--prepare-only`: builds the site with npm and copies the browser into `server/static/browser`, installs `requirements.txt`.
  * Initialises the database with the default app properties (port, primary/archive/temp/volume folders under `media/`).
  * Runner loop: `git pull --ff-only` the site, rebuild only when its revision changed; pull the server, refresh requirements only when its revision changed; run `server.py`. Exit code 69 (Restart Server action) re-runs the whole update+launch sequence; `-localonly` binds to 127.0.0.1.
  * Service mode: `+service`/`-service` install/unregister a Windows service (WinSW 2.12, Network Service account, delayed auto-start, icacls grants for the install dir, `tools/` on the service PATH) or a systemd unit (runs as the install dir's owner); `--update` replaces an existing `start.py` in place.
* `INSTALL.md` (new) — install documentation: prerequisites, PowerShell/Linux install commands, first login (`admin`/`admin` with `-localonly`), media tools, Windows/Linux service setup, updating the runner.
* `additional.py` (new) — optional media-tools helper for an existing install:
  * FFmpeg via apt on Linux (sudo when needed); checksum-verified portable gyan.dev build into `tools/` on x64 Windows.
  * curl-impersonate v2.4.1 (Lexiforest), SHA-256-verified release per architecture (linux aarch64 64/32-bit, linux x86_64, win32 arm64/x86_64) into `tools/`.
  * `yt-dlp[default]` installed into the server venv; tool verification against PATH.

## 2. Chrome 116 curl on Windows

* `constants.py` — new app property `SERVER.WINDOWS.CURL116.ENABLED`.
* `server.py` / `app_queries.py` — property registered (0/1, validated, restart required) with `get_windows_curl116_enabled()`; `curl_utils.configure_windows_curl116()` is called at startup.
* `curl_utils.py`
  * New `curl116_command()` — resolves the executable: native `curl-impersonate(.exe)` on PATH (with `--compressed --impersonate chrome116`) or the `curl_chrome116` wrapper on Linux; on Windows only when the property is enabled. `curl116_available()` helper.
  * All five curl wrappers (`custom_curl_get`, `adv_curl_get`, `custom_curl_get_raw`, `custom_curl_headers`, `custom_curl_post`) now use it instead of a hard `platform.system() != 'Linux'` check, and report "Chrome 116 curl is disabled or unavailable" through the task wrapper.
* `batch_curl.py` — `download_image_batch()` builds from `curl116_command()` instead of hard-coding the Linux `curl_chrome116` binary; `--http2` is now appended after the base command.
* Readiness gates switch from `platform.system()` to `curl116_available()`:
  * `plugins/media_download_file.py` — the "Google Curl Downloader" option only appears when curl-116 is available.
  * `plugins/media_download_m3u8_ex.py` — both Ex variants' `is_ready()`.
  * `plugins/book_volume_processing.py` — the HTTP/2 batch download path.

## 3. Controller task framework

* `controller_utils.py` (new)
  * `ActionControllerPlugin` — `IS_CONTROLLER` marker and `get_controller_lock_key()`; all controllers share `CONTROLLER_LOCK_KEY`, so while one controller runs, no other controller runs (the TaskManager skips lock-blocked tasks) while sub-tasks and ordinary tasks keep running on the worker pool.
  * Domain bases: `ActionMediaControllerPlugin`, `ActionMediaFolderControllerPlugin`, `ActionVolumeControllerPlugin`, `ActionBookControllerPlugin` (domain base + controller marker).
  * `ControllerJob(TaskWrapper)`:
    * `issue_task()` — seeds args from the target plugin's effective defaults (declared defaults + `PLUGIN.DEFAULT.*` overrides, synthetic `_*` args excluded), applies explicit overrides, validates through the plugin's own `process_action_args`, creates and queues the task; rejects nesting a controller in a controller and strips the controller lock from sub-tasks (deadlock guard); honours the parent user's feature flags.
    * `wait_for_tasks()` — polls the TaskManager, tracks per-sub-task state/progress, mirrors the sub-task's warnings and errors into the parent log (`[sub <id>] …`), reports a summary, supports timeouts and cancellation (queued sub-tasks are purged, running ones cancelled).
* `thread_utils.py` — `TaskWrapper.sub_tasks` list and `get_sub_tasks()` (public view without `_` bookkeeping keys).
* `process_routes.py` — task status payloads now include `sub_tasks`.
* `plugin_utils.py` — the controller base classes are excluded from plugin discovery.

## 4. Media File Fixer plugin (first controller)

* `plugins/media_file_fixer.py` (new) — `action.folder.file_fixer`, `MANAGE_MEDIA`, weight 1, holds the controller lock for the whole run; argument: Audio Suffix (default `-A`).
  * Pass 1 (mux): each `<base>` video with a `<base>-A` audio companion → `action.files.mux`.
  * Pass 2 (subtitles): each video with a `<base>.vtt`/`.srt` companion → `action.file.subtitle` with cleanup purge (the subtitled `_sub` file with preview is the finished file).
  * Pass 3 (encode): each video that still has no preview → `action.file.encode` with cleanup purge (successful subtitle burns are skipped).
  * Pass 4 (normalize): `action.folder.normalize.names` only when nothing failed — no failed/cancelled sub-tasks and no dangling audio files; otherwise skipped and the task finishes as a warning.
  * The folder is refetched (session expired) after each pass; a dangling audio file (no video counterpart) is never touched and is reported at the end.

## 5. Device keys (API authentication)

* `db.py` — new `UserDeviceKey` model: `user_id` FK, human-readable `name`, unique 128-char `key`, `created`, `last_used`; cascade-deleted with the user.
* `app_queries.py` — `find_all_device_keys()`, `find_device_key_by_key()`.
* `app_routes.py` (all `MANAGE_APP`)
  * `POST /admin/new/device_key` — generates a 64-byte secure token for a user; the key is returned once.
  * `POST /admin/list/device_keys` — all keys with id, uid, name, created, last_used.
  * `POST /admin/remove/device_key` — delete by id.
* `auth_routes.py` — `POST /auth/device-key-login`: exchanges a device key for a normal JWT session (`generate_auth_result`) and bumps `last_used`.

## 6. Plugin updates

* `plugins/media_download_tracker.py` — new `m3u8` group type (video-only HLS) alongside `m3u8_vtt` and `m3u8_audio`; AI descriptions updated; a payload that produces exactly one job returns that job instead of a one-element list.
* `plugins/media_file_mux.py` — the mux result no longer gets a preview thumbnail generated; AI description updated to match.
* `plugins.json` — manifest regenerated: 36 → 58 actions (all new plugins registered), `_logging_level` / `_duplicate_checking` args now carry descriptions and `adv: Y`.

## 7. Dependencies

* `requirements.txt` — Pillow 10.4 → 13.0, PyJWT 2.8 → 2.15.1.

## 8. Tests

* `test_media_download_m3u8_ex.py` (new) — regression tests for `_validate_downloaded_segments`: encrypted segments are renamed to the `.ts` name the rewritten playlist references; unencrypted segments are renamed to the ffprobe-determined extension.

## 9. Fix commits already in history since 2026.11.21 (part of this release)

* `08440f0` — Fix Range header handling for out-of-bounds and suffix ranges (`media_utils.py`, + test).
* `8fce28f` — Fix m3u8 rewrite of relative key/map URIs and tags after `#EXTINF` (`m3u8_parser.py`, + tests).
* `eae7d39` — Rename encrypted m3u8 segments to the name the playlist uses (`media_download_m3u8_ex.py`; regression test in this batch, section 8).
* `44e33d2` — Keep yt music file names when Split finds no chapters (`media_download_yt_music.py`, + test).
