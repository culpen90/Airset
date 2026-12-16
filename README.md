# Airset

Airset is an audio-first music player for macOS and Android. Search by song or artist, start a collection, or choose **Review** to help check new catalog entries.

## Install

Download the build for your device from the [latest GitHub release](https://github.com/culpen90/Airset/releases/latest).

- **Android 8.0 or later** — Download and install the [signed APK](https://github.com/culpen90/Airset/releases/latest/download/Airset.apk). Use a current Android System WebView. If prompted, allow installation from the app you used to open the file.
- **macOS 12.3 or later** — Extract the [macOS ZIP](https://github.com/culpen90/Airset/releases/latest/download/Airset-macOS.zip), move **Airset.app** to Applications and open it. The app includes Apple Silicon and Intel executables. The first release is ad hoc signed. Apple documents the first-launch confirmation under [Safely open apps on your Mac](https://support.apple.com/en-us/102445).

![Airset’s Discover screen on macOS](docs/discover.png)

## Listen and watch

Tap a song to play the approved recording. In **Audio**, the seek bar follows the music and skips the reviewed intros, interruptions and endings. **Watch video** uses the full original video and its own timeline. The bottom player has play and skip controls. Click the artwork to open the larger player.

Search includes the shared approved catalog, starter tracks and links you saved. Airset refreshes the catalog from this repo and keeps the last successful copy for offline lookup. On Mac, ⌘K focuses search. **Add link** and Android sharing let you save a personal link. Bookmarks and history stay on your device.

## Review songs

Open **Review**, audition the proposed song cut, and check each skipped section against the full video. Choose **Approve** if the recording and cuts are right, or **Reject** if something is wrong. The button opens a prefilled GitHub issue and advances to the next song on your device.

Your decision and GitHub username will be public. Read the [data terms](catalog/LICENSE.md). If you agree, check both boxes to confirm you listened and grant the permissions below, then submit. Only the first valid decision for each proposal counts. Either decision earns 10 points on the leaderboard once recorded.

If you closed the form early, choose **Opened review forms → Return to queue**. If you submitted a form from an older app, you can edit the open issue. After reading and accepting the terms, paste this line directly below the checked listening box at the top of the issue and save.

```markdown
- [x] I license my review under CC BY-NC 4.0 and grant commercial use only to culpen90 under the [Airset data terms v1](https://github.com/culpen90/Airset/blob/v1.1.2/catalog/LICENSE.md).
```

## Reuse the catalog

Anyone can copy, analyze, adapt and share Airset’s original algorithm-generated data and public review contributions **for noncommercial purposes** under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). When sharing, credit Airset and its contributors, link to the source and license, and note any changes.

**Only [culpen90](https://github.com/culpen90) has separate commercial permission** for the combined catalog. Reviewers keep their rights in their own contributions. The [data terms and example credit](catalog/LICENSE.md) explain what is covered. The grant excludes the software, media, artwork, third-party metadata and private libraries.

## Run the algorithm yourself

Anyone may run or modify the [catalog worker](catalog_worker/), including for a paid service. **Every run must return its fresh catalog results to Airset**, whether commercial or noncommercial. Once submitted, you may use your own independently generated results commercially. This permission does not extend to the shared catalog or other contributors’ results.

Read the [worker license](catalog_worker/LICENSE.md) and [setup and submission guide](catalog_worker/README.md). The worker submits a public GitHub issue under your account, including unsuccessful search results. It keeps unconfirmed results for retry. Airset validates submissions and sends new matches to human review.

## Shared catalog

The [catalog workflow](.github/workflows/catalog.yml) runs in bounded batches on a standard Ubuntu runner. It requests a run every five minutes on this public repository. GitHub may delay scheduled jobs. One worker at a time writes to the default branch. The repo contains metadata, scores, timestamps, review decisions and processing checkpoints. The apps resolve the media from its source at playback.

1. Rotate between three metadata catalogs. Discogs contributes randomly sampled releases and their tracklists. MusicBrainz supplies recordings from randomly selected ID prefixes, and Openmusic supplies tracks from its publisher’s live search and album shelves. Each batch reads current source metadata and records when it obtained a new song. The worker honors individual service cooldowns and can continue with the other sources. The dates in [source status](catalog/feed.json) reflect Airset’s reads. [Discogs dump mirror](https://huggingface.co/datasets/tompipe/discogs) · [MusicBrainz API](https://musicbrainz.org/doc/MusicBrainz_API) · [Openmusic server and catalog](https://github.com/OatsCG/Openmusic-Server-Specs)
2. Search YouTube, Dailymotion and Vimeo. The default Vimeo source is a site-scoped video index. Setting the optional repository secret `VIMEO_ACCESS_TOKEN` enables Vimeo's API. Filter by artist, title and version, then inspect accessible candidates for moving video and available stream quality. Normalize audio bitrate and picture resolution and combine them with an equally weighted harmonic mean. A weaker soundtrack or picture lowers the combined score.
3. Compare against a full reference recording when one is available. Otherwise the YAMNet classifier looks for sustained speech and silence. The analyzer retains uncertain passages for the reviewer. If some searches fail, a viable proposal is marked `partialSearch`. If all fail, the worker backs off before retrying.
4. Save one proposal per song. Stable native recording IDs, ISRCs, artist and versioned title, and duration help identify recordings that occur in multiple sources or editions. Completed, rejected and unmatched songs stay in the ledger across runs. A transient failure can be tried three times. Accepted and rejected decisions are tied to a fingerprint of the specific proposal.
5. Publish only human-approved matches to [the searchable database](catalog/matches.json). The [pending queue](catalog/pending.json), [scores](catalog/reviewers.json) and [processing history](catalog/history/) are stored alongside it. Matches added by the worker start in the pending queue.

The twelve starter tracks use streams from the artists, music archives and NPR’s Tiny Desk concert podcast. Each track links to its audio source, video and available license. For additional public video links, the bundled resolver requests a playable stream on the device. It prefers a separate audio stream and can play the soundtrack of a combined stream when necessary. Streams require an internet connection. A source can restrict individual recordings or require sign-in on its own player.

## Build

The two native hosts package the same interface from `web/`. No development server or API keys are required to run the packaged apps.

```sh
./mac/build.sh
./android/build.sh
node --test tests/*.test.cjs
```

The Mac build uses Xcode’s Swift 6 toolchain, Python 3, CMake and the standard macOS packaging tools. It downloads and verifies the pinned resolver and JavaScript runtime on the first build. The Android build uses JDK 17, Android SDK 36, Python 3.11 and the included Gradle wrapper. It packages Python and the stream resolver into the APK. The Android script reuses its signing key under `~/.android/airset-signing`. Retain this directory for compatible app updates. An existing keystore can be selected via `AIRSET_KEYSTORE` and `AIRSET_STORE_PASSWORD`, with the key alias `airset`.

To test the worker locally, install FFmpeg (including ffprobe), then run the following from the repository root. Tests use fixtures and submit nothing. The worker uses Python 3.11–3.14 and a local cache for its verified audio model. The app itself runs without these build dependencies.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r catalog_worker/requirements.txt
python -m unittest discover -s tests
```

## Artwork and credits

Track thumbnails load from their video providers. Airset’s collection covers also serve as offline artwork for the starter tracks. Track credits and links to audio sources, videos and available licenses are included in the player and [catalog](web/catalog.js). The feature banner and collection covers are original Airset artwork.
