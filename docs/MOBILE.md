# Phone app

One React Native (Expo) app for Android and iPhone. It signs in to your own Pehrio server.

## Try it

- **Android, no accounts needed:** on GitHub open Actions, "Android app", press Run workflow, and download the APK from
  the finished run. It is signed with a test key: fine for trying, not for the Play Store.
- **While developing:** `cd mobile && npm install && npx expo run:android` (or `run:ios` on a Mac).

## Push messages

Alerts show while the app is open without any setup. To get them when it is closed:

1. Make a free account at expo.dev. In `mobile`, run `npx eas-cli init`. It writes a project id into `app.json`.
2. Android: make a Firebase project, download `google-services.json`, set `expo.android.googleServicesFile` to it, and
   upload the FCM V1 key with `npx eas-cli credentials`.
3. iPhone: needs a paid Apple Developer account. `npx eas-cli credentials` sets up the key.
4. Build again, sign in, and press "Send alerts to this phone" under Account.

Push messages contain the kind of alert and the camera's name, never a picture, because they pass through Expo, Google
and Apple.

## Stores

Choose your own app id in `app.json` (`app.pehrio.mobile` is a placeholder), then `npx eas-cli build` and
`npx eas-cli submit`. You need a Google Play and an Apple Developer account and a privacy policy.
