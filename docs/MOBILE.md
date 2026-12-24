# Phone app

One React Native (Expo) app for Android and iPhone. It signs in to your own Pehrio server.

## Try it on Android without any account

On GitHub open Actions, "Android app", the latest finished run, and download `pehrio-android`. Unpack it on the phone,
open the APK and allow the installation. It is signed with a test key: fine for trying, not for the Play Store.

## Build for Android and iPhone with EAS

EAS is Expo's build service. It builds both apps in the cloud; you don't need a Mac.

```sh
cd mobile
npm install
npx eas-cli login          # a free account from expo.dev
npx eas-cli init           # writes your project id into app.json
npx eas-cli build --profile preview --platform android     # an APK with your own key
npx eas-cli build --profile preview --platform ios         # needs a paid Apple Developer account
```

At the end it shows a QR code to install the app. For an iPhone, first run `npx eas-cli device:create` to register it.

**Address to enter in the app:** the one you open Pehrio with, such as `https://cameras.example.com`. While testing in
the same building, `http://192.168.x.x:8000` also works; other `http` addresses are refused.

## Push messages

Alerts show while the app is open without any setup. To get them when it is closed:

1. Run `npx eas-cli init` as above.
2. Android: make a Firebase project, download `google-services.json`, set `expo.android.googleServicesFile` to it, and
   upload the FCM V1 key with `npx eas-cli credentials`.
3. iPhone: needs a paid Apple Developer account. `npx eas-cli credentials` sets up the key.
4. Build again, sign in, and press "Send alerts to this phone" under Account.

Push messages contain the kind of alert and the camera's name, never a picture, because they pass through Expo, Google
and Apple.

## Stores

Choose your own app id in `app.json` (`app.pehrio.mobile` is a placeholder; it can't be changed after the first release),
then run `npx eas-cli build --profile production` and `npx eas-cli submit`. You need a Google Play and an Apple Developer
account and a privacy policy.
