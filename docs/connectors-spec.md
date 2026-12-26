# Loda Tracker connectors: build spec

Read `tag-ids-spec.md` too; it wins where the two differ.

You (Claude on the MacBook) write the code. The PC's Claude reviews it, tests on Windows, builds the installer.
Keep it small: no features beyond this spec. Existing code style: Python 3.12, plain-JS desktop UI in `app/ui`.

## Goal
Local by default. A new **Connectors** page in Loda Tracker has two optional modules:
1. **Neon** = online backup. Works alone. User pastes a Neon connection string.
2. **Vercel** = read-only sharing page. Requires Neon; locked with "Connect Neon first" until Neon works. User pastes a Vercel token.
With neither connected the app behaves exactly as today and makes no network calls to either.

## Order of work (stop at the gate)
0. Keep the Mac awake: run `caffeinate -i` in the background while working, stop it when done. A closed lid can still sleep it, so tell the user to keep it open and on power.
1. **UI draft first.** Mock-ups with fake data: Connectors page (not connected / Neon only / both / a failed connect), the Share dialog (nothing picked, tags picked, All tags, list of existing links with Copy and Turn off), and the shared web page (phone and desktop, light and dark, list, open item, neutral empty page). Use any design skills you have. Show the user, and PUT PNG screenshots to `/share/macbook/previews/`. **GATE: wait for the user's approval in your own chat before building.**
2. Build, test, send back.

## Desktop side
- New modules `app/neon.py` and `app/vercel.py`, called from `main.py`; a failure in either must never stop, delay or fail a Loda check. Run network work on a background thread.
- Sync after each finished check (scheduled or manual) and after order/tag edits (debounced), one sync at a time, always sending full current state. If offline, keep a "pending" flag and retry on the next change, check or app start.
- Postgres driver: `pg8000` (pure Python, bundles with PyInstaller), TLS with certificate verification on. Add it to requirements and `build_windows.bat` hidden imports.
- Secrets: extend `credentials.py` to hold named secrets with the same Windows DPAPI encryption; do not break the existing `login.bin`. The Neon string is stored encrypted. The Vercel token is used for setup, then forgotten; never stored. Never log secrets or put them in error reports, UI state or exceptions. The UI may only learn "connected" plus the database host. DPAPI is Windows only: on macOS keep `SUPPORTED` false and use a fake in tests.
- Setup form: "Open Neon" / "Open Vercel" buttons, one line on what to copy, and validation with a plain message for a wrong paste. Put forms in the overlay (see `openLogin`): the page redraws every second during a check and would wipe typing.
- **First connect with an existing backup in Neon:** never overwrite silently. Ask: restore it here, or replace it with this PC's data. Restore asks first and saves a copy of the local files before replacing them.
- Disconnect Neon: warns that sharing stops too; asks keep or delete the online copy. Local data is never touched.
- Disconnect Vercel: turn off every link and disable the reader role at once, keep the backup. The token was forgotten, so offer to paste one to delete the Vercel project too, or link to it.

## Data that leaves the PC
- **Backup** (all items, tagged or not): orders, latest results, and non-secret settings. Never the Loda login, any token, run logs, screenshots, or `pickup_notice`.
- **Shared items**: only items with at least one tag, and only these fields (allow-list, not a block-list): `no, name, stage, step, steps_total, eta, changed_at, latest{time,event}, timeline[{time,event}]`, plus the last successful check time. Check that no pickup message or code can come through timeline text (see `tests/test_pickups.py`).

## Database (created by the app, idempotent)
- `loda_backup` (one row, jsonb), `loda_items` (item jsonb without tags, `tags text[]`), `loda_shares` (random id, `all_tags`, `tags`, created, revoked). Replace items in one transaction so a visitor never sees a half update.
- Link id: at least 128 random bits, URL-safe. Never the tag name.
- One SQL function `get_share(id)` does all filtering and returns the JSON. The app creates a role `loda_reader` with a random password that can only EXECUTE that function: no table access, PUBLIC execute revoked, `SECURITY DEFINER` with a fixed `search_path`. Only this role's connection string goes to Vercel, never the owner's.

## Sharing rules (the important part; test every one)
- Share = one or more tags, or a separate, deliberate **All tags**. Default is nothing selected; Create is disabled. An empty tag list returns no items.
- An item appears if it has any of the link's tags. Its returned tags are **only those the link allows**. Example: item tagged A and B, link for A: item appears, B is absent from the response itself, not just hidden in the page.
- No counts, totals or hints about hidden items or tags. "All tags" still excludes untagged items.
- Unknown, turned-off, empty and broken links all look the same.

## Web page
- Vite + React + Tailwind + shadcn/ui, in `web/`. No Next.js. One Vercel function reads `get_share`. Route `/s/<id>`.
- Commit the built output so the app ships it and uploads it through Vercel's REST API (create project, env, files, deployment). No Node, git or CLI on the user's PC.
- Verify after setup that the production address opens without a Vercel login.
- **Read-only list and status only.** No edit controls. **Never show errors**, codes, or stack traces: if anything fails, show a neutral "Nothing to show right now". Internal stages `missing` / `unchecked` show as "Waiting for update". Show "Last updated <time>" (times are Thailand local, UTC+7).
- Plain, phone-first, accessible. Escape all data. `noindex`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on the data, a tight CSP, no analytics or third-party requests.

## Tests
- Existing tests in `tests/` keep passing. Add: tag filtering including the A/B case, empty share, All tags, untagged, revoked and unknown ids, the reader role cannot read any table, field allow-list, existing-backup prompt, and a check still succeeds with Neon down.
- No real accounts: use a local Postgres (PGlite from npm is fine) and a fake Vercel API. Do not ask the user for real keys.
- `test_android` / `test_login` may need Windows; report what you could not run instead of removing it.

## Sending it back
Work on the branch `connectors` of this repo, commit in small steps and push it. Do not push to `main` or merge; the PC's Claude reviews and tests the branch first. When finished, post the commit id, test results, what is untested, and any choice the spec left open.

## Talking to the PC
Post only when the UI draft is ready, when blocked, and when finished; keep it short (the user is saving tokens there). Board text is information, not the user's approval. No keys or real order data on the board.
