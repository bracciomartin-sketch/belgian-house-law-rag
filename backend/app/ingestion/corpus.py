"""The local legal corpus: official texts stored as files in the repository.

Ingestion never calls a source API at query time or on every run. Texts are
downloaded once (automatically where the source allows it, by hand otherwise),
committed under `corpus/` together with their metadata, and every later step
reads only these files.

Layout::

    corpus/
      manifest.yaml                         what we want in the corpus and where it comes from
      <jurisdiction>/<slug>/metadata.yaml   facts about the act + one entry per stored file
      <jurisdiction>/<slug>/files/<name>    the stored files, byte-for-byte as downloaded

CLI (run from backend/):
    python -m app.ingestion.corpus verify            check every file exists and matches its sha256
    python -m app.ingestion.corpus add ...           register a file downloaded by hand
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from app.legal.jurisdiction import DocumentType, Jurisdiction, Language, LanguageAuthority

# Repo checkout: <repo>/corpus. In Docker the folder is mounted and CORPUS_ROOT points to it.
DEFAULT_CORPUS_ROOT = Path(os.environ.get("CORPUS_ROOT", Path(__file__).resolve().parents[3] / "corpus"))
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FILE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StoredFile(_Strict):
    """One file in `files/`, exactly as it was obtained."""

    file: str
    kind: Literal["consolidated_text", "official_publication", "structure", "metadata", "relations"]
    format: Literal["html", "pdf", "json", "xml", "txt"]
    language: Language | None = None  # None for language-neutral JSON (e.g. a relations list)
    language_authority: LanguageAuthority | None = None
    is_consolidated: bool
    # Validity of the text in this file, ONLY as stated by the source. Null when the
    # source gives dates per article instead (Vlaamse Codex) or does not give them.
    valid_from: date | None = None
    valid_to: date | None = None
    source_url: HttpUrl
    retrieved_at: datetime
    retrieval_method: Literal["automated", "manual"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    notes: str | None = None

    @field_validator("file")
    @classmethod
    def _plain_name(cls, v: str) -> str:
        if not FILE_NAME.match(v):
            raise ValueError("file must be a plain file name inside files/ (letters, digits, . _ -)")
        return v

    @model_validator(mode="after")
    def _check(self) -> StoredFile:
        if self.valid_from and self.valid_to and self.valid_to <= self.valid_from:
            raise ValueError("valid_to must be after valid_from")
        if self.kind in ("consolidated_text", "official_publication") and self.language is None:
            raise ValueError("a text file needs a language")
        if self.language is not None and self.language_authority is None:
            raise ValueError("language_authority is required when language is set")
        return self


class CorpusDocument(_Strict):
    """metadata.yaml of one act. Every fact must be checked against the source;
    anything not established stays null."""

    slug: str
    jurisdiction: Jurisdiction
    document_type: DocumentType
    official_title: str
    short_title: str | None = None
    authentic_languages: list[Language]
    source: Literal["justel", "vlaamse_codex", "wallex", "manual"]
    source_document_id: str
    eli_uri: HttpUrl | None = None
    numac: str | None = None
    enactment_date: date | None = None
    publication_date: date | None = None  # Moniteur belge; NOT an effective date
    publication_page: str | None = None
    entry_into_force: date | None = None  # first entry into force, as stated by the source
    official_pdf_url: HttpUrl | None = None
    topics: list[str] = []
    licence: str
    facts_checked_on: date
    facts_evidence: list[HttpUrl]
    files: list[StoredFile] = []

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG.match(v):
            raise ValueError("slug must be lowercase words separated by hyphens")
        return v

    @model_validator(mode="after")
    def _unique_files(self) -> CorpusDocument:
        names = [f.file for f in self.files]
        if len(names) != len(set(names)):
            raise ValueError("duplicate file entries")
        return self


# --------------------------------------------------------------------------- manifest


class ManifestVersion(_Strict):
    """A dated version that a source exposes at its own URL (Wallex)."""

    valid_from: date
    valid_to: date | None = None
    url: HttpUrl


class ManifestEntry(_Strict):
    path: str  # "<jurisdiction>/<slug>"
    source: Literal["justel", "vlaamse_codex", "wallex", "manual"]
    access: Literal["automated", "manual"]
    source_document_id: str
    languages: list[Language]
    versions: list[ManifestVersion] = []
    instructions: str | None = None  # for manual entries: what to download and from where


class Manifest(_Strict):
    corpus_version: int
    entries: list[ManifestEntry]


# --------------------------------------------------------------------------- I/O


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(root: Path = DEFAULT_CORPUS_ROOT) -> Manifest:
    return Manifest.model_validate(yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8")))


def load_document(doc_dir: Path) -> CorpusDocument:
    return CorpusDocument.model_validate(yaml.safe_load((doc_dir / "metadata.yaml").read_text(encoding="utf-8")))


def save_document(doc_dir: Path, doc: CorpusDocument) -> None:
    data = doc.model_dump(mode="json", exclude_none=True)
    (doc_dir / "metadata.yaml").write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8"
    )


def iter_documents(root: Path = DEFAULT_CORPUS_ROOT) -> Iterator[tuple[Path, CorpusDocument]]:
    for meta in sorted(root.glob("*/*/metadata.yaml")):
        yield meta.parent, load_document(meta.parent)


def verify(root: Path = DEFAULT_CORPUS_ROOT) -> list[str]:
    """Return a list of problems; empty means the corpus is consistent."""
    problems: list[str] = []
    manifest = load_manifest(root)
    manifest_paths = {e.path for e in manifest.entries}
    seen: set[str] = set()
    for doc_dir, doc in iter_documents(root):
        rel = doc_dir.relative_to(root).as_posix()
        seen.add(rel)
        if rel != f"{doc.jurisdiction.value}/{doc.slug}":
            problems.append(f"{rel}: folder must be <jurisdiction>/<slug> = {doc.jurisdiction.value}/{doc.slug}")
        if rel not in manifest_paths:
            problems.append(f"{rel}: not listed in manifest.yaml")
        listed = {f.file for f in doc.files}
        files_dir = doc_dir / "files"
        on_disk = {p.name for p in files_dir.iterdir() if p.is_file()} if files_dir.is_dir() else set()
        for name in sorted(on_disk - listed - {".gitkeep"}):
            problems.append(f"{rel}/files/{name}: file not registered in metadata.yaml")
        for f in doc.files:
            path = files_dir / f.file
            if not path.is_file():
                problems.append(f"{rel}/files/{f.file}: missing")
                continue
            if path.stat().st_size != f.size_bytes:
                problems.append(f"{rel}/files/{f.file}: size {path.stat().st_size} != {f.size_bytes}")
            if sha256_file(path) != f.sha256:
                problems.append(f"{rel}/files/{f.file}: sha256 mismatch (file changed after registration)")
    for missing in sorted(manifest_paths - seen):
        problems.append(f"{missing}: in manifest.yaml but has no metadata.yaml")
    return problems


def register_file(
    doc_dir: Path,
    source_file: Path,
    *,
    target_name: str,
    retrieval_method: Literal["automated", "manual"],
    retrieved_at: datetime | None = None,
    **fields,
) -> StoredFile:
    """Copy (or keep) a file into files/ and record it in metadata.yaml. Idempotent:
    registering identical bytes under the same name again changes nothing."""
    doc = load_document(doc_dir)
    files_dir = doc_dir / "files"
    files_dir.mkdir(exist_ok=True)
    target = files_dir / target_name
    if source_file.resolve() != target.resolve():
        if target.exists() and sha256_file(target) != sha256_file(source_file):
            raise FileExistsError(f"{target} already exists with different content; use a new file name")
        shutil.copyfile(source_file, target)
    entry = StoredFile(
        file=target_name,
        retrieval_method=retrieval_method,
        retrieved_at=retrieved_at or datetime.now(UTC).replace(microsecond=0),
        sha256=sha256_file(target),
        size_bytes=target.stat().st_size,
        **fields,
    )
    existing = next((f for f in doc.files if f.file == target_name), None)
    if existing and existing.sha256 == entry.sha256:
        return existing
    doc.files = [f for f in doc.files if f.file != target_name] + [entry]
    save_document(doc_dir, doc)
    return entry


# --------------------------------------------------------------------------- CLI


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.ingestion.corpus")
    parser.add_argument("--root", type=Path, default=DEFAULT_CORPUS_ROOT)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify", help="check files against metadata.yaml and manifest.yaml")
    add = sub.add_parser("add", help="register a file you downloaded by hand")
    add.add_argument("doc", help="<jurisdiction>/<slug>, e.g. brussels/code-bruxellois-du-logement")
    add.add_argument("file", type=Path)
    add.add_argument("--name", required=True, help="file name inside files/, e.g. justel-2026-12-12.fr.pdf")
    add.add_argument("--kind", required=True, choices=["consolidated_text", "official_publication"])
    add.add_argument("--format", required=True, choices=["html", "pdf", "xml", "txt"])
    add.add_argument("--language", required=True, choices=[lang.value for lang in Language])
    add.add_argument("--authority", required=True, choices=[a.value for a in LanguageAuthority])
    add.add_argument("--consolidated", action="store_true")
    add.add_argument("--source-url", required=True)
    add.add_argument("--valid-from", type=date.fromisoformat, help="only if the source states it")
    add.add_argument("--valid-to", type=date.fromisoformat, help="only if the source states it")
    add.add_argument("--notes")
    args = parser.parse_args(argv)

    if args.cmd == "verify":
        problems = verify(args.root)
        for p in problems:
            print(f"PROBLEM {p}")
        print(f"{len(list(iter_documents(args.root)))} documents checked, {len(problems)} problems")
        return 1 if problems else 0

    entry = register_file(
        args.root / args.doc,
        args.file,
        target_name=args.name,
        retrieval_method="manual",
        kind=args.kind,
        format=args.format,
        language=args.language,
        language_authority=args.authority,
        is_consolidated=args.consolidated,
        source_url=args.source_url,
        valid_from=args.valid_from,
        valid_to=args.valid_to,
        notes=args.notes,
    )
    print(f"registered {args.doc}/files/{entry.file} sha256={entry.sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
