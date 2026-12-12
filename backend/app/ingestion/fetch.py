"""One-time downloader that fills the local corpus from the sources that allow it.

This is the only code that talks to a legal source, and it runs only when a
person decides to refresh the corpus. Everything else reads `corpus/`.

    python -m app.ingestion.fetch --dry-run        show what would be downloaded
    python -m app.ingestion.fetch                  download, store, register
    python -m app.ingestion.fetch --only flanders/vlaams-woninghuurdecreet

Rules it enforces: robots.txt is respected, requests are spaced out
(--delay, default 3 s), every response is stored byte-for-byte, and unchanged
content is not stored twice. Manual sources (Justel) are only listed, with
their instructions.
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.ingestion.corpus import (
    DEFAULT_CORPUS_ROOT,
    ManifestEntry,
    load_document,
    load_manifest,
    register_file,
    sha256_file,
)

logger = logging.getLogger("corpus.fetch")
USER_AGENT = "BelgianHousingLegalAI-corpus-fetcher/0.1 (one-off download for a research project)"
CODEX_API = "https://codex.opendata.api.vlaanderen.be/api/WetgevingDocument"


@dataclass(frozen=True)
class Download:
    url: str
    file_stem: str  # final name gets the retrieval date and extension
    extension: str
    fields: dict  # StoredFile fields other than the computed ones


def plan(entry: ManifestEntry) -> list[Download]:
    """Turn a manifest entry into concrete downloads. Pure function, no network."""
    if entry.access == "manual":
        return []
    if entry.source == "vlaamse_codex":
        doc_id = entry.source_document_id
        base = f"{CODEX_API}/{doc_id}"
        common = {"format": "json", "is_consolidated": True}
        nl = {"language": "nl", "language_authority": "authentic"}
        return [
            Download(base, f"codex-{doc_id}-metadata", "json", {**common, "kind": "metadata"}),
            Download(
                f"{base}/VolledigDocument",
                f"codex-{doc_id}-full-document",
                "nl.json",
                {
                    **common,
                    **nl,
                    "kind": "consolidated_text",
                    "notes": (
                        "Codex consolidation (unofficial): table of contents plus every article version, "
                        "each with its text (Tekst) and its own StartDatum/EindDatum."
                    ),
                },
            ),
            Download(
                f"{base}/ArtikelversieRelaties",
                f"codex-{doc_id}-article-versions",
                "json",
                {**common, "kind": "relations"},
            ),
            Download(
                f"{base}/DocumentRelaties",
                f"codex-{doc_id}-document-relations",
                "json",
                {**common, "kind": "relations"},
            ),
        ]
    if entry.source == "wallex":
        out = []
        for v in entry.versions:
            for lang in entry.languages:
                if lang != "fr":
                    continue  # only the FR ELI URL pattern is verified; NL/DE to add once confirmed
                out.append(
                    Download(
                        str(v.url),
                        f"wallex-version-{v.valid_from.isoformat()}",
                        "fr.html",
                        {
                            "kind": "consolidated_text",
                            "format": "html",
                            "language": "fr",
                            "language_authority": "authentic",
                            "is_consolidated": True,
                            "valid_from": v.valid_from,
                            "valid_to": v.valid_to,
                            "notes": "Validity period as listed by Wallex for this version.",
                        },
                    )
                )
        return out
    raise ValueError(f"no automated plan for source {entry.source!r}")


class PoliteClient:
    def __init__(self, delay: float, client: httpx.Client | None = None):
        self.delay = delay
        self.client = client or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True)
        self._robots: dict[str, RobotFileParser] = {}
        self._last = 0.0

    def _wait(self) -> None:
        pause = self.delay - (time.monotonic() - self._last)
        if pause > 0:
            time.sleep(pause)
        self._last = time.monotonic()

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp = RobotFileParser()
            self._wait()
            r = self.client.get(f"{origin}/robots.txt")
            # No robots.txt (4xx) means no restriction; a server error means "don't know": stay out.
            rp.parse(
                r.text.splitlines()
                if r.status_code == 200
                else []
                if r.status_code < 500
                else ["User-agent: *", "Disallow: /"]
            )
            self._robots[origin] = rp
        return self._robots[origin].can_fetch(USER_AGENT, url)

    def get(self, url: str) -> httpx.Response:
        self._wait()
        r = self.client.get(url)
        r.raise_for_status()
        return r


def fetch_entry(entry: ManifestEntry, root: Path, http: PoliteClient, dry_run: bool) -> dict:
    stats = {"downloaded": 0, "unchanged": 0, "blocked": 0, "failed": 0}
    doc_dir = root / entry.path
    known = {f.sha256 for f in load_document(doc_dir).files}
    today = datetime.now(UTC).date().isoformat()
    for d in plan(entry):
        if dry_run:
            logger.info("would fetch %s", d.url)
            continue
        if not http.allowed(d.url):
            logger.warning("robots.txt disallows %s, skipped (use the manual workflow)", d.url)
            stats["blocked"] += 1
            continue
        try:
            r = http.get(d.url)
        except httpx.HTTPError as exc:
            logger.error("failed %s: %s", d.url, exc)
            stats["failed"] += 1
            continue
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(r.content)
        tmp_path = Path(tmp.name)
        try:
            if sha256_file(tmp_path) in known:
                stats["unchanged"] += 1
                continue
            name = f"{d.file_stem}-{today}.{d.extension}"
            n = 2
            while (doc_dir / "files" / name).exists():  # changed again on the same day: keep both
                name = f"{d.file_stem}-{today}-{n}.{d.extension}"
                n += 1
            register_file(
                doc_dir,
                tmp_path,
                target_name=name,
                retrieval_method="automated",
                source_url=str(r.url),
                **d.fields,
            )
            stats["downloaded"] += 1
        finally:
            tmp_path.unlink(missing_ok=True)
    return stats


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.ingestion.fetch")
    parser.add_argument("--root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--only", action="append", help="<jurisdiction>/<slug>; repeatable")
    parser.add_argument("--delay", type=float, default=3.0, help="seconds between requests")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    http = PoliteClient(args.delay)
    exit_code = 0
    for entry in load_manifest(args.root).entries:
        if args.only and entry.path not in args.only:
            continue
        if entry.access == "manual":
            logger.info("MANUAL %s: %s", entry.path, (entry.instructions or "").strip())
            continue
        stats = fetch_entry(entry, args.root, http, args.dry_run)
        logger.info("%s: %s", entry.path, stats)
        if stats["failed"] or stats["blocked"]:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
