# Loda Tracker

A Windows app that checks your Loda packages for you. It runs the Loda app on a hidden virtual Android phone, reads every package, and shows where each one is in one list.

> **Only for packages from China sent through Loda.** It follows Loda's own route, from the China warehouse to pickup in Cambodia, using your Loda account. It can't track anything else: other couriers, other countries, or numbers that aren't in your Loda packages.

Your data stays on your PC. Online backup and sharing are optional. This is a personal project and isn't made by or connected to Loda.

## What it does

- **Automatic checks** at the times you choose, with a retry if one fails.
- **One list** of all orders, with stage, progress, arrival estimate, pickup messages and tracking history.
- **Names and tags** for your orders. Tags can be renamed and recoloured at any time.
- **Automatic Loda sign-in** if Loda logs itself out (Settings > Loda login).
- **Runs by the clock:** closing the window keeps it running, and it can open at login.
- **Error reports** with screenshots for checks that fail, which you can export as a zip.

## Install

1. Download `Loda Tracker Setup` from [Releases](https://github.com/Blizzard4E/loda-tracker/releases/latest) and run it. No admin rights needed.
2. Windows may say "Windows protected your PC", because the installer isn't signed. Click **More info > Run anyway**.
3. Follow the setup steps in the app:
   - **Android tools:** it downloads the Android emulator, about 3.5 GB, once.
   - **Install Loda:** choose a Loda APK file, which needs no Google account, or use the Play Store on the virtual phone.
   - **Log in to Loda:** enter your Loda phone number and password in Loda Tracker. It signs in for you and runs the first check.

**Where to get the APK file:** only from your own phone, where you installed Loda from the Play Store, or from Loda itself. Never use an APK download site: Loda Tracker types your Loda password into this app. The file isn't included here because it's Loda's app, not ours. Loda Tracker only installs a file that is Loda and is signed by Loda, and Android checks the signature again.

You need 64-bit Windows with virtualization turned on; the setup checks this. Windows on ARM isn't supported.

**Updating:** run the new installer. It closes the app for you, but won't interrupt a running check. Orders, settings and the virtual phone are kept. Data from 1.0.x is converted the first time the new version opens, after a backup is made. Don't go back to 1.0.x on converted data.

**When Loda has a new version:** Loda Tracker tells you. If checks still work, the update can wait. If a check fails and Loda is out of date, update it with the Play Store or a newer APK file. Your Loda login is kept.

**Uninstalling:** Windows Settings > Apps. Your orders and the emulator stay in `%LOCALAPPDATA%\LodaTracker`; delete that folder to remove them too.

## Online backup and sharing (optional)

The app works fully without these. Both use your own free accounts, and you connect them on the **Connectors** page. Vercel needs Neon connected first.

### 1. Neon: online backup

1. In Loda Tracker, open **Connectors** and click **Connect Neon**, then **Open Neon**. Sign up or log in.
2. Create a new project just for this app. Pick the region closest to you, such as Singapore.
3. In the project, click **Connect** and copy the connection string. It starts with `postgresql://`. If the password is hidden, click **Show password** first.
4. Paste it into Loda Tracker and click **Connect**.

The app creates its own tables and makes the first backup. After that it backs up after each check and each edit. If the database already has a backup, for example from your old PC, it asks whether to restore or replace it.

### 2. Vercel: sharing page

1. Click **Connect Vercel**, then **Open Vercel**. Sign up or log in.
2. Create a token with access to your account. A short expiry is fine, because it's used only once.
3. Paste it into Loda Tracker and click **Connect**. It takes about a minute.

You don't need to set up a project, variables or a database yourself. You can delete the token in Vercel afterwards.

### 3. Share a link

1. On **Orders**, click the share button above the table, then **New link**.
2. Pick one or more tags and click **Create link**, then **Copy**.

The page shows the last update your PC sent, so it works while the PC is off. To stop sharing, use **Turn off** next to a link, or **Disconnect** on the Connectors page to stop them all.

## Privacy

There is no Loda Tracker server and no analytics. Your data goes nowhere else unless you connect the accounts above or share a link. Once a day the app opens Loda's public Play Store page to see the newest version number; nothing about you is sent.

| Data | Where it is |
|---|---|
| Orders, names, tags, results | On your PC. Also in your own Neon database if you connect it |
| Loda phone number and password | Only on your PC, encrypted by Windows for your user account. Used to sign in to the Loda app |
| Neon connection string | Only on your PC, encrypted the same way |
| Vercel token | Not saved. Used once during setup |
| Pickup messages, logs, screenshots | Only on your PC |

**What someone with a link can see:** the name, tracking number, stage and history of orders with that link's tags.

**What they can't see:** other orders, orders without a tag, or any other tags on the orders they can see. Those are removed in the database, before anything is sent to the visitor. They can't change anything, and pickup messages are never shared.

**Good to know**

- Links contain a long random code, so they can't be guessed. But anyone who gets a link can open it until you turn it off.
- Order names are shown as you typed them, so don't put private notes in them.
- The sharing page has its own database login, stored in Vercel as a secret. It can only look up one link at a time.
- Error reports exported as a zip contain screenshots of your Loda account. Check them before you send them to anyone.

## For developers

| Folder | Contents |
|---|---|
| `app/` | The app: Python with a plain JavaScript interface in `app/ui` |
| `web/` | The sharing page: React, Tailwind and shadcn/ui, plus one Vercel function. The built page in `web/dist` is committed and ships with the app |
| `tests/` | Automatic tests |
| `packaging/` | The Inno Setup installer script |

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
