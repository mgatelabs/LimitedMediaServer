# Changes — 2026.12.12

Since the `2026.12.09` tag: 1 commit, 2 files, ~32 insertions.
This document is a developer-facing inventory of what changed and where.

---

## 1. m3u8: short MPEG-TS segments misidentified as AAC

* `plugins/media_download_m3u8_ex.py`
  * New `_has_mpeg_ts_sync()` — reads the first 3×188 bytes of a segment and
    checks for the MPEG-TS packet sync byte (`0x47`) at every 188-byte boundary.
  * `_validate_downloaded_segments()` — when FFprobe identifies a segment as
    `aac`, the payload is stripped of any PNG prefix and re-checked; if the
    TS packet boundaries match, `.ts` is used instead of `.aac`. FFprobe can
    mistake short MPEG-TS segments for raw AAC, and the segment would then be
    renamed to a file the rewritten playlist does not reference as AAC.
* `test_media_download_m3u8_ex.py`
  * Regression tests: a short MPEG-TS segment stays `.ts` both with and
    without a PNG prefix; a genuine raw AAC segment keeps `.aac`.
