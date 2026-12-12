# Local legal corpus

The official legal texts used by the system are stored **here, in git**. They are not fetched
from source APIs at run time. Ingestion, embedding and evaluation read only this folder, so
runs are reproducible, work offline and cost nothing.

```
corpus/
  manifest.yaml                         which acts we want and where each comes from
  <jurisdiction>/<slug>/metadata.yaml   verified facts about the act + one entry per stored file
  <jurisdiction>/<slug>/files/          the files, byte-for-byte as downloaded
```

Every stored file has its `source_url`, `retrieved_at`, `sha256`, language and language authority.
Its validity dates are recorded **only if the source states them**. `python -m app.ingestion.corpus verify`
(run in CI and in the tests) fails if a file is missing, changed after registration, or not registered.

## Current contents

| Act | Source | How it gets here | Files |
|---|---|---|---|
| Vlaams Woninghuurdecreet (2018) | Vlaamse Codex | `python -m app.ingestion.fetch` | downloaded 2026-12-12: full text, all 84 current article versions |
| Décret wallon relatif au bail d'habitation (2018) | Wallex | `python -m app.ingestion.fetch` | **10 dated FR versions, 2018-09-01 to today**, downloaded 2026-12-12 |
| Code bruxellois du Logement | Justel | by hand (robots rules refuse automation) | FR consolidated PDF (amendments published up to 2026-06-26), added 2026-12-12. NL still to add |

## Known gaps

* **Flemish history:** the Codex `VolledigDocument` gives only the *current* version of each article,
  with its own start date (77 from 2019-01-01, 5 from 2021-01-01, 2 from 2023-06-09). Earlier wordings
  of the changed articles are not in it, and `ArtikelversieRelaties` came back empty. Historical
  Flemish versions still need another route (to investigate in Phase 2).
* **Wallonia in NL/DE:** only the French versions are stored. Wallex has NL and DE translations, but
  their ELI URL pattern is not confirmed yet.

## Refreshing the corpus

Run this from `backend/`, on a machine that can reach the sources:

```bash
python -m app.ingestion.fetch --dry-run    # list what would be downloaded
python -m app.ingestion.fetch              # download, store, register (3 s between requests, robots.txt respected)
python -m app.ingestion.corpus verify
git add ../corpus && git commit -m "corpus: refresh"
```

Re-running is safe. Unchanged content is recognised by its hash and not stored again. Changed
content is stored as a **new file**, so old versions are never overwritten.

## Adding a file by hand (Justel, or any source without automated access)

1. Download the official file in a browser.
2. Register it, recording exactly where it came from:

```bash
python -m app.ingestion.corpus add brussels/code-bruxellois-du-logement ~/Downloads/2013A31614_F.pdf \
  --name justel-consolidated-2026-12-12.fr.pdf --kind consolidated_text --format pdf \
  --language fr --authority authentic --consolidated \
  --source-url https://www.ejustice.just.fgov.be/img_l/pdf/2003/07/17/2013A31614_F.pdf
```

Add `--valid-from` / `--valid-to` only when the source itself states them.

## Licensing

Belgian official acts are generally not protected by copyright, but consolidated databases can be
protected by a database right. Check each source's terms before committing its files. **This
repository is public.**

* **Justel / Moniteur belge:** free reuse, including commercial. Citing the source and date is recommended
  ([terms](https://www.ejustice.just.fgov.be/img_2024/pdf/GebruiksvoorwaardenFR.pdf)).
* **Wallex:** free reuse, including commercial. Citing the source and date is recommended
  ([legal notice](https://wallex.wallonie.be/files/pdfs/0/OTHER_DA_Mentions_l%C3%A9gales_du_site_WALLEX.pdf)).
* **Vlaamse Codex:** *to confirm.* The Flemish model licence for free reuse (attribution required) is the
  likely regime, but it was not found stated for the Codex. The project owner chose to publish the Codex files on 2026-12-12 while this is still unconfirmed.

Only texts published in the Moniteur belge are authentic. All three sources are consolidations
without official status, and the metadata says so.
