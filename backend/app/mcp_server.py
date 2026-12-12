"""Local MCP server: lets Claude Code search and cite the Belgian housing-law corpus.

Claude Code writes the answer; these tools supply the evidence. Nothing here
calls an LLM or any external API.

Run (stdio):  python -m app.mcp_server
Claude Code picks it up from the repository's .mcp.json.
"""

from __future__ import annotations

import logging
import sys
from datetime import date

from mcp.server.mcpserver import MCPServer

from app.legal import citations
from app.legal.jurisdiction import Jurisdiction
from app.rag import retrieval

# stdout is the MCP channel: send logs to stderr only.
logging.basicConfig(stream=sys.stderr, level="WARNING")

INSTRUCTIONS = """\
Belgian residential rental law: official texts for Brussels, Flanders and Wallonia, stored locally
with their validity periods. Rules for using these tools:
- Residential leases are regional. Establish the property's region before applying a rule; if unknown, ask.
- Establish the relevant date (contract signature, notice, event). Pass it as on_date (YYYY-MM-DD).
  Without a date the law in force today is used.
- Cite only articles returned by these tools, and check every citation with validate_citation before
  giving the final answer. Quote the original wording (FR or NL) and translate only as an unofficial translation.
- All texts are unofficial consolidations (Justel, Vlaamse Codex, Wallex); only the Moniteur belge is authentic.
- Brussels and Flemish dates are partly derived or current-only (see each hit's date_basis); say so when it matters.
"""

mcp = MCPServer(name="belgian-housing-law", instructions=INSTRUCTIONS)


def _date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _jurisdiction(s: str | None) -> str | None:
    if not s:
        return None
    return Jurisdiction(s.lower()).value  # raises on anything else


@mcp.tool()
def list_acts() -> list[dict]:
    """List the legal acts in the local corpus (one per region today), with act_id and titles."""
    return citations.list_acts()


@mcp.tool()
def search_legislation(
    query: str, jurisdiction: str | None = None, on_date: str | None = None, limit: int = 8
) -> list[dict]:
    """Hybrid (semantic + keyword) search over article versions in force on a date.

    query: the legal question or keywords, in English, French or Dutch.
    jurisdiction: "brussels", "flanders", "wallonia" or "federal". Strongly recommended.
    on_date: YYYY-MM-DD; only versions applicable on that day are returned (default: today).
    limit: number of articles to return (1-20).
    Each result has the article's original text, validity period, date_basis and source_url.
    """
    hits = retrieval.search(
        query, jurisdiction=_jurisdiction(jurisdiction), on_date=_date(on_date), limit=max(1, min(limit, 20))
    )
    return [h.as_dict() for h in hits]


@mcp.tool()
def get_article(act: str, article_number: str, on_date: str | None = None) -> dict:
    """Full text of one article as applicable on on_date (default today), and the list of all its versions.

    act: act_id from list_acts, or part of its title (e.g. "Woninghuurdecreet", "Code bruxellois").
    article_number: as printed, e.g. "62", "25/1", "200bis".
    """
    return citations.get_article(act, article_number, _date(on_date))


@mcp.tool()
def validate_citation(
    act: str, article_number: str, quote: str | None = None, jurisdiction: str | None = None, on_date: str | None = None
) -> dict:
    """Check a citation before using it: act and article exist, region matches, a version applies on
    on_date, and the quoted words appear in that version. Returns the canonical citation and source URL.
    """
    return citations.validate_citation(
        act, article_number, quote=quote, jurisdiction=_jurisdiction(jurisdiction), on_date=_date(on_date)
    ).as_dict()


if __name__ == "__main__":
    mcp.run("stdio")
