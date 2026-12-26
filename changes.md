# Changes — 2026.12.26

Squash of the outstanding primary-branch work: 3 files modified, 3 new,
~86 insertions plus the new plugin/util/test modules. This document is a
developer-facing inventory of what changed and where.

---

## 1. Pushover notifications (new)

* `pushover_utils.py` (new)
  * Credential loading from server properties (`PLUGIN.PUSHOVER.APP_TOKEN`,
    `PLUGIN.PUSHOVER.USER_KEY`) via `configure_pushover()` (called by the
    plugin's `absorb_config` at startup), `is_configured()`.
  * `send_pushover()` — POSTs to `https://api.pushover.net/1/messages.json`
    with a 10 s timeout and no redirects; treats HTTP 200 + JSON `status == 1`
    as accepted, logs every rejection/failure, and returns whether Pushover
    accepted the message.
  * `validate_notification()` — shared validation: non-blank message, text
    title, sound must be one of the known sounds.
* `constants.py` — the 23 built-in Pushover sounds as constants plus the
  `PUSHOVER_SOUNDS` id → label map used for the dropdown and validation.
* `plugins/general_pushover.py` (new)
  * `SendPushover` (`action.send.pushover`, category utility, `MANAGE_APP`) —
    sends one message with optional Title and Sound (all 23 sounds in the
    dropdown, default `pushover`). Registers the two server properties
    (`PLUGIN.PUSHOVER.APP_TOKEN`, `PLUGIN.PUSHOVER.USER_KEY`, restart
    required); only ready when both are set.
  * `NotifyQueueOver` (`action.notify.queue.over`, controller) — a
    `ControllerJob` that polls `task_manager.get_active_tasks()` and notifies
    'Queue Over' when the queue has drained (including work added while it
    waits). Finishes as a warning — without notifying — if another controller
    or a full-capacity job (weight ≥ max capacity) is queued, so those tasks
    aren't starved behind the waiter; sends once even if some jobs failed;
    cancellation while waiting cancels the notification.

## 2. Task manager

* `thread_utils.py` — new `TaskManager.get_active_tasks()`: snapshot of
  queued + running jobs together (without copying task history), used by the
  queue-over controller.

## 3. Media routes

* `media_routes.py` — `POST /media/list/by-date` now groups its page:
  * Files are sorted stably by folder name (A-Z, case-insensitive) so they
    keep their current order within each folder group.
  * The response's `folders` array is populated with the unique folders that
    contain files on the current page only (folder card data: id, name,
    rating, preview, active, info_url, created, `last_date` as updated, fast
    tags), sorted A-Z. Paging totals stay file-based.

## 4. Tests

* `pushover_test.py` (new) — covers configuration gating (plugin not ready
  without both properties), queue-over waiting (including late-arriving work,
  release when a queued controller or a full-capacity job appears, cancel
  while waiting), sound dropdown (23 entries, each accepted end-to-end),
  unknown-sound and blank-message rejection, successful send payload,
  Pushover rejection (HTTP 200 + status 0), and request failures (HTTP 429,
  timeout).
