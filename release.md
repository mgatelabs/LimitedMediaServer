# Release — 2026.12.09

Smaller than last time, but some of it goes a long way. The developer-facing
inventory is in `changes.md` (which also lists the four small fix commits that
landed between releases and are part of this one). The highlights:

## You can install the public server now

There's a real installer: `install.py` clones both repos, builds the site,
sets up the virtualenv, and writes a `start.py` runner that pulls both repos,
rebuilds only when something actually changed, and restarts the server when it
asks to (exit 69). There's an `admin`/`admin` first login on localhost,
`--directory` and `--port` for placement, and `INSTALL.md` walks through all of
it. `additional.py` fetches the optional tools — FFmpeg (apt on Linux,
checksum-verified portable build on Windows) and the Lexiforest
curl-impersonate release, SHA-256-verified. If you want it running as a
service, `start.py +service` registers a Windows service (WinSW, Network
Service) or a systemd unit, and `-service` takes it back out.

## Chrome 116 curl now works on Windows

Everything curl-based (the "Google Curl Downloader", the Ex HLS batch
downloader, remote book downloads) used to hard-stop on non-Linux machines.
It now looks for a native `curl-impersonate` executable (the `--compressed
--impersonate chrome116` flags, or the old `curl_chrome116` wrapper on Linux),
and on Windows it's gated behind a new `SERVER.WINDOWS.CURL116.ENABLED`
property (default off — set it to `1` and restart). Plugins advertise
themselves as unavailable when the binary isn't there instead of pretending
and failing at runtime.

## Controller tasks — plugins that run plugins

New `controller_utils` framework: a controller task can issue sub-tasks to
other plugins (seeded from their effective defaults and user `PLUGIN.DEFAULT.*`
overrides, validated by the plugin's own rules), wait for them, mirror their
warnings and errors into its own log, and report per-sub-task state in the task
status. Controllers are mutually exclusive — one at a time — while their
sub-tasks run freely on the worker pool. Cancellation pulls queued sub-tasks
and stops running ones.

The first controller is the **Media File Fixer** (per media folder): it muxes
`<base>` + `<base>-A` video pairs, burns `<base>.vtt`/`.srt` companions into
their videos, encodes whatever still has no preview, and only then normalizes
the file names — and only when nothing failed. A dangling audio file (no video
counterpart) is left in place and reported at the end.

## Device keys for API access

Admins can now create named device keys per user (shown once, then listable
with their last-used timestamp, or deletable). Anything that needs to talk to
the server without a browser can `POST /auth/device-key-login` with the key
and get a normal JWT session. Handy for the tracker extension, scripts, and
friends' scrapers.

## Smaller stuff

* Tracker payloads now accept a plain `m3u8` (video-only) group type alongside
  the vtt and audio ones.
* Mux results no longer burn a preview thumbnail — the file just gets muxed
  and registered.
* `plugins.json` manifest regenerated with all the new actions registered
  (36 → 58) and the shared logging/duplicate-check args documented.
* Pillow bumped 10 → 13, PyJWT 2.8 → 2.15.
* New regression test for the encrypted-segment rename in the Ex HLS downloader.

## Fixes since last release (already in git history, part of this release)

* Range headers: out-of-bounds and suffix ranges handled properly.
* m3u8 rewrite: relative key/map URIs and tags after `#EXTINF` no longer
  mangled.
* Encrypted m3u8 segments are now renamed to the name the rewritten playlist
  actually references (they used to be left as `.mp4` and the playlist pointed
  at nothing).
* yt-music: when Split finds no chapters, the original file names are kept
  instead of getting mangled.
