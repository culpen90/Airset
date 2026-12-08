# Airset

Airset is an audio-first music player for macOS and Android. Choose **Play mix** for a first listen, play a track from a collection, or paste a YouTube, Vimeo, or Dailymotion video under **Add link**. On Android you can also share a video link directly to Airset.

## Install

Download the build for your device from the [latest GitHub release](https://github.com/culpen90/Airset/releases/latest).

- **Android 8.0 or later** — Download and install the [signed APK](https://github.com/culpen90/Airset/releases/latest/download/Airset.apk). Use a current Android System WebView. If prompted, allow installation from the app you used to open the file.
- **macOS 12.3 or later** — Extract the [macOS ZIP](https://github.com/culpen90/Airset/releases/latest/download/Airset-macOS.zip), move **Airset.app** to Applications and open it. The app includes Apple Silicon and Intel executables. The first release is ad hoc signed. Apple documents the first-launch confirmation under [Safely open apps on your Mac](https://support.apple.com/en-us/102445).

![Airset’s Discover screen on macOS](docs/discover.png)

## Listen and watch

Tap a track to start audio. The bottom player has play and skip controls. Select the track artwork for the larger player with a seek bar, credits and an **Audio / Video** switch. The video button in the bottom bar opens the video directly. Airset carries the playback position across the switch where the source supports seeking. Some recordings include a different introduction in the music video.

Search starts in your local library. Select **YouTube** or **Dailymotion** for live results from that service. Select **Vimeo** and open its search page, choose a video and use **Add to Airset**. On Mac, ⌘K focuses search. Bookmarks and listening history are stored on each device.

The twelve starter tracks use streams from the artists, music archives and NPR’s Tiny Desk concert podcast. Each track links to its audio source, video and available license. For additional public video links, the bundled resolver requests a playable stream on the device. It prefers a separate audio stream and can play the soundtrack of a combined stream when necessary. Streams require an internet connection. A source can restrict individual recordings or require sign-in on its own player.

## Build

The two native hosts package the same interface from `web/`. No development server or API keys are required to run the packaged apps.

```sh
./mac/build.sh
./android/build.sh
node --test tests/providers.test.cjs
```

The Mac build uses Xcode’s Swift 6 toolchain, Python 3, CMake and the standard macOS packaging tools. It downloads and verifies the pinned resolver and JavaScript runtime on the first build. The Android build uses JDK 17, Android SDK 36, Python 3.11 and the included Gradle wrapper. It packages Python and the stream resolver into the APK. The Android script reuses its signing key under `~/.android/airset-signing`. Retain this directory for compatible app updates. An existing keystore can be selected via `AIRSET_KEYSTORE` and `AIRSET_STORE_PASSWORD`, with the key alias `airset`.

## Artwork and credits

Track thumbnails load from their video providers. Airset’s collection covers also serve as offline artwork for the starter tracks. Track credits and links to audio sources, videos and available licenses are included in the player and [catalog](web/catalog.js). The feature banner and collection covers are original Airset artwork.
