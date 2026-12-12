"""Look up articles and validate citations against PostgreSQL records.

A citation is accepted only if every check passes:
  1. the act exists in the database;
  2. the article exists in that act;
  3. the jurisdiction matches (when one is given);
  4. a version of the article applies on the reference date;
  5. the quoted words (when given) appear in that version's text.
The citation string and source URL returned are built from the database, never
from the model's own wording.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import LegalDocument, Provision, ProvisionVersion
from app.database.session import get_engine
from app.ingestion.parsers import normalise_number
from app.legal.versioning import ValidityPeriod, select_applicable
from app.rag.retrieval import ArticleHit, to_hit


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"\[\d+\s?|\]\d+", "", s)  # Justel amendment markers
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def list_acts() -> list[dict]:
    with Session(get_engine()) as session:
        docs = session.execute(select(LegalDocument).order_by(LegalDocument.jurisdiction)).scalars().all()
        return [
            {
                "act_id": str(d.id),
                "jurisdiction": d.jurisdiction,
                "short_title": d.short_title,
                "official_title": d.official_title,
                "document_type": d.document_type,
                "eli_uri": d.eli_uri,
                "enactment_date": d.enactment_date.isoformat() if d.enactment_date else None,
                "publication_date": d.publication_date.isoformat() if d.publication_date else None,
                "authentic_languages": list(d.authentic_languages),
            }
            for d in docs
        ]


def _resolve_act(session: Session, act: str) -> LegalDocument | None:
    try:
        return session.get(LegalDocument, uuid.UUID(act))
    except ValueError:
        pass
    q = f"%{act}%"
    return (
        session.execute(
            select(LegalDocument).where(LegalDocument.short_title.ilike(q) | LegalDocument.official_title.ilike(q))
        )
        .scalars()
        .first()
    )


def article_versions(act: str, article_number: str) -> tuple[LegalDocument | None, Provision | None, list]:
    with Session(get_engine()) as session:
        doc = _resolve_act(session, act)
        if doc is None:
            return None, None, []
        prov = (
            session.execute(
                select(Provision).where(
                    Provision.document_id == doc.id, Provision.number == normalise_number(article_number)
                )
            )
            .scalars()
            .first()
        )
        if prov is None:
            return doc, None, []
        versions = (
            session.execute(
                select(ProvisionVersion)
                .where(ProvisionVersion.provision_id == prov.id)
                .order_by(ProvisionVersion.valid_from.nulls_last())
            )
            .scalars()
            .all()
        )
        session.expunge_all()
        return doc, prov, list(versions)


def get_article(act: str, article_number: str, on_date: date | None = None) -> dict:
    """The version of an article that applies on `on_date` (default today), plus its other versions."""
    on_date = on_date or date.today()
    doc, prov, versions = article_versions(act, article_number)
    if doc is None:
        return {"found": False, "reason": f"no act matches {act!r}; call list_acts"}
    if prov is None:
        return {
            "found": False,
            "reason": f"article {article_number} not found in {doc.short_title or doc.official_title}",
        }
    periods = [ValidityPeriod(v.valid_from, v.valid_to) for v in versions]
    chosen = select_applicable(periods, on_date)
    applicable = versions[periods.index(chosen)] if chosen else None
    return {
        "found": True,
        "reference_date": on_date.isoformat(),
        "applicable_version": to_hit(applicable, prov, doc, on_date).as_dict() if applicable else None,
        "reason": None if applicable else "no version of this article is established for that date",
        "all_versions": [
            {
                "valid_from": v.valid_from.isoformat() if v.valid_from else None,
                "valid_to": v.valid_to.isoformat() if v.valid_to else None,
                "language": v.language,
                "date_basis": v.date_basis,
                "provision_version_id": str(v.id),
            }
            for v in versions
        ],
    }


@dataclass
class CitationCheck:
    valid: bool
    checks: dict[str, bool]
    problems: list[str] = field(default_factory=list)
    citation: str | None = None
    source_url: str | None = None
    applicable_version: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def validate_citation(
    act: str,
    article_number: str,
    *,
    quote: str | None = None,
    jurisdiction: str | None = None,
    on_date: date | None = None,
) -> CitationCheck:
    on_date = on_date or date.today()
    checks = {
        "act_exists": False,
        "article_exists": False,
        "jurisdiction_matches": False,
        "version_applies_on_date": False,
        "quote_found": quote is None,
    }
    problems: list[str] = []
    doc, prov, versions = article_versions(act, article_number)
    if doc is None:
        return CitationCheck(False, checks, [f"unknown act {act!r}"])
    checks["act_exists"] = True
    checks["jurisdiction_matches"] = jurisdiction is None or doc.jurisdiction == jurisdiction
    if not checks["jurisdiction_matches"]:
        problems.append(f"act belongs to {doc.jurisdiction}, not {jurisdiction}")
    if prov is None:
        return CitationCheck(False, checks, problems + [f"article {article_number} does not exist in this act"])
    checks["article_exists"] = True
    periods = [ValidityPeriod(v.valid_from, v.valid_to) for v in versions]
    chosen = select_applicable(periods, on_date)
    pv = versions[periods.index(chosen)] if chosen else None
    if pv is None:
        problems.append(f"no version of art. {prov.number} is established as applicable on {on_date.isoformat()}")
    else:
        checks["version_applies_on_date"] = True
        if quote is not None:
            checks["quote_found"] = _norm(quote) in _norm(pv.text)
            if not checks["quote_found"]:
                problems.append("the quoted words are not in the applicable version of the article")
    act_name = doc.short_title or doc.official_title
    hit: ArticleHit | None = to_hit(pv, prov, doc, on_date) if pv else None
    period = f"version in force {pv.valid_from} to {pv.valid_to or 'today'}" if pv else "no applicable version"
    return CitationCheck(
        valid=all(checks.values()),
        checks=checks,
        problems=problems,
        citation=f"{act_name}, art. {prov.number} ({doc.jurisdiction}; {period})",
        source_url=pv.source_url if pv else None,
        applicable_version=hit.as_dict() if hit else None,
    )
