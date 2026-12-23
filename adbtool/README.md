# ADBTool

Interactive adb toolkit: remove or disable apps with safety rules and undo, take screenshots and recordings, mirror the phone or TV to a browser.

## Install
- Mint: `sudo apt install adb`
- Termux: `pkg install android-tools python`

Turn on USB or wireless debugging on the device.

## Run
```bash
python3 adbtool.py           # menu
python3 adbtool.py --setup   # ask the setup questions again
```
Keep `adbtool.py`, `adbcore.py`, `common.py`, `webmirror.py` and `apps_db.json` together.

## Warnings
- Removing system apps can break a device. Disable first, and test before uninstalling.
- The web mirror gives control of the device to anyone who has the link. Use it only on a network you trust.
