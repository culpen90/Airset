# Run the Airset catalog worker

Anyone can run and modify this worker, including for a paid service. **Return every batch to Airset before using its results.** You can use the fresh results you generated commercially after submission. Other people’s results and the combined catalog remain subject to the [catalog data terms](../catalog/LICENSE.md).

## Prepare a local run

Read the [worker license](LICENSE.md) first. Use a GitHub account that can open public issues, [GitHub CLI](https://cli.github.com/), Python 3.11–3.14 and FFmpeg with ffprobe. Run on macOS, Linux or WSL from the repository root.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r catalog_worker/requirements.txt
gh auth login --hostname github.com
```

You do not need write access to Airset. The worker uses the authenticated GitHub CLI for public issue submission. On first use the classifier downloads and verifies its model locally.

Check source permissions separately before running. For example, [MusicBrainz’s API](https://musicbrainz.org/doc/MusicBrainz_API) has separate commercial access terms. By default the worker uses Discogs, MusicBrainz and Openmusic metadata. Use `--sources` followed by one or more of `discogs`, `musicbrainz` and `openmusic` to restrict those lookups. Video searches still use YouTube, Dailymotion and Vimeo. Airset cannot give permission to use third-party services or media.

## Run and contribute

Using `--contribute` accepts the worker license and authorizes **public submission under your GitHub account**. You license the contribution for noncommercial public reuse under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) and give culpen90 separate commercial permission. You keep your rights in the results you generate.

```sh
python -m catalog_worker run --count 5 --contribute
```

The worker checks your GitHub login before processing songs. It submits new results in batches to [Airset issues](https://github.com/culpen90/Airset/issues), prints the issue URLs and saves confirmed results in `.airset-worker/returned/`. The submitted data includes public metadata and identifiers, search outcomes, scores and segment timings when available. It excludes streams, artwork, headers, credentials, private libraries and internal retry state. The local ledger stays separate from the shared catalog.

Airset validates batches and stores them in [contributions](../catalog/contributions/). Repeated batches are deduplicated. New proposals require a different reviewer before publication. Unmatched, unavailable and deferred reports stay in the batch archive and cannot block future searches. The workflow closes the issue after the database update succeeds. A valid submission satisfies the return requirement regardless of the review outcome.

## Recover a failed submission

Keep the working directory. The next run retries outstanding results first. This command resubmits without analyzing more songs.

```sh
python -m catalog_worker submit --contribute
```

If you selected a different working directory with `--root`, use that same directory when retrying. Check `gh auth status --hostname github.com` if GitHub is unavailable. Do not use unsubmitted results. Never upload your whole working directory or the repository’s existing catalog.

To exercise the worker without posting, use the [fixture tests](../README.md#build).
