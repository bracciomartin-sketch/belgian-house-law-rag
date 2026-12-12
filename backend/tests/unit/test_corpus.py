import shutil
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.ingestion import corpus
from app.ingestion.fetch import PoliteClient, fetch_entry, plan

REPO_CORPUS = corpus.DEFAULT_CORPUS_ROOT  # <repo>/corpus, or $CORPUS_ROOT in Docker


@pytest.fixture
def root(tmp_path):
    """A copy of the real corpus metadata, so tests can write to it."""
    dst = tmp_path / "corpus"
    shutil.copytree(REPO_CORPUS, dst, ignore=shutil.ignore_patterns("files"))
    for doc_dir, doc in corpus.iter_documents(dst):  # start every document with no stored files
        doc.files = []
        corpus.save_document(doc_dir, doc)
    return dst


def test_committed_corpus_is_consistent():
    assert corpus.verify(REPO_CORPUS) == []


def test_every_manifest_entry_has_matching_metadata():
    manifest = corpus.load_manifest(REPO_CORPUS)
    docs = {d.relative_to(REPO_CORPUS).as_posix(): m for d, m in corpus.iter_documents(REPO_CORPUS)}
    for entry in manifest.entries:
        assert docs[entry.path].source == entry.source
        assert docs[entry.path].source_document_id == entry.source_document_id


def test_wallex_versions_are_contiguous_and_non_overlapping():
    entry = next(e for e in corpus.load_manifest(REPO_CORPUS).entries if e.source == "wallex")
    for prev, nxt in zip(entry.versions, entry.versions[1:], strict=False):
        assert prev.valid_to == nxt.valid_from


def test_register_is_idempotent_and_verify_detects_tampering(root, tmp_path):
    doc_dir = root / "brussels/code-bruxellois-du-logement"
    src = tmp_path / "download.pdf"
    src.write_bytes(b"%PDF-1.4 [SYNTHETIC test bytes, not a legal text]")
    kwargs = dict(
        target_name="synthetic.fr.pdf",
        retrieval_method="manual",
        kind="consolidated_text",
        format="pdf",
        language="fr",
        language_authority="authentic",
        is_consolidated=True,
        source_url="https://example.org/synthetic.pdf",
    )
    first = corpus.register_file(doc_dir, src, **kwargs)
    again = corpus.register_file(doc_dir, src, **kwargs)
    assert first == again
    assert len(corpus.load_document(doc_dir).files) == 1
    assert corpus.verify(root) == []

    (doc_dir / "files/synthetic.fr.pdf").write_bytes(b"changed")
    assert any("sha256 mismatch" in p for p in corpus.verify(root))


def test_unregistered_file_is_reported(root):
    files = root / "wallonia/decret-bail-habitation-2018/files"
    files.mkdir()
    (files / "stray.html").write_text("x")
    assert any("not registered" in p for p in corpus.verify(root))


def test_text_file_without_language_rejected():
    with pytest.raises(ValidationError):
        corpus.StoredFile(
            file="a.pdf",
            kind="consolidated_text",
            format="pdf",
            is_consolidated=True,
            source_url="https://example.org",
            retrieved_at="2026-12-12T00:00:00Z",
            retrieval_method="manual",
            sha256="0" * 64,
            size_bytes=1,
        )


def test_file_name_cannot_escape_files_dir():
    with pytest.raises(ValidationError):
        corpus.StoredFile(
            file="../../etc/passwd",
            kind="metadata",
            format="json",
            is_consolidated=False,
            source_url="https://example.org",
            retrieved_at="2026-12-12T00:00:00Z",
            retrieval_method="manual",
            sha256="0" * 64,
            size_bytes=1,
        )


def test_plan_codex_and_wallex():
    entries = {e.source: e for e in corpus.load_manifest(REPO_CORPUS).entries}
    codex = plan(entries["vlaamse_codex"])
    assert [d.url.rsplit("/", 1)[-1] for d in codex] == [
        "1029963",
        "VolledigDocument",
        "ArtikelversieRelaties",
        "DocumentRelaties",
    ]
    wallex = plan(entries["wallex"])
    assert len(wallex) == 10
    assert wallex[0].fields["valid_from"] == date(2018, 9, 1)
    assert plan(entries["justel"]) == []  # manual


def _client(handler) -> PoliteClient:
    return PoliteClient(delay=0, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_fetch_stores_files_and_skips_unchanged(root):
    entry = next(e for e in corpus.load_manifest(root).entries if e.source == "vlaamse_codex")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, json={"synthetic": True, "path": request.url.path})

    stats = fetch_entry(entry, root, _client(handler), dry_run=False)
    assert stats == {"downloaded": 4, "unchanged": 0, "blocked": 0, "failed": 0}
    assert corpus.verify(root) == []

    stats = fetch_entry(entry, root, _client(handler), dry_run=False)
    assert stats["unchanged"] == 4 and stats["downloaded"] == 0

    def changed(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, json={"synthetic": True, "amended": True, "path": request.url.path})

    stats = fetch_entry(entry, root, _client(changed), dry_run=False)
    assert stats["downloaded"] == 4  # new content is stored next to the old file, never over it
    assert len(corpus.load_document(root / entry.path).files) == 8
    assert corpus.verify(root) == []


def test_fetch_respects_robots(root):
    entry = next(e for e in corpus.load_manifest(root).entries if e.source == "wallex")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /eli/\n")
        raise AssertionError("must not fetch a disallowed URL")

    stats = fetch_entry(entry, root, _client(handler), dry_run=False)
    assert stats["blocked"] == 10 and stats["downloaded"] == 0
