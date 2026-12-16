# Airset catalog worker license v1

## Permission to run the worker

[culpen90](https://github.com/culpen90) grants anyone a worldwide, nonexclusive, royalty-free license to copy, run and modify Airset’s original code in `catalog_worker/` for personal, research, nonprofit **or commercial** purposes, including running it as part of a paid service. This permission is conditional on returning the results described below. It applies equally to modified copies and to runs you perform for someone else. Keep this notice with your copies.

You may use **your own independently generated results** commercially once you have submitted them as required. You retain your rights in your contributions. The grant does not cover the app, the shared database or results obtained from other people’s runs. It does not authorize repackaging or processing existing Airset data to obtain commercial rights to it.

## Return every batch

For each run, submit all fresh catalog results to [Airset’s database](https://github.com/culpen90/Airset/tree/main/catalog) at the end of the batch, before using or distributing the results. This applies to commercial and noncommercial runs. Use the [contribution instructions](README.md) and the supported submission format. Return the following data when produced.

- Public recording identifiers, source attribution, descriptive metadata and processing outcomes, including unsuccessful searches.
- Proposed matches, provider and video identifiers, quality measurements and scores, music intervals, analysis method and confidence.

Do not submit media, private data, credentials, temporary playback links, request headers, raw logs or local machine state. Runs producing no catalog data, such as tests with synthetic fixtures, require no submission. Use only sources and inputs you have permission to process and contribute publicly.

A complete, valid submission to the official repository satisfies the return condition, even if Airset later declines or deduplicates it. You need not wait for editorial approval. If delivery fails, keep the results queued and retry as soon as service resumes. Do not use the results in the meantime. Do not disable, bypass or redirect the return requirement. Airset’s own workflow returns its results by writing directly to the same database.

## Rights in returned data

For the rights you control in the submitted data, you make two separate grants when submitting.

1. You license the contribution to everyone under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) as described in the [Airset catalog data terms](https://github.com/culpen90/Airset/blob/v1.1.2/catalog/LICENSE.md).
2. You give [culpen90](https://github.com/culpen90) (GitHub account ID `285057859`) a worldwide, nonexclusive, royalty-free license for the duration of those rights to use, copy, analyze, adapt, publish and distribute the contribution commercially, including in paid products and services.

Only culpen90 receives this separate commercial permission. Running the worker gives you no commercial license to the combined Airset database or to other contributors’ work. Your GitHub identity and submissions are public.

## Limits

This license covers only rights that culpen90 can grant. Dependencies, models, source data, services and media have their own terms. It does not restrict independent implementations, unprotected facts or uses already permitted by law. If you breach the return condition, permission to use the worker under this license ends until you remedy the breach. Grants already made for submitted results remain in effect. The worker is provided as is, without warranty to the extent allowed by law.
