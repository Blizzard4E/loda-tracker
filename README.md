# Loda Tracker

A Windows app that checks your Loda packages for you. It runs the Loda app on a hidden virtual Android phone, reads every package, and shows where each one is in one list.

Everything stays on your PC. Online backup and sharing are optional.

## What it does

- **Automatic checks** at the times you choose, with a retry if one fails.
- **One list** of all orders, with stage, progress, arrival estimate, pickup messages and tracking history.
- **Names and tags** for your orders. Tags can be renamed and recoloured at any time.
- **Automatic Loda sign-in** if Loda logs itself out (Settings > Loda login).
- **Runs by the clock:** closing the window keeps it running, and it can open at login.
- **Error reports** with screenshots for checks that fail, which you can export as a zip.

## Install

1. Download `Loda Tracker Setup` from [Releases](../../releases/latest) and run it. No admin rights needed.
2. Windows may say "Windows protected your PC", because the installer isn't signed. Click **More info > Run anyway**.
3. Follow the setup steps in the app. It downloads the Android emulator (about 3.5 GB, once), then you install Loda from the Play Store on the virtual phone and log in.

You need 64-bit Windows with virtualization turned on; the setup checks this. Windows on ARM isn't supported.

**Updating:** run the new installer. It closes the app for you, but won't interrupt a running check. Orders, settings and the virtual phone are kept. Data from 1.0.x is converted the first time the new version opens, after a backup is made. Don't go back to 1.0.x on converted data.

**Uninstalling:** Windows Settings > Apps. Your orders and the emulator stay in `%LOCALAPPDATA%\LodaTracker`; delete that folder to remove them too.

## Online backup and sharing (optional)

Both are set up on the **Connectors** page and use your own free accounts.

| Connector | What it does | What you paste |
|---|---|---|
| **Neon** | Backs up orders, tags, results and settings after each check or edit. Can be restored on another PC. | Database connection string |
| **Vercel** (needs Neon) | Puts a read-only sharing page online. | Access token, used once and not saved |

Use a new Neon project just for this app.

**To share:** on **Orders**, click the share button above the table, then **New link**, and pick one or more tags.

- A link shows only orders with those tags. Any other tags on those orders are never sent to the visitor.
- Nothing is picked at first. "All tags" is a separate choice, and orders without a tag are never shared.
- Visitors see the order name, tracking number, stage and history. They can't change anything.
- Anyone who has a link can open it until you turn it off.
- The page shows the last update your PC sent, so it works while the PC is off.

## Privacy

- The Loda login and the Neon connection string are encrypted by Windows for your user account on your PC.
- The Loda login, pickup messages, logs and screenshots are never part of the backup or the sharing page.
- The sharing page uses its own database login, which can only look up a single link.

## For developers

| Folder | Contents |
|---|---|
| `app/` | The app: Python with a plain JavaScript interface in `app/ui` |
| `web/` | The sharing page: React, Tailwind and shadcn/ui, plus one Vercel function. The built page in `web/dist` is committed and ships with the app |
| `tests/` | Automatic tests |
| `packaging/` | The Inno Setup installer script |
| `docs/` | Specs for the connectors and tag IDs |

**Build the installer:** run `build_windows.bat`. It installs Python 3.12 and Inno Setup if they're missing, and writes to `dist-windows`. For a new version, change `AppVersion` in `packaging/windows/LodaTracker.iss`.

**Rebuild the sharing page** after changing `web/`:

```
cd web
npm ci
npm run build
```

An app update doesn't change a page that's already online. Disconnect and connect Vercel again to update it, then make new links.

**Run the tests:**

```
.venv-win\Scripts\python -m unittest discover -s tests
```

The database tests need a local Postgres and are skipped without one: set `LODA_PG_BIN` to its `bin` folder. Some also need Node.js and OpenSSL. No real accounts are used.

The app relies on the virtual phone being named `loda`, so don't rename it.
