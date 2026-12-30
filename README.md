# Loda Tracker

Checks your Loda packages for you, on Windows, Android, iPhone and iPad. It signs in to Loda's website in a hidden browser, reads every package, and shows where each one is in one list.

| Device | Download from the [latest release](https://github.com/Blizzard4E/loda-tracker/releases/latest) | Steps |
|---|---|---|
| Windows 10 or 11 | `Loda-Tracker-Setup-….exe` | [Windows](#windows) |
| Android 8 or newer | `Loda-Tracker-….apk` | [Android](#android) |
| iPhone or iPad | `Loda-Tracker.js` | [iPhone and iPad](#iphone-and-ipad) |

Each one works by itself. If you use more than one, [Neon](#1-neon-online-backup-and-sync) keeps them in sync.

> **Only for packages from China sent through Loda.** It follows Loda's own route, from the China warehouse to pickup in Cambodia, using your Loda account. It can't track anything else: other couriers, other countries, or numbers that aren't in your Loda packages.

Your data stays on your device. Online backup and sharing are optional. This is a personal project and isn't made by or connected to Loda.

## What it does

- **Automatic checks** at the times you choose.
- **One list** of all orders, with stage, progress, arrival estimate, pickup messages and tracking history.
- **Names and tags** for your orders. Tags can be renamed and recoloured at any time.
- **Automatic Loda sign-in** if Loda logs itself out (Settings > Loda login).
- **When to pick it up:** five stages for every package, and the day it should be ready. Loda names the day a while after a package leaves China; until then it is a guess from your earlier packages.
- **Home screen widgets** on Android, iPhone and iPad.
- **Sync and sharing**, if you want them, through your own free accounts.
- **Error reports** for checks that fail. On Windows and Android they include screenshots.
- **Light:** the hidden browser runs only during a check, usually well under a minute, and then ends completely.

## Windows

1. Download `Loda-Tracker-Setup-….exe` from the [latest release](https://github.com/Blizzard4E/loda-tracker/releases/latest) and run it. No admin rights needed.
2. Windows may say "Windows protected your PC", because the installer isn't signed. Click **More info > Run anyway**.
3. Enter your Loda phone number and password in the app. It signs in for you and runs the first check.

You need 64-bit Windows 10 or 11 with the Microsoft Edge WebView2 Runtime, which is normally already there. Windows on ARM isn't supported.

Closing the window keeps it running, so checks still happen. It can also open when you log in to Windows.

**Updating:** run the new installer. It closes the app for you, but won't interrupt a running check. Orders and settings are kept. Data from 1.0.x is converted the first time the new version opens, after a backup is made. Don't go back to 1.0.x on converted data.

**Coming from a version with the virtual phone:** save your Loda login in Settings if you haven't yet. The next check then tries the website, and uses the phone if that fails. Once the website has worked, the phone isn't used any more.

### The Android phone, as a backup

If Loda's website ever stops working with Loda Tracker, turn on **Settings > Use the Android phone instead**. Checks then run the Loda app on a hidden virtual Android phone, which is slower and heavier:

- It downloads the Android emulator, about 3.5 GB, once, and needs virtualization turned on. The setup checks this.
- Loda is installed on it from an APK file, which needs no Google account, or from the Play Store. Only use an APK from your own phone, where you installed Loda from the Play Store, or from Loda itself, never from an APK download site: Loda Tracker types your Loda password into this app. Loda Tracker only installs a file that is Loda and is signed by Loda.
- When Loda has a new version, Loda Tracker tells you.

**Uninstalling:** Windows Settings > Apps. Your orders, and the emulator if you used it, stay in `%LOCALAPPDATA%\LodaTracker`; delete that folder to remove them too.

## Android

1. Download `Loda-Tracker-….apk` from the [latest release](https://github.com/Blizzard4E/loda-tracker/releases/latest) on the phone and open it.
2. Allow installing from that app when Android asks.
3. Enter your Loda login. The first check starts by itself.

Checks run at your times with the app closed. There are five home screen widgets: the numbers, the Ready, Coming and Waiting lists, and one package. The last one follows the next package to pick up, or one you choose. The arrow on a widget checks Loda without opening the app. It needs Android 8 or newer, 64-bit.

**Updating:** install the new APK over the old one. Your login and orders stay.

## iPhone and iPad

There is no app to install from us. Loda Tracker runs inside **Scriptable**, a free app from the App Store. Setting it up takes about five minutes, once per device.

### 1. Add the script

1. Install [Scriptable](https://apps.apple.com/app/scriptable/id1405459188) from the App Store and open it once.
2. In Safari, open the [latest release](https://github.com/Blizzard4E/loda-tracker/releases/latest), tap `Loda-Tracker.js` and tap **Download**.
3. Open the **Files** app, go to **Downloads**, hold `Loda-Tracker.js`, tap **Move**, and choose **iCloud Drive > Scriptable**.
4. Open Scriptable and tap **Loda-Tracker**. Enter your Loda login when it asks. Your list opens and the first check starts by itself.

No Scriptable folder in iCloud Drive? Open the downloaded file, copy all of its text, tap **+** in Scriptable, paste it, and name the script `Loda-Tracker`.

### 2. Make the refresh shortcut

Scriptable can't start itself, so Apple's Shortcuts app starts the checks.

1. In **Shortcuts**, tap **+**. Search for **Scriptable** and add **Run Script**.
2. Tap **Script** in the block and choose **Loda-Tracker**.
3. Tap the blue arrow in the block and set:

   | Switch | Set to |
   |---|---|
   | Open When Run | **Off** |
   | Allow Long Running | **On** |
   | Show When Run | **On** to see the result each time, otherwise off |

4. Name the shortcut exactly **Refresh Loda**. The arrow on the widgets looks for that name.
5. Tap **▶** to try it. After up to a minute it answers with something like "2 ready, 5 coming, 2 waiting".

### 3. Check by the clock

1. In Shortcuts, open **Automation**, tap **+** and choose **Time of Day**.
2. Pick a time and **Run Immediately**, then choose **Refresh Loda**.
3. Repeat for each time you want a check.

iOS decides whether a shortcut may run while the device is locked. If a check doesn't happen while it's locked, choose times when you normally use it.

### 4. Add widgets

1. Hold an empty place on the home screen, tap **Edit > Add Widget**, and choose **Scriptable**.
2. Hold the new widget, tap **Edit Widget**, and choose **Loda-Tracker** as the script.
3. Under **Parameter**, type what it should show:

   | Parameter | Shows |
   |---|---|
   | (empty) | The three numbers. A large widget adds the ready and coming lists |
   | `ready` | Packages you can pick up |
   | `coming` | Packages on the way |
   | `waiting` | Packages that aren't at Loda yet |
   | `next` | The next package to pick up, with its five stages |
   | part of a name | That package, for example `figure` |

Tap a widget to open your list. The arrow on medium and large widgets runs **Refresh Loda**.

### 5. An icon for your list (optional)

1. Make another shortcut with Scriptable's **Run Script** and choose **Loda-Tracker**. This time leave **Open When Run** on.
2. Name it **Loda Tracker**, tap the arrow beside the name, and choose **Add to Home Screen**. You can use [this picture](ios/Loda%20Tracker%20icon.png) as its icon.

**Updating:** replace the script in the Scriptable folder with the new one, or paste the new text over the old. Your login, orders and connections stay: they aren't kept in the script.

**If something goes wrong:** look under **More > Errors**. Scriptable keeps working on your data only while a check or the list is open, so leave the list open until a change is saved: the cloud next to the title then has a check mark.

## Online backup and sharing (optional)

The app works fully without these. Both use your own free accounts, and you connect them on the **Connectors** page of any of your devices. Vercel needs Neon connected first.

### 1. Neon: online backup and sync

1. In Loda Tracker, open **Connectors** and click **Connect Neon**, then **Open Neon**. Sign up or log in.
2. Create a new project just for this app. Pick the region closest to you, such as Singapore.
3. In the project, click **Connect** and copy the connection string. It starts with `postgresql://`. If the password is hidden, click **Show password** first.
4. Paste it into Loda Tracker and click **Connect**.

The app creates its own tables and makes the first backup. After that it saves after each check and each change.

**On your other devices,** connect to the same database with the same connection string and choose **Merge both**. Every order, name and tag is kept, and they stay in sync. Before a device joins, update Loda Tracker on all of them to 1.4.2 or newer: older versions can overwrite names and tags.

Loda allows one web login at a time, so your devices sign each other out. Each signs in again at its next check.

### 2. Vercel: sharing page

Do this on one device only. The others get the page through Neon.

1. Click **Connect Vercel**, then **Open Vercel**. Sign up or log in.
2. Create a token with access to your account. A short expiry is fine, because it's used only once.
3. Paste it into Loda Tracker and click **Connect**. It takes about a minute.

If your Vercel account already has a page made by Loda Tracker, the app asks whether to use it again or make a new one.

You don't need to set up a project, variables or a database yourself. You can delete the token in Vercel afterwards.

### 3. Share a link

1. On Windows, click the share button above the table. On a phone or iPad, tap **More > Share orders**. Then choose **New link**.
2. Pick one or more tags and click **Create link**, then **Copy**.

The page shows the last update your devices sent, so it works while they are off. To stop sharing, use **Turn off** next to a link, or **Disconnect** on the Connectors page to stop them all.

## Privacy

There is no Loda Tracker server and no analytics. Your data goes nowhere else unless you connect the accounts above or share a link. On Windows and Android, the hidden browser can only reach Loda's own servers: ads, maps, chat and trackers of other companies are blocked. If you use the virtual Android phone on Windows, the app also opens Loda's public Play Store page once a day to see the newest version number; nothing about you is sent.

| Data | Where it is |
|---|---|
| Orders, names, tags, results | On your device. Also in your own Neon database if you connect it |
| Loda phone number and password | Only on your device: encrypted by Windows or Android, or in the Keychain on iPhone and iPad. Used to sign in to Loda |
| Loda's signed-in session | Only on your device, in the hidden browser. Never in backups, logs or error reports |
| Neon connection string | Only on your device, protected the same way |
| Vercel token | Not saved. Used once during setup |
| Pickup messages, logs, screenshots | Only on your device |

**What someone with a link can see:** the name, tracking number, stage and history of orders with that link's tags.

**What they can't see:** other orders, orders without a tag, or any other tags on the orders they can see. Those are removed in the database, before anything is sent to the visitor. They can't change anything, and pickup messages are never shared.

**Good to know**

- Links contain a long random code, so they can't be guessed. But anyone who gets a link can open it until you turn it off.
- Order names are shown as you typed them, so don't put private notes in them.
- The sharing page has its own database login, stored in Vercel as a secret. It can only look up one link at a time.
- Loda Tracker only reads. In Loda it can press six things: open the login page, log in, view tracking, close tracking, open pickup messages, and say no to notifications. On anything unexpected it stops.
- Error reports exported as a zip contain screenshots and a copy of the page from your Loda account, without your password. Check them before you send them to anyone.

## For developers

| Folder | Contents |
|---|---|
| `app/` | The app: Python with a plain JavaScript interface in `app/ui` |
| `android/` | The Android app: the same Python code and screens (run with Chaquopy), with `mobile.py` for what Android does differently and `src/main/phone` for the layout |
| `ios/` | The Scriptable script for iPhone and iPad. `Loda Tracker.js` is made by `build.js` from the other files, so don't edit it by hand |
| `web/` | The sharing page: React, Tailwind and shadcn/ui, plus one Vercel function. The built page in `web/dist` is committed and ships with the app |
| `tests/` | Automatic tests |
| `packaging/` | The Inno Setup installer script |

**Build the installer:** run `build_windows.bat`. It installs Python 3.12 and Inno Setup if they're missing, and writes to `dist-windows`. For a new version, change `app/version.txt`.

**Build the Android app:** `gradlew assembleDebug` in `android/`, or `gradlew assembleRelease -Prelease` for phones, which needs your own signing key in `keystore.properties`. It needs JDK 17, the Android SDK and Python 3.12.

**Build the iPhone and iPad script:** `node ios/build.js`. Run it after changing `ios/`, `app/ui`, `app/loda_page.js`, `app/neon.py`, `web/dist` or the version. `python ios/stand_in.py <folder>` tries it on a PC with a made-up Loda site, database and Vercel. Scriptable has only JavaScript, so `ios/core.js` and `ios/online.js` repeat the rules of `app/store.py`, `app/neon.py` and `app/vercel.py`: change them together. `tests/test_ios.py` checks that they agree.

**Rebuild the sharing page** after changing `web/`:

```
cd web
npm ci
npm run build
```

An app update doesn't change a page that's already online. When there is a newer one, **Update page** appears on the Connectors page. It needs a Vercel token, and keeps the address and your links.

**How a check works:** `app/loda_page.js` runs inside Loda's own page and decides every step. It reads what the page itself receives and makes no requests of its own. `app/lodaweb.py` carries out its steps, `app/webview2.py` is the hidden browser, and `app/engine.py` is the Android way.

**Run the tests:**

```
.venv-win\Scripts\python -m unittest discover -s tests
```

The database tests need a local Postgres and are skipped without one: set `LODA_PG_BIN` to its `bin` folder. Some also need Node.js and OpenSSL. The browser tests use WebView2 on a fake Loda site; on a Mac, set `LODA_CHROME` to a `chrome-headless-shell`. No real accounts are used.

The Android way relies on the virtual phone being named `loda`, so don't rename it.
