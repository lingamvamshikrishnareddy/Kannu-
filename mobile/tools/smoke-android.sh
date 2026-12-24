#!/usr/bin/env bash
# Installs the APK on a running emulator, opens it and looks for the sign-in screen.
set -euo pipefail
adb install -r mobile/android/app/build/outputs/apk/release/app-release.apk
adb logcat -c
adb shell monkey -p app.pehrio.mobile -c android.intent.category.LAUNCHER 1
for _ in $(seq 30); do
  sleep 3
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1 || continue
  adb pull /sdcard/ui.xml ui.xml >/dev/null
  if grep -q 'Sign in' ui.xml; then
    adb exec-out screencap -p > screen.png
    echo "The app shows:"
    grep -o 'text="[^"]\+"' ui.xml | sort -u
    exit 0
  fi
done
adb exec-out screencap -p > screen.png
echo "The sign-in screen did not appear"
adb logcat -d -s AndroidRuntime:E ReactNativeJS:V | tail -60
exit 1
