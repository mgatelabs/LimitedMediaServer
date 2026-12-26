# Release — 2026.12.26

Two things: the server can text your phone, and the date browser looks like a
library instead of a pile. The developer-facing inventory is in `changes.md`.

## Pushover notifications

Two new server properties (`PLUGIN.PUSHOVER.APP_TOKEN` and
`PLUGIN.PUSHOVER.USER_KEY`) plus two new actions:

* **Send Pushover Notification** — sends you a message with an optional title
  and a sound (all 23 built-in Pushover sounds, from the default `pushover`
  to `siren` and silent `none`). Both actions only appear once the credentials
  are configured.
* **Notify When Queue Is Empty** — a controller that waits for the server to
  finish everything in the queue, including anything new that lands while it
  waits, then pings you with "Queue Over". Handy after kicking off a big
  batch. It politely stands down (as a warning, no ping) if another controller
  or a full-capacity job is queued, so it never blocks real work — and it
  still notifies if some of the jobs along the way failed.

Failures are logged with the actual Pushover response so you can tell what
went wrong.

## Date browsing groups by folder

`/media/list/by-date` now comes back grouped: files are ordered A-Z by folder
(keeping their existing order within each folder), and each page now carries
the folder cards for the folders it contains — name, rating, preview, tags,
created date, and last-active date. The page count is still by files, so
paging works exactly as before, but the UI can render folder headers on top.

## Smaller stuff

* Task manager gains `get_active_tasks()` — a snapshot of everything queued
  and running, built for the queue-over waiter.
* New test suite for the Pushover plugin and queue-over behaviour:
  credential gating, late work while waiting, full-capacity jobs releasing the
  waiter, all 23 sounds accepted end-to-end, rejection and failure handling.
