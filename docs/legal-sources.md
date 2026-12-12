# Legal sources and access methods

Status of each source as checked on **2026-12-12**.

> **Storage decision (2026-12-12):** legal texts are downloaded **once** and committed to
> [`corpus/`](../corpus/README.md) with their metadata. Ingestion reads those files only. The
> "connectors" described below are used only by the one-time downloader (`app/ingestion/fetch.py`)
> or as instructions for manual download. "Verified" means a real
request or an official page confirmed it on that date. Anything else is marked
*to confirm*. No connector is implemented yet (Phase 2).

## Why four jurisdictions

Since the 6th State Reform, residential leases are a **regional** competence
(transferred on 1 July 2014; the Brussels, Flemish and Walloon lease texts below are the result). Each region now has its own lease law, and the
federal Civil Code only provides the general lease rules. The system must
therefore always resolve the property's region before applying any rule.

| Jurisdiction | Core residential lease text (initial corpus) | Where the text comes from |
|---|---|---|
| Brussels-Capital | Code bruxellois du Logement / Brusselse Huisvestingscode (ordinance of 17 July 2003, rewritten by the ordinance of 11 July 2013; lease rules added by the ordinance of 27 July 2017) | Justel |
| Flanders | Vlaams Woninghuurdecreet (decree of 9 November 2018), plus the Vlaamse Codex Wonen van 2021 for housing quality (*to confirm*) | Vlaamse Codex API |
| Wallonia | Décret du 15 mars 2018 relatif au bail d'habitation, plus the Code wallon de l'habitation durable for housing quality (*to confirm*) | Wallex |
| Federal | Civil Code, general lease rules (old Civil Code, Book III, Title VIII, *article range to confirm*). New **Book 7 "Special contracts"** of the Civil Code (Act of 22 July 2026) | Justel |

**Book 7 of the new Civil Code** was reported adopted by the Act of 22 July 2026
(Moniteur belge of 23 September 2026), entering into force on **1 September 2027**,
with a general lease regime that does not replace the specific residential
lease statutes. This came from a law-firm article
([Chambers](https://chambers.com/articles/new-book-7-of-the-belgian-civil-code-what-you-need-to-know)),
not from the Moniteur itself: **to confirm against the official publication.**
It is a real test case for "future-effective legislation" in the temporal model.

## Source by source

### Federal: Moniteur belge / Justel (SPF Justice)

* **ELI (verified, via the EU ELI register):** `https://www.ejustice.just.fgov.be/eli/{type}/{yyyy}/{mm}/{dd}/{numac}/{justel|moniteur}`
  where type is `constitution`, `loi`, `decret`, `ordonnance` or `arrete`.
  `/moniteur` is the Moniteur text, `/justel` the consolidated version.
  Source: [EUR-Lex ELI register, Belgium](https://eur-lex.europa.eu/eli-register/belgium.html).
* **Official PDF (verified link pattern):** `https://www.ejustice.just.fgov.be/img_l/pdf/{yyyy}/{mm}/{dd}/{numac}_F.pdf`,
  for example the Brussels Housing Code, as linked from
  [be.brussels](https://be.brussels/fr/logement/soutien-aux-acteurs-du-logement/code-bruxellois-du-logement).
* **Legal status:** only the text published in the Moniteur belge is authentic;
  Justel consolidations have no authentic or official status.
* **Reuse (verified):** the [terms of use](https://www.ejustice.just.fgov.be/img_2024/pdf/GebruiksvoorwaardenFR.pdf)
  allow free reuse, including commercial, with source and date cited. They say nothing about automated access.
* **Automated access: blocked for now.** A fetch of an `/eli/.../justel` page was refused
  for robots rules on 2026-12-12. No public bulk API was found.
* **Decision:** **manual ingestion workflow.** A curator downloads the official HTML or PDF,
  registers it with its URL, numac, publication date and effective dates, and the
  pipeline processes the stored file. We can revisit this if SPF Justice grants access
  or publishes a bulk service.

### Brussels-Capital Region

* The official portal [be.brussels](https://be.brussels/fr/logement/soutien-aux-acteurs-du-logement/code-bruxellois-du-logement)
  points to the Justel consolidation and PDF of the Housing Code:
  `https://www.ejustice.just.fgov.be/eli/ordonnance/2003/07/17/2013A31614/justel`.
* There is no separate Brussels legislation database, so Brussels uses the **Justel manual workflow**.
* Brussels ordinances are adopted in French and Dutch, and both are authentic.

### Flemish Region: Vlaamse Codex

* **Public JSON API (verified, answered on 2026-11 per fetch cache):** base `https://codex.opendata.api.vlaanderen.be/api/`
  * `GET /WetgevingDocument?skip={n}&take={n}` returns a paged list (`TotaalAantal` was 39,923 documents)
  * `GET /WetgevingDocument/{id}` returns metadata: `Datum` (enactment), `BSDatum` (publication),
    `StartDatum`/`EindDatum` (validity), `Numac`, `Opschrift`, `IsFederaal`
  * `GET /WetgevingDocument/{id}/VolledigDocument` returns the full text: every article version with its text (`Tekst`) and its own `StartDatum`/`EindDatum` (verified 2026-12-12: 84 article versions for the Woninghuurdecreet)
  * `GET /WetgevingDocument/{id}/Structuur?includeArtikelen=true` returns the hierarchy only, **without article text**
  * `GET /WetgevingDocument/{id}/ArtikelversieRelaties`, `/DocumentRelaties`, `/HoofdstukVersieRelaties`, `/Errata`, `/ExterneLinks`
* **Example (verified):** id `1029963` is the Vlaams Woninghuurdecreet, dated 2018-11-09,
  BS 2018-12-07 page 96253, numac 2018015087, `StartDatum` 2019-01-01.
* The endpoint paths match the open-source harvester of the Flemish Agency for Local
  Government ([lblod/vlaamse-codex-harvester](https://github.com/lblod/vlaamse-codex-harvester)).
* **Legal status (verified, [Codex FAQ](https://codex.vlaanderen.be/FAQ.aspx)):** "an unofficial consolidation"
  of Flemish regulations from 1959 onwards. Only texts published in full in the Belgisch Staatsblad are included.
* *To confirm:* licence, rate limits, and whether historical article versions are fully exposed.
  
* **Decision:** automated JSON API connector (Phase 2), cross-checked against the Staatsblad PDF.

### Walloon Region: Wallex (Service public de Wallonie)

* **Dated ELI versions (verified):** every consolidated version has its own URL, e.g.
  `https://wallex.wallonie.be/eli/loi-decret/2018/03/15/2018201408/2024/07/01`
  (lease decree, version in force from 2024-07-01). The page lists all versions with their
  validity periods, from the first one (2018-09-01 to 2019-02-28) onwards.
* Pages give the Moniteur reference (M.B. 28/03/2018, p. 30498), the list of amending acts
  and court-ruling notes, and are available in **FR, NL and DE**.
* Wallex also includes Constitutional Court rulings affecting the texts (since 2020).
* *To confirm:* reuse terms, robots rules and acceptable crawl rate. No API is documented.
* **Decision:** ELI HTML connector with polite rate limiting, once the terms are confirmed.
  Until then, the manual workflow.

### Case law (Phase 2+, not in the first corpus)

* **Juportal (verified URL pattern):** `https://juportal.be/content/{ECLI}`, with ECLI format
  `ECLI:BE:{court}:{year}:{type}.{serial}`. Source: [e-Justice portal, ECLI Belgium](https://e-justice.europa.eu/topics/legislation-and-case-law/european-case-law-identifier-ecli/be_en).
  No official bulk API was found. Coverage is partial, because not every decision is published.
* **Constitutional Court:** rulings published on const-court.be. *Access method to confirm.*
* **Decision:** case law is out of scope for the first ingestion. It is only linked by ECLI when cited.

## Rules every connector must follow

1. Store the raw response (`raw_documents`, with sha256) before parsing it.
2. Never derive an effective date from a publication date. Leave it null if unknown.
3. Record `language_authority`: for example, the NL text of a Walloon decree is an
   official translation, not an authentic text.
4. Mark consolidations as non-authentic and keep the Moniteur PDF URL whenever it is known.
5. Identify the client honestly, rate-limit, and respect robots rules and terms.
