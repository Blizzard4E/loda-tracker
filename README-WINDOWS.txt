LODA TRACKER - building the Windows installer
=============================================

1. Unzip this folder anywhere on your Windows PC (e.g. Desktop).
2. Double-click build_windows.bat.
   - It installs Python 3.12 and Inno Setup if they're missing (Windows may ask
     you to agree to winget's terms the first time - type Y).
   - About 5 minutes later, a folder opens with:
         dist-windows\Loda Tracker Setup.exe
3. Run "Loda Tracker Setup.exe". No admin rights needed.
4. The app opens on its setup wizard:
   - Step 1 downloads the Android emulator (about 3.5 GB, once).
   - Step 2 opens the virtual phone: install Loda from the Play Store and log in.
   - Step 3 runs the first check.

UPDATING AN EXISTING INSTALLATION
Wait for any check to finish, then right-click the Loda Tracker tray icon and
choose Quit. Run the new installer. It reuses your existing virtual phone,
orders and settings.

Setup names the virtual phone "loda" automatically. Keep this name. The
tracker checks the name before connecting, so you can leave a USB phone
plugged in. The emulator number in the journal can change between starts.

SHARING WITH FRIENDS
"Loda Tracker Setup.exe" is the only file they need. It contains the whole app.
Each friend's setup wizard downloads the emulator on their own PC, and they log in
with their own Loda account.
- Windows SmartScreen will warn "Windows protected your PC" because the installer
  isn't signed with a paid certificate. Click "More info" -> "Run anyway".
- Their PC needs virtualization turned on (Windows Hypervisor Platform). Step 1 of
  the wizard checks this and says if it's missing.
- Windows on ARM (e.g. Snapdragon laptops) isn't supported: the Android emulator
  doesn't run there.

IF SOMETHING GOES WRONG
- The build stops: send a screenshot of the build window (scroll up to the first
  error line).
- The app's setup or a check fails: open the Errors tab, click the error, and use
  "Export as zip". Send that zip.

UNINSTALL
Settings -> Apps -> Loda Tracker -> Uninstall. Your orders and the Android
emulator stay in %LOCALAPPDATA%\LodaTracker; delete that folder to remove them too.
