# Airset catalog

Anyone can use, adapt and share Airset’s original catalog data **noncommercially with credit** under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Only [culpen90](https://github.com/culpen90) receives separate commercial permission. See the [data terms and example credit](LICENSE.md).

You can also [run the worker yourself](../catalog_worker/README.md). The [worker license](../catalog_worker/LICENSE.md) permits commercial use of your own independently generated results once you submit them to Airset. It grants no commercial rights to this shared catalog.

| File | Contents |
| --- | --- |
| [matches.json](matches.json) | Human-approved matches, quality scores, music segments and review receipts |
| [pending.json](pending.json) | Algorithmic proposals awaiting review |
| [reviewers.json](reviewers.json) | Public review counts by GitHub username |
| [history/](history/) | Processing records, including approved and rejected proposals, as one JSON object per line |
| [contributions/](contributions/) | Validated self-hosted batches with their GitHub issue, contributor and worker terms version |
| [feed.json](feed.json) | Source sampling times and retry checkpoints |

For example, this command extracts the proposed cut times and scores for approved matches. Each `musicSegments` pair gives the start and end in seconds on the original video timeline.

```sh
curl -fsSL https://raw.githubusercontent.com/culpen90/Airset/main/catalog/matches.json |
  jq '.[] | {songKey, reviewId, musicSegments, qualityScore, confidence}'
```

Imported fields such as song titles, artist names, provider IDs and artwork URLs remain subject to their sources’ terms. The data license gives no rights to the recordings or videos.
