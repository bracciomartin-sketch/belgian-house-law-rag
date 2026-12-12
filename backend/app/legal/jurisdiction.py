"""Controlled vocabularies shared by the database, Qdrant payloads and the API.

The values are stored as plain strings (not native PostgreSQL enums) so a new
value only needs a code change plus a CHECK-constraint migration.
"""

from enum import StrEnum


class Jurisdiction(StrEnum):
    """Belgium has no single residential lease law since the 6th State Reform
    (residential leases became a regional competence on 1 July 2014)."""

    FEDERAL = "federal"
    BRUSSELS = "brussels"
    FLANDERS = "flanders"
    WALLONIA = "wallonia"


class Language(StrEnum):
    FR = "fr"
    NL = "nl"
    DE = "de"  # Wallex publishes German versions; not a UI language
    EN = "en"  # user questions only; Belgian legislation has no authentic English text


class LanguageAuthority(StrEnum):
    """How authoritative a given language version of a text is."""

    AUTHENTIC = "authentic"  # the language(s) in which the norm was adopted
    OFFICIAL_TRANSLATION = "official_translation"  # e.g. German/Dutch translation published in the Moniteur
    UNOFFICIAL_TRANSLATION = "unofficial_translation"  # human translation without official status
    MACHINE_TRANSLATION = "machine_translation"  # must always be labelled in the UI


class DocumentType(StrEnum):
    CONSTITUTION = "constitution"
    LAW = "law"  # loi / wet (federal)
    DECREE = "decree"  # décret / decreet (Flemish, Walloon, Communities)
    ORDINANCE = "ordinance"  # ordonnance / ordonnantie (Brussels-Capital)
    ROYAL_DECREE = "royal_decree"  # arrêté royal / koninklijk besluit
    GOVERNMENT_ORDER = "government_order"  # regional government arrêté / besluit
    MINISTERIAL_ORDER = "ministerial_order"
    CODE = "code"  # e.g. Civil Code, Brussels Housing Code (as a consolidated work)
    CASE_LAW = "case_law"


class UnitType(StrEnum):
    """Legal hierarchy, top to bottom."""

    BOOK = "book"
    PART = "part"
    TITLE = "title"
    CHAPTER = "chapter"
    SECTION = "section"
    SUBSECTION = "subsection"
    ARTICLE = "article"
    PARAGRAPH = "paragraph"  # § or numbered alinea


class LifecycleStatus(StrEnum):
    """Stored legal status of a provision version. Whether it is current,
    historical or future is *computed* against a reference date; see
    app.legal.versioning."""

    ACTIVE = "active"
    REPEALED = "repealed"
    ANNULLED = "annulled"  # e.g. by the Constitutional Court
    SUSPENDED = "suspended"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"  # imported, dates or text not yet checked against the official source
    VERIFIED = "verified"  # checked by a human or by an automated comparison with the official source
    DISPUTED = "disputed"  # sources disagree


class RelationType(StrEnum):
    AMENDS = "amends"
    REPEALS = "repeals"
    REPLACES = "replaces"
    INSERTS = "inserts"
    ANNULS = "annuls"
    IMPLEMENTS = "implements"  # an executive order implementing a decree
    CITES = "cites"


class AccessMethod(StrEnum):
    JSON_API = "json_api"
    ELI_HTML = "eli_html"
    PDF_DOWNLOAD = "pdf_download"
    MANUAL = "manual"
