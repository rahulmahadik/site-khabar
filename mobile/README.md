# The phone app

The code of the small app for a worker and for the manager, made with Flutter. What it does is in [docs/mobile.md](../docs/mobile.md).

You need [Flutter](https://docs.flutter.dev/get-started/install) and the Android SDK. For the iPhone you need a Mac with Xcode.

## Run it

```sh
flutter run
```

The app has no server built in. It asks on the first start: the manager types the address, and the code that a worker scans holds it.

| Server | What to do |
| --- | --- |
| The demo | Choose **I am the manager**, type the address under **Try it live** in the [main README](../README.md), leave the password empty and press **Sign in**. Then choose who to be |
| Your own | Start it as in [Setup](../docs/setup.md), type its address and sign in with the manager's password |
| Your own, on the same computer as the emulator | Type `http://10.0.2.2:8000`. Only a test build takes an address without HTTPS |

To have the address filled in:

```sh
flutter run --dart-define=SERVER=https://site.example
```

To add a worker's phone, open the worker on the console, press **Add phone** and scan the code with the app.

## Build it for the iPhone

Open Xcode once, get its iOS platform, start a simulator and run the app:

```sh
xcodebuild -downloadPlatform iOS
open -a Simulator
flutter run
```

The name, the icon and the texts for the microphone and the camera are set. A server on the same Mac is reached at `http://localhost:8000`.

For your own iPhone, open `ios/Runner.xcworkspace` in Xcode, choose your team under **Signing & Capabilities**, connect the phone and run it from there.

## Test it

```sh
flutter analyze
flutter test
```

The part on the server has its own tests, from the main folder: `uv run pytest tests/test_apps.py`.

## Sign it with your own key

Make a key and keep it outside of this folder:

```sh
keytool -genkey -v -keystore /path/to/your.jks -keyalg RSA -keysize 4096 -validity 10000 -alias site
```

Write a file, also outside, with `storeFile`, `storePassword`, `keyAlias` and `keyPassword`, one on each line as `name=value`. Then:

```sh
SIGNING=/path/to/your/key.properties flutter build apk --release --target-platform android-arm,android-arm64
```

That is one file for new and for older phones. Without `SIGNING` the file gets the test key of your computer, which is only for trying it out.

## What is where

| Folder | What is in it |
| --- | --- |
| `lib` | The screens. They hold no rules, the server decides |
| `assets/words.json` | Every word in 11 languages, written by `uv run python -m app.app_words` from `app/words` |
| `fonts` | [Anek](https://github.com/EkType/Anek), under the [SIL Open Font License](fonts/LICENSE) |
| `android`, `ios` | The part for Android and the one for the iPhone, with my own drawing as the icon |

The other icons on the screens are the Material Icons that come with Flutter, under the Apache License 2.0.
