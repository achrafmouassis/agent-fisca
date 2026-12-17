"""Grounded chat orchestration across fiscal, accounting, commercial, and civil Moroccan texts."""

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from typing import Literal

import httpx
from fastapi import HTTPException
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db import SessionLocal
from app.embeddings import embed_query


class ChatRequest(BaseModel):
    question: str = Field(min_length=8, max_length=2000)

    @field_validator("question")
    @classmethod
    def reject_blank_question(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("Question must contain at least eight non-space characters")
        return value


class Citation(BaseModel):
    source_id: str
    title: str
    url: str
    domain: str = "fiscal"
    authority: str | None = None
    article: str | None
    section: str | None = None
    page: int
    edition_year: int | None
    version: str | None


class ChatResponse(BaseModel):
    status: Literal["answer", "needs_clarification", "insufficient_sources"]
    text: str
    citations: list[Citation] = []
    simulated: bool = False
    unverified: bool = False
    mode: Literal["gemini", "extractive"] = "extractive"


class ModelOutput(BaseModel):
    text: str = Field(min_length=1)
    source_ids: list[str]


@dataclass(frozen=True)
class LegalReference:
    """Parsed legal reference from a user question."""

    kind: Literal["article", "law", "bare_number"]
    raw: str
    normalized: str
    article: str | None = None
    law_number: str | None = None
    ambiguous: bool = False


COMPOUND_LAW_RE = re.compile(
    r"\b(?P<kind>loi(?:\s+(?:organique|de\s+finances|cadre))?|dahir(?:\s+portant\s+loi)?|décret)(?:\s+marocain(?:e)?)?"
    r"\s*(?:n°|nº|no|numéro)?\s*(?P<num>\d+(?:-\d+)+)\b",
    re.IGNORECASE,
)
FINANCE_LAW_YEAR_RE = re.compile(
    r"\b(?:loi\s+de\s+finances(?:\s+(?:pour(?:\s+l['’]année(?:\s+budgétaire)?)?|de))?|LF)\s*(?P<year>20\d{2})\b",
    re.IGNORECASE,
)
CIRCULAR_RE = re.compile(
    r"\b(?P<kind>(?:note\s+)?circulaire(?:\s+DGI)?)\s*(?:n°|nº|no|numéro)?\s*(?P<num>\d+(?:-\d+)?)\b",
    re.IGNORECASE,
)
BARE_LAW_RE = re.compile(
    r"\b(?P<kind>loi|dahir|décret)\s*(?:n°|nº|no|numéro)?\s*(?P<num>\d+)\b(?!\s*[-/]\s*\d)",
    re.IGNORECASE,
)
BARE_FINANCE_LAW_RE = re.compile(r"\bloi\s+de\s+finances\b", re.IGNORECASE)
ARTICLE_RE = re.compile(
    r"\b(?:articles?|art\.?)\s+(?P<num>\d+(?:\s+(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies))?|premier|1er)\b",
    re.IGNORECASE,
)
IDENT_CUE_RE = re.compile(
    r"\b(?:c['’]est quoi|c\s+quoi|qu['’]est[- ]ce que|que dit|que prévoit|que signifie|"
    r"explique\w*|résume\w*|définis?\w*|référence|texte|numéro)\b",
    re.IGNORECASE,
)
HYPHEN_CODE_RE = re.compile(r"\b(?P<num>\d{1,3}-\d{2,3})\b")
BARE_NUMBER_RE = re.compile(
    r"\b(?P<num>\d{1,4})\b(?!\s*(?:dirhams?|dh\b|mad\b|millions?|milliards?|%|m\b|ans?|jours?|mois\b))",
    re.IGNORECASE,
)
APPLICABILITY_CUE_RE = re.compile(
    r"\b(?:s['’]appliqu\w*|appliqu\w*|applicab\w*|soumis(?:e|es)?|relèv\w*|exigib\w*|exonér\w*|"
    r"déductib\w*|imposab\w*|dois-je|doit-on|puis-je|suis-je|sommes-nous|"
    r"mon|ma|mes|notre|nos|votre|vos|en vigueur|actuellement|aujourd['’]hui)\b"
    r"|pour\s+(?:une?|des|les|mon|ma|notre)\s+(?:société|entreprise|opération|importation|activité|salarié|client|produit)",
    re.IGNORECASE,
)
FISCAL_DOMAIN_RE = re.compile(
    r"\b(?:TVA|IS|IR|impôts?|taxes?|fiscal\w*|cotisations?|droits? d['’]enregistrement|"
    r"timbre|bénéfice imposable|chiffre d['’]affaires|CGI|code général des impôts|DGI|"
    r"déductib\w*|deductib\w*|déduction|prorata|note circulaire|loi de finances|"
    r"auto[-\s]entrepreneurs?|r[ée]sultat net (?:r[ée]el|simplifi[ée])|"
    r"r[ée]gime forfaitaire|contribution professionnelle unique|p[ée]nalit[ée]s?|majorations?|"
    r"(?:conserver|conservation).{0,45}documents?|documents?.{0,45}(?:conserver|conservation)|"
    r"v[ée]rification de comptabilit[ée]|redressement|rectifier une imposition|rescrit|"
    r"plus[- ]values?|prix de transfert|double imposition|mesures? transitoires?)\b",
    re.IGNORECASE,
)
ACCOUNTING_DOMAIN_RE = re.compile(
    r"\b(?:CGNC|normalisation comptable|plan comptable|PCGE|comptab\w*|bilan|états? de synthèse|"
    r"CPC|amortissement|obligations comptables|9-88|44-03)\b",
    re.IGNORECASE,
)
COMMERCIAL_DOMAIN_RE = re.compile(
    r"\b(?:code de commerce|15-95|fonds de commerce|commerçant|actes? de commerce|"
    r"effets? de commerce|lettre de change|billet à ordre|chèque|registre du commerce|"
    r"difficultés de l['’]entreprise|liquidation judiciaire|redressement)\b",
    re.IGNORECASE,
)
CIVIL_DOMAIN_RE = re.compile(
    r"\b(?:DOC|obligations et (?:des )?contrats|code civil|droit civil|contrat\w*|"
    r"responsabilité civile|quasi-contrat|nullité|rescision|prescription|cautionnement|"
    r"mandat|bail|louage|force majeure)\b",
    re.IGNORECASE,
)
TOC_DOTS_RE = re.compile(r"\.{4,}")
FOREIGN_JURISDICTION_RE = re.compile(
    r"\b(?:en|au|aux|du|des)\s+(?:France|Belgique|Suisse|Canada|Québec|États[- ]Unis|"
    r"Royaume[- ]Uni|Espagne|Portugal|Allemagne|Italie|Tunisie|Algérie|Sénégal|Luxembourg|"
    r"Europe|Union européenne|Chine|Inde|Japon|Brésil|Australie|Mexique)\b|"
    r"\b(?:TVA|fiscalité|CGI|impôt)\s+(?:français\w*|belge\w*|suisse\w*|canadien\w*|"
    r"tunisien\w*|algérien\w*|américain\w*|britannique\w*|espagnol\w*|allemand\w*)\b",
    re.IGNORECASE,
)
COMPARISON_RE = re.compile(r"\b(?:compar\w*|diff[ée]ren\w*|chang\w*|par rapport)\b", re.IGNORECASE)


def effective_chat_provider() -> Literal["gemini", "extractive"]:
    """Return 'extractive' when Gemini is disabled, misconfigured, or set to null."""
    provider = (settings.chat_provider or "").strip().lower()
    model = (settings.gemini_model or "").strip().lower()
    key = (settings.gemini_api_key or "").strip()
    if provider in ("demo", "extractive", "local", "none", "null", ""):
        return "extractive"
    if not key or not model or model in ("null", "none"):
        return "extractive"
    return "gemini"


def detect_domains(question: str) -> list[str]:
    """Identify relevant legal domains from the question."""
    domains: list[str] = []
    if FISCAL_DOMAIN_RE.search(question):
        domains.append("fiscal")
    if ACCOUNTING_DOMAIN_RE.search(question):
        domains.append("comptable")
    if COMMERCIAL_DOMAIN_RE.search(question):
        domains.append("commercial")
    if CIVIL_DOMAIN_RE.search(question):
        domains.append("civil")
    return domains


def parse_legal_reference(question: str) -> LegalReference | None:
    """Distinguish explicit articles, named laws/circulars, and ambiguous bare numbers."""
    if match := COMPOUND_LAW_RE.search(question):
        num = match.group("num")
        kind_text = " ".join(match.group("kind").split()).lower()
        return LegalReference(
            kind="law",
            raw=match.group(0),
            normalized=f"la {kind_text} n° {num}" if kind_text.startswith("loi") else f"le {kind_text} n° {num}",
            law_number=num,
            ambiguous=False,
        )
    if match := FINANCE_LAW_YEAR_RE.search(question):
        year_str = match.group("year")
        return LegalReference(
            kind="law",
            raw=match.group(0),
            normalized=f"la loi de finances {year_str}",
            law_number=year_str,
            ambiguous=False,
        )
    if match := CIRCULAR_RE.search(question):
        num = match.group("num")
        return LegalReference(
            kind="law",
            raw=match.group(0),
            normalized=f"la note circulaire n° {num}",
            law_number=num,
            ambiguous=False,
        )
    if match := BARE_LAW_RE.search(question):
        num = match.group("num")
        kind_text = match.group("kind").lower()
        return LegalReference(
            kind="law",
            raw=match.group(0),
            normalized=f"la {kind_text} {num}" if kind_text == "loi" else f"le {kind_text} {num}",
            law_number=num,
            ambiguous=True,
        )
    if match := BARE_FINANCE_LAW_RE.search(question):
        return LegalReference(
            kind="law",
            raw=match.group(0),
            normalized="la loi de finances",
            ambiguous=True,
        )
    if match := ARTICLE_RE.search(question):
        parts = match.group("num").split()
        if parts[0].lower() in ("premier", "1er"):
            normalized_num = "1"
        elif len(parts) > 1:
            normalized_num = f"{parts[0]} {parts[1].lower()}"
        else:
            normalized_num = parts[0]
        return LegalReference(
            kind="article",
            raw=match.group(0),
            normalized=f"l'article {normalized_num}",
            article=f"Article {normalized_num}",
            ambiguous=False,
        )
    if match := HYPHEN_CODE_RE.search(question):
        code = match.group("num")
        return LegalReference(kind="bare_number", raw=code, normalized=code, ambiguous=True)
    if IDENT_CUE_RE.search(question):
        for match in BARE_NUMBER_RE.finditer(question):
            num = match.group("num")
            if re.fullmatch(r"20\d{2}", num) and not re.search(rf"\b(?:numéro|n°|référence)\s*{num}\b", question, re.IGNORECASE):
                continue
            return LegalReference(kind="bare_number", raw=num, normalized=num, ambiguous=True)
    return None


def is_text_identification(question: str, ref: LegalReference | None, domains: list[str]) -> bool:
    """Return True when asking to identify/summarize a text or non-annual code without situational applicability."""
    if ref is not None and not APPLICABILITY_CUE_RE.search(question):
        return True
    if domains and "fiscal" not in domains and not APPLICABILITY_CUE_RE.search(question):
        return True
    return False


SEARCH_SQL = text("""
SELECT e.id, e.body, e.article, e.section, e.page, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until,
       ts_rank_cd(to_tsvector('french', e.body), websearch_to_tsquery('french', :keywords)) AS lexical,
       1 - (e.embedding <=> CAST(:vector AS vector)) AS semantic
FROM source_excerpts e
JOIN source_documents d ON d.id = e.document_id
WHERE (CAST(:year AS integer) IS NULL OR d.edition_year = CAST(:year AS integer) OR
       (d.effective_from IS NOT NULL AND d.effective_from <= make_date(CAST(:year AS integer), 12, 31)
        AND (d.effective_until IS NULL OR d.effective_until >= make_date(CAST(:year AS integer), 1, 1))))
  AND (CAST(:year AS integer) IS NULL OR d.effective_from IS NULL OR d.effective_from <= make_date(CAST(:year AS integer), 12, 31))
  AND (CAST(:year AS integer) IS NULL OR d.effective_until IS NULL OR d.effective_until >= make_date(CAST(:year AS integer), 1, 1))
  AND (CAST(:domain AS text) IS NULL OR d.domain = CAST(:domain AS text))
  AND e.embedding IS NOT NULL
ORDER BY (CASE WHEN lower(e.article) = lower(CAST(:article AS text)) THEN 10 ELSE 0 END)
         + (ts_rank_cd(to_tsvector('french', e.body), websearch_to_tsquery('french', :keywords)) * 2)
         + (1 - (e.embedding <=> CAST(:vector AS vector))) DESC
LIMIT 16
""")

LAW_SEARCH_SQL = text("""
SELECT e.id, e.body, e.article, e.section, e.page, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until,
       ts_rank_cd(to_tsvector('french', e.body), websearch_to_tsquery('french', :keywords)) AS lexical,
       1 - (e.embedding <=> CAST(:vector AS vector)) AS semantic
FROM source_excerpts e
JOIN source_documents d ON d.id = e.document_id
WHERE (CAST(:year AS integer) IS NULL OR d.edition_year = CAST(:year AS integer) OR
       (d.effective_from IS NOT NULL AND d.effective_from <= make_date(CAST(:year AS integer), 12, 31)
        AND (d.effective_until IS NULL OR d.effective_until >= make_date(CAST(:year AS integer), 1, 1))))
  AND (CAST(:year AS integer) IS NULL OR d.effective_from IS NULL OR d.effective_from <= make_date(CAST(:year AS integer), 12, 31))
  AND (CAST(:year AS integer) IS NULL OR d.effective_until IS NULL OR d.effective_until >= make_date(CAST(:year AS integer), 1, 1))
  AND e.embedding IS NOT NULL
  AND (d.title ILIKE :law_pattern OR d.version ILIKE :law_pattern OR e.body ILIKE :law_pattern)
ORDER BY (CASE WHEN d.title ILIKE :law_pattern OR d.version ILIKE :law_pattern THEN 2 ELSE 0 END)
         + (ts_rank_cd(to_tsvector('french', e.body), websearch_to_tsquery('french', :keywords)) * 2)
         + (1 - (e.embedding <=> CAST(:vector AS vector))) DESC
LIMIT 12
""")

IS_TRANSITION_SQL = text("""
SELECT e.id, e.body, e.article, e.section, e.page, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until,
       0.0 AS lexical, 0.0 AS semantic
FROM source_excerpts e
JOIN source_documents d ON d.id = e.document_id
WHERE d.edition_year = 2026
  AND d.official_url = 'https://www.finances.gov.ma/Publication/dgi/2025/CGI-2026-FR.pdf'
  AND e.article = 'Article 247' AND e.page BETWEEN 474 AND 476
ORDER BY e.page, e.section_order
""")

VAT_DEDUCTION_SQL = text("""
SELECT e.id, e.body, e.article, e.section, e.page, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until,
       1.0 AS lexical, 1.0 AS semantic
FROM source_excerpts e
JOIN source_documents d ON d.id = e.document_id
WHERE d.domain = 'fiscal'
  AND d.edition_year = :year
  AND d.title LIKE 'Code général des impôts%'
  AND e.article IN ('Article 101', 'Article 102', 'Article 104', 'Article 106')
  AND e.body NOT LIKE '%......%'
ORDER BY CASE e.article
           WHEN 'Article 101' THEN 1
           WHEN 'Article 106' THEN 2
           WHEN 'Article 102' THEN 3
           ELSE 4
         END, e.page, e.section_order
LIMIT 12
""")

CGI_TOPIC_SQL = text("""
SELECT e.id, e.body, e.article, e.page, e.section, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until
FROM source_excerpts e
JOIN source_documents d ON d.id = e.document_id
WHERE d.domain = 'fiscal' AND d.edition_year = :year
  AND d.title LIKE 'Code général des impôts%'
  AND e.article = :article AND e.page BETWEEN :first_page AND :last_page
  AND e.body NOT LIKE '%......%'
ORDER BY e.page, e.section_order
LIMIT :count
""")


def cgi_overview_sections(question: str) -> list[tuple[str, int, int, int]]:
    """Select the complementary provisions needed for common CGI 2026 overviews."""
    if re.search(r"prix de transfert|double imposition", question, re.IGNORECASE):
        return [("213", 378, 379, 3), ("214", 380, 380, 3), ("19 bis", 52, 52, 2)]
    if re.search(r"mesures? transitoires?", question, re.IGNORECASE):
        return [("247", 474, 476, 5), ("247", 479, 480, 3)]
    if re.search(r"\bIR\b|impôt sur le revenu", question, re.IGNORECASE) and re.search(r"salari\w*|salaires?", question, re.IGNORECASE):
        return [("58", 94, 94, 1), ("73", 118, 118, 1), ("58", 97, 98, 3)]
    if re.search(r"\bTVA\b", question, re.IGNORECASE) and re.search(r"taux", question, re.IGNORECASE) and re.search(r"exon[ée]r", question, re.IGNORECASE):
        return [("99", 178, 178, 1), ("91", 148, 154, 2), ("92", 154, 170, 2)]
    if re.search(r"auto[-\s]entrepreneur", question, re.IGNORECASE):
        return [("42", 75, 76, 3), ("73", 123, 124, 4)]
    if re.search(r"r[ée]sultat net r[ée]el", question, re.IGNORECASE) and re.search(r"r[ée]sultat net simplifi[ée]|forfaitaire", question, re.IGNORECASE):
        return [("32", 69, 71, 1), ("33", 69, 71, 1), ("38", 71, 71, 1), ("40", 72, 72, 1)]
    return []


# Article numbers are resolved against the requested edition. These lists keep
# distinct procedures and taxes represented in the context of broad questions.
FISCAL_TOPICS = (
    (r"d[ée]lais?.*(?:d[ée]claration|paiement).*(?:\bIS\b|\bTVA\b|\bIR\b)", ("20", "170", "110", "111", "82", "173")),
    (r"p[ée]nalit[ée]|majoration.*retard", ("184", "208", "185")),
    (r"conserver.*documents?|documents?.*conserver|conservation.*documents?", ("211",)),
    (r"notification de redressement", ("220", "221", "219")),
    (r"commission locale|commission nationale.*recours", ("225", "225 bis", "226", "242")),
    (r"contr[oô]le fiscal|avis de v[ée]rification|v[ée]rification de comptabilit[ée]", ("212", "213", "220")),
    (r"prescription.*fiscal|rectifier une imposition", ("232",)),
    (r"charges.*d[ée]ductib|r[ée]int[ée]grations.*d[ée]ductions", ("8", "10", "11")),
    (r"\bSARL\b.*\bSA\b.*\bSNC\b", ("2", "3", "19")),
    (r"fusion.*scission|apport en soci[ée]t[ée]", ("162", "161 bis")),
    (r"droits? d['’]enregistrement.*(?:immeuble|fonds de commerce)", ("127", "133", "134")),
    (r"particulier.*vend.*appartement", ("61", "63", "65", "73")),
    (r"plus[- ]value.*cession d['’]actifs", ("8", "9", "161")),
    (r"prix de transfert|double imposition", ("213", "214", "19 bis")),
    (r"dividendes.*retenue", ("13", "19", "247", "174")),
    (r"\bIS\b.*[ée]ch[ée]ances|[ée]ch[ée]ances.*\bIS\b", ("17", "19", "144", "170")),
    (r"mesures? transitoires?", ("247",)),
)

CIRCULAR_OVERVIEW_SQL = text("""
SELECT e.id, e.body, e.article, e.page, e.section, d.title, d.official_url,
       d.authority, d.domain, d.text_type, d.version, d.edition_year,
       d.effective_from, d.effective_until
FROM source_excerpts e JOIN source_documents d ON d.id = e.document_id
WHERE d.edition_year = :year AND d.text_type = 'circulaire'
  AND d.title LIKE '%737%' AND e.page BETWEEN 2 AND 6
ORDER BY e.page, e.section_order
LIMIT 9
""")


def _cgi_topic_rows(session, year: int, sections: list[tuple[str, int, int, int]]) -> list[dict]:
    return [
        dict(row)
        for number, first, last, count in sections
        for row in session.execute(
            CGI_TOPIC_SQL, {"year": year, "article": f"Article {number}", "first_page": first, "last_page": last, "count": count}
        ).mappings()
    ]


def fiscal_topic_articles(question: str) -> tuple[str, ...]:
    return next((articles for pattern, articles in FISCAL_TOPICS if re.search(pattern, question, re.IGNORECASE)), ())


def _law_pattern(ref: LegalReference) -> str:
    if ref.law_number and re.fullmatch(r"20\d{2}", ref.law_number) and re.search(r"finances|LF", ref.raw, re.IGNORECASE):
        return f"%loi de finances%{ref.law_number}%"
    return f"%{ref.law_number}%" if ref.law_number else "%"


def _matches_law_reference(row: dict, ref: LegalReference) -> bool:
    if not ref.law_number:
        return False
    haystack = f"{row.get('title', '')} {row.get('version', '')} {row.get('body', '')}"
    if re.fullmatch(r"20\d{2}", ref.law_number) and re.search(r"finances|LF", ref.raw, re.IGNORECASE):
        return bool(re.search(rf"loi\s+de\s+finances[^\n.]*\b{re.escape(ref.law_number)}\b", haystack, re.IGNORECASE))
    return bool(re.search(rf"(?<!\d){re.escape(ref.law_number)}(?!\d)", haystack))


def _expand_query(question: str) -> str:
    expanded = re.sub(r"\bIS\b", "impôt sur les sociétés", question, flags=re.IGNORECASE)
    expanded = re.sub(r"\bIR\b", "impôt sur le revenu", expanded, flags=re.IGNORECASE)
    expanded = re.sub(r"\bCA\b", "chiffre d'affaires", expanded, flags=re.IGNORECASE)
    expanded = re.sub(r"\bDOC\b", "code des obligations et des contrats", expanded, flags=re.IGNORECASE)
    expanded = re.sub(r"\bCGNC\b", "code général de normalisation comptable", expanded, flags=re.IGNORECASE)
    expanded = re.sub(r"\bd[ée]ductib\w*\b", "déductible déduction", expanded, flags=re.IGNORECASE)
    return expanded


def _sort_explicit_article(rows: list[dict], article: str, rate_query: bool) -> list[dict]:
    heading_num = article.removeprefix("Article ").strip()
    heading = re.compile(rf"\bArticle\s+{re.escape(heading_num)}\.\s*[-–:]?", re.IGNORECASE)
    rows.sort(
        key=lambda row: (
            not bool(TOC_DOTS_RE.search(row.get("body", ""))),
            bool(heading.search(row.get("body", "")[:160])) and (not rate_query or "%" in row.get("body", "")),
            "%" in row.get("body", "") if rate_query else False,
            int(row.get("edition_year") or 0),
            -int(row.get("page") or 0),
        ),
        reverse=True,
    )
    return rows


def retrieve(question: str, year: int | None = None, ref: LegalReference | None = None) -> list[dict]:
    if ref is None:
        parsed = parse_legal_reference(question)
        ref = parsed if parsed and not parsed.ambiguous else None
    domains = detect_domains(question)
    expanded = _expand_query(question)
    stopwords = {"article", "maroc", "selon", "quelle", "quelles", "quels", "sont", "pour", "dans", "note", "circulaire", "2024", "2025", "2026", "2023", "dit", "prévoit", "quoi", "condition", "conditions"}
    words = [word for word in re.findall(r"[\wÀ-ÿ]+", expanded.lower()) if len(word) >= 4 and word not in stopwords and not word.isdigit()]
    keywords = " OR ".join(words[:10])
    explicit_article = ref is not None and ref.kind == "article" and ref.article is not None
    article = ref.article if explicit_article else None
    corporate_rate = bool(re.search(r"\btaux\b", question, re.IGNORECASE) and re.search(r"\bIS\b|impôt sur les sociétés", question, re.IGNORECASE))
    profit_context = bool(re.search(r"\bbénéfice\b|résultat fiscal|\bCA\b|chiffre d.affaires", question, re.IGNORECASE))
    scope_question = bool(re.search(r"\b(champ|soumis(?:e|es)?|relèv\w*|s'applique|appliqu\w*)\b", question, re.IGNORECASE)) and bool(re.search(r"\bTVA\b|taxe sur la valeur ajoutée", question, re.IGNORECASE))
    vat_deduction = (
        bool(re.search(r"\bTVA\b|taxe sur la valeur ajoutée", question, re.IGNORECASE))
        and bool(re.search(r"\b(?:d[ée]ductib\w*|d[ée]duction)\b", question, re.IGNORECASE))
        and not explicit_article
    )
    if corporate_rate and article is None and (ref is None or ref.kind != "law"):
        article = "Article 19"
    if scope_question and article is None and (ref is None or ref.kind != "law"):
        article = "Article 87"
    domain_filter = domains[0] if len(domains) == 1 else None

    with SessionLocal() as session:
        if year == 2026 and ref is not None and ref.law_number in ("2026", "50-25") and re.search(r"principales? mesures?", question, re.IGNORECASE):
            overview = [dict(row) for row in session.execute(CIRCULAR_OVERVIEW_SQL, {"year": year}).mappings()]
            if overview:
                return overview

        if ref is None and year == 2026:
            overview = _cgi_topic_rows(session, year, cgi_overview_sections(question))
            if overview:
                return overview

        if ref is None and year is not None and (articles := fiscal_topic_articles(question)):
            overview = _cgi_topic_rows(session, year, [(article, 1, 10000, 2) for article in articles])
            if overview:
                return overview

        vector = "[" + ",".join(str(value) for value in embed_query(expanded)) + "]"
        if ref is not None and ref.kind == "law" and not ref.ambiguous:
            rows = session.execute(
                LAW_SEARCH_SQL,
                {"keywords": keywords, "law_pattern": _law_pattern(ref), "year": year, "vector": vector},
            ).mappings().all()
            return [dict(row) for row in rows if _matches_law_reference(dict(row), ref)][:5]

        if vat_deduction and year is not None:
            vat_rows = session.execute(VAT_DEDUCTION_SQL, {"year": year}).mappings().all()
            if vat_rows:
                # Pick at most 2 excerpts per article to cover Article 101 (general rule),
                # Article 106 (exclusions), and Article 102/104.
                selected: list[dict] = []
                counts: dict[str, int] = {}
                for row in vat_rows:
                    art = row["article"] or ""
                    if counts.get(art, 0) < 2:
                        selected.append(dict(row))
                        counts[art] = counts.get(art, 0) + 1
                if selected:
                    return selected[:6]

        if len(domains) > 1:
            # Cross-domain query: collect top hits per domain so each linked text is cited.
            combined: list[dict] = []
            seen_ids: set[int] = set()
            for dom in domains:
                dom_year = year if dom == "fiscal" else None
                dom_rows = session.execute(
                    SEARCH_SQL,
                    {"keywords": keywords, "article": article, "year": dom_year, "domain": dom, "vector": vector},
                ).mappings().all()
                for row in dom_rows:
                    row_dict = dict(row)
                    if row_dict["id"] not in seen_ids and ((article is not None and row_dict["article"] == article) or float(row_dict["semantic"] or 0) >= 0.45):
                        combined.append(row_dict)
                        seen_ids.add(row_dict["id"])
                        if len([r for r in combined if r.get("domain") == dom]) >= 3:
                            break
            if combined:
                return combined[:6]

        rows = session.execute(
            SEARCH_SQL,
            {"keywords": keywords, "article": article, "year": year, "domain": domain_filter, "vector": vector},
        ).mappings().all()

        # Second targeted search before giving up if initial domain-filtered search returned nothing.
        if not rows and domain_filter is not None:
            rows = session.execute(
                SEARCH_SQL,
                {"keywords": keywords, "article": article, "year": year, "domain": None, "vector": vector},
            ).mappings().all()

        transition = session.execute(IS_TRANSITION_SQL).mappings().all() if year == 2026 and corporate_rate and profit_context else []

    if explicit_article and article is not None:
        relevant = [dict(row) for row in rows if (row.get("article") or "").lower() == article.lower()]
        rate_query = bool(re.search(r"\b(taux|barème)\b", question, re.IGNORECASE))
        return _sort_explicit_article(relevant, article, rate_query)[:5]

    relevant = [dict(row) for row in rows if (article is not None and row["article"] == article) or float(row["semantic"] or 0) >= 0.50]
    if scope_question:
        relevant.sort(key=lambda row: (row["article"] == "Article 87", row.get("page") == 143), reverse=True)
    if corporate_rate and profit_context and year == 2026:
        primary = [row for row in relevant if row["article"] == "Article 19" and row["page"] in (49, 50)]
        primary.sort(key=lambda row: row["page"])
        first_per_page: dict[int, dict] = {}
        for row in primary:
            first_per_page.setdefault(row["page"], row)
        primary = list(first_per_page.values())
        return (primary[:2] + [dict(row) for row in transition if row["page"] in (474, 475, 476) and row["body"]][:6])[:8]
    return relevant[:5]


def retrieve_comparison(question: str, years: list[int], ref: LegalReference | None) -> list[dict]:
    if years == [2025, 2026] and ref is None and not re.search(r"\b(?:IS|IR|TVA|enregistrement)\b", question, re.IGNORECASE):
        with SessionLocal() as session:
            # Include both editions and the DGI's explanation of the changes.
            sections = [("19", 1, 10000, 2), ("73", 1, 10000, 1), ("99", 1, 10000, 1)]
            old = _cgi_topic_rows(session, 2025, sections)
            new = _cgi_topic_rows(session, 2026, sections)
            circular = [dict(row) for row in session.execute(CIRCULAR_OVERVIEW_SQL, {"year": 2026}).mappings()]
        return old + new + circular if old and new else []
    editions = [
        [row for row in retrieve(question, year) if row.get("edition_year") == year][:5]
        for year in years
    ]
    return [row for edition in editions for row in edition] if all(editions) else []


def demo_answer(question: str, excerpts: dict[str, dict]) -> ModelOutput:
    """Local extractive fallback without LLM interpretation."""
    comparison = len({row["edition_year"] for row in excerpts.values()}) > 1 and bool(COMPARISON_RE.search(question))
    overview = bool(cgi_overview_sections(question) or fiscal_topic_articles(question) or comparison)
    selected = list(excerpts.items()) if overview else list(excerpts.items())[:3]
    excerpt_limit = 750 if overview else 360
    parts: list[str] = []
    source_ids: list[str] = []
    for source_id, excerpt in selected:
        body = excerpt["body"].strip()
        shortened = body[:excerpt_limit].rsplit(" ", 1)[0] if len(body) > excerpt_limit else body
        suffix = "…" if len(shortened) < len(body) else ""
        label = excerpt.get("article") or excerpt.get("section") or f"page {excerpt['page']}"
        if comparison:
            label = f"{excerpt['edition_year']} · {label}"
        parts.append(f"[{source_id} · {label}] « {shortened}{suffix} »")
        source_ids.append(source_id)
    return ModelOutput(
        text="Mode extractif local (sans interprétation juridique) — passages pertinents :\n\n" + "\n\n".join(parts),
        source_ids=source_ids,
    )


def build_prompt(question: str, excerpts: dict[str, dict], identification_only: bool = False) -> str:
    context = "\n\n".join(
        f"[{key}] {row['title']} (domaine {row.get('domain', 'fiscal')}, édition {row['edition_year']}, "
        f"{row['article'] or row.get('section') or 'article non identifié'}, page PDF {row['page']}) : {row['body']}"
        for key, row in excerpts.items()
    )
    edition_hint = (
        "La question demande ce qui figure dans l'édition citée du document. Décris les dispositions "
        "écrites dans les extraits sans conclure sur leur date d'application. "
        if re.search(r"\b(figur\w*|mentionn\w*|contien\w*|prévoi\w*)\b", question, re.IGNORECASE)
        else ""
    )
    identification_hint = (
        "La question demande d'identifier ou de résumer un texte juridique. Résume uniquement les dispositions "
        "présentes dans les extraits en précisant le document et son édition, sans affirmer son applicabilité "
        "à une situation ou une année non précisée. "
        if identification_only
        else ""
    )
    comparison_hint = (
        "Compare les deux éditions demandées. Pour une différence entre deux dispositions, cite un extrait "
        "de chaque édition qui l'établit. Présente séparément les nouvelles mesures documentées par la circulaire "
        "et indique quand les extraits ne permettent pas une comparaison exhaustive. "
        if COMPARISON_RE.search(question) and len({row["edition_year"] for row in excerpts.values()}) > 1
        else ""
    )
    return (
        "Réponds en français à la question sur le droit marocain (fiscal, comptable, commercial ou civil), "
        "uniquement à partir des extraits ci-dessous. N'invente aucune règle ni citation. "
        "Si les extraits ne suffisent pas, réponds avec une courte explication et une liste vide d'identifiants. "
        "Quand la question demande ce qui figure dans une édition du code, rapporte les dispositions explicitement "
        "écrites dans les extraits. Distingue l'année de l'édition d'une date d'application : n'affirme pas qu'une "
        "disposition s'applique à une date précise sans preuve dans les extraits. Renvoie le texte et les identifiants "
        "exacts des extraits utilisés. Si un exemple chiffré est demandé, indique les hypothèses et montre le calcul "
        "à partir du barème ou de la règle citée.\n\n"
        f"{edition_hint}{identification_hint}{comparison_hint}Question : {question}\n\nExtraits :\n{context}"
    )


class GeminiQuotaExceeded(Exception):
    """Gemini refused the request because its quota was exhausted."""


def gemini_answer(question: str, excerpts: dict[str, dict], identification_only: bool = False) -> ModelOutput:
    if not settings.gemini_api_key:
        raise HTTPException(503, "Gemini n'est pas configuré sur le serveur.")
    prompt = build_prompt(question, excerpts, identification_only=identification_only)
    try:
        with genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=20000)) as client:
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=ModelOutput, temperature=0
                ),
            )
        return ModelOutput.model_validate_json(response.text or "")
    except errors.APIError as exc:
        if exc.code == 429:
            raise GeminiQuotaExceeded from None
        if exc.code in (408, 504):
            raise HTTPException(504, "Gemini n'a pas répondu à temps.") from None
        raise HTTPException(503, "Gemini est temporairement indisponible.") from None
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Gemini n'a pas répondu à temps.") from None
    except httpx.HTTPError:
        raise HTTPException(503, "La connexion à Gemini est temporairement indisponible.") from None
    except ValidationError:
        raise ValueError("Invalid model output") from None


def _clarify_ambiguous_reference(ref: LegalReference) -> ChatResponse:
    if ref.kind == "law":
        if ref.law_number:
            text_msg = (
                f"La référence « {ref.normalized} » est ambiguë (une loi ne doit pas être confondue avec "
                f"l'article {ref.law_number} du CGI). Précisez le numéro complet du texte (ex. XX-YY), "
                "son titre exact, son année ou le domaine concerné."
            )
        else:
            text_msg = (
                f"La référence « {ref.normalized} » est ambiguë : précisez l'année budgétaire, "
                "le numéro complet (ex. XX-YY) ou le domaine fiscal concerné."
            )
        return ChatResponse(status="needs_clarification", text=text_msg)
    return ChatResponse(
        status="needs_clarification",
        text=(
            f"La référence « {ref.normalized} » est ambiguë : précisez s'il s'agit d'un article "
            "(par exemple du CGI ou du DOC) ou d'une loi avec son numéro complet, ainsi que le titre, "
            "l'année ou le domaine concerné."
        ),
    )


def _insufficient_reference_message(ref: LegalReference | None, year: int | None, domains: list[str]) -> str:
    if ref is not None and ref.kind == "law":
        if year is not None:
            return (
                f"Aucune disposition correspondant à {ref.normalized} pour {year} ne figure dans les textes "
                "indexés du corpus."
            )
        return (
            f"Aucune disposition correspondant à {ref.normalized} ne figure dans les textes indexés du corpus "
            "(CGI 2023–2026, LF 2026, Notes circulaires 735 et 737, Loi 44-03/9-88, DOC). "
            "Ce corpus ne permet pas de répondre sur un texte hors champ ou non importé."
        )
    if ref is not None and ref.kind == "article" and ref.article and year is None:
        return f"L'{ref.article.lower()} demandé ne figure pas dans les textes indexés du corpus."
    if "commercial" in domains:
        return (
            "Le Code de commerce (loi n° 15-95) n'est pas encore importé dans ce corpus (le PDF officiel "
            "sur Adala n'est pas directement accessible automatiquement et nécessite un import manuel)."
        )
    if "comptable" in domains:
        return (
            "Les extraits indexés du domaine comptable (actuellement limités à la loi n° 44-03 modifiant la loi n° 9-88 ; "
            "le CGNC Tome II scanné nécessite un OCR préalable) ne suffisent pas pour répondre à cette question."
        )
    return "Les textes indexés ne suffisent pas pour répondre à cette question et cette année."


def answer(request: ChatRequest) -> ChatResponse:
    question = request.question.strip()
    ref = parse_legal_reference(question)
    domains = detect_domains(question)
    mode = effective_chat_provider()

    if FOREIGN_JURISDICTION_RE.search(question) and not (
        re.search(r"\bmaroc\w*\b", question, re.IGNORECASE)
        and re.search(r"\bconventions?\b|double imposition", question, re.IGNORECASE)
    ):
        return ChatResponse(
            status="insufficient_sources",
            text="Le corpus couvre le droit marocain. Il ne contient pas la législation fiscale des autres pays.",
            mode=mode,
        )

    if not domains and ref is None:
        return ChatResponse(
            status="insufficient_sources",
            text="La question ne relève pas des textes juridiques et fiscaux indexés.",
            mode=mode,
        )
    if ref is not None and ref.ambiguous:
        resp = _clarify_ambiguous_reference(ref)
        resp.mode = mode
        return resp
    if re.search(r"plus[- ]value.*cession d['’]actifs", question, re.IGNORECASE) and not re.search(
        r"\b(?:immobilisation\w*|immeuble\w*|immobili\w*|titres?|actions?|soci[ée]t[ée]s?|entreprises?)\b", question, re.IGNORECASE
    ):
        return ChatResponse(status="needs_clarification", text="Quel actif est cédé et qui le vend ? Précisez s’il s’agit par exemple d’une immobilisation d’entreprise, d’un immeuble ou de titres.", mode=mode)
    is_rate_from_turnover = bool(
        re.search(r"\btaux\b", question, re.IGNORECASE)
        and re.search(r"\bIS\b|impôt sur les sociétés", question, re.IGNORECASE)
        and re.search(r"\bCA\b|chiffre d.affaires", question, re.IGNORECASE)
        and not re.search(r"\bbénéfice\b|résultat fiscal", question, re.IGNORECASE)
    )
    identification_only = is_text_identification(question, ref, domains)
    years = set(int(value) for value in re.findall(r"\b20\d{2}\b", question))
    comparison = len(years) == 2 and bool(COMPARISON_RE.search(question))
    default_edition = (
        not years and (ref is None or ref.kind == "article") and "fiscal" in domains and not identification_only
        and not re.search(r"\b(?:mon|ma|mes|notre|nos|dois-je|puis-je|précédent\w*|dernier\w*)\b", question, re.IGNORECASE)
    )
    if (len(years) > 1 and not comparison) or (not years and (is_rate_from_turnover or not (identification_only or default_edition))):
        return ChatResponse(
            status="needs_clarification",
            text=(
                "Pour quel exercice ? Le chiffre d'affaires seul ne détermine pas le taux d'IS : précisez aussi le bénéfice net imposable et l'activité de la société."
                if is_rate_from_turnover else
                "Pour quelle année souhaitez-vous connaître la règle applicable ? Précisez aussi le revenu, le bénéfice, le produit ou l'opération si nécessaire."
            ),
            mode=mode,
        )
    # Use the current CGI edition in the corpus for general questions with no requested year.
    year = None if comparison else next(iter(years), 2026 if default_edition else None)
    if is_rate_from_turnover:
        return ChatResponse(
            status="needs_clarification",
            text="Le chiffre d'affaires seul ne détermine pas le taux d'IS. Quel est le bénéfice net imposable et quelle est l'activité de la société pour l'exercice concerné ?",
            mode=mode,
        )
    if not comparison and re.search(r"\ble taux de TVA\b", question, re.IGNORECASE) and not re.search(r"\b(article\s+\d+|pour\s+\w+|sur\s+\w+|applicable\s+à)\b", question, re.IGNORECASE):
        return ChatResponse(status="needs_clarification", text="Pour quel produit ou quelle opération souhaitez-vous connaître le taux de TVA ?", mode=mode)
    if year is not None and not 2020 <= year <= 2035:
        return ChatResponse(status="insufficient_sources", text="Aucune édition vérifiée du corpus ne couvre cette année.", mode=mode)
    try:
        rows = retrieve_comparison(question, sorted(years), ref) if comparison else retrieve(question, year)
    except SQLAlchemyError:
        raise HTTPException(503, "La base de sources est indisponible.") from None
    except Exception:
        raise HTTPException(503, "Le modèle d'embeddings local est indisponible.") from None
    if not rows:
        if comparison:
            return ChatResponse(status="insufficient_sources", text="Les passages indexés ne couvrent pas les deux éditions demandées pour cette comparaison.", mode=mode)
        return ChatResponse(status="insufficient_sources", text=_insufficient_reference_message(ref, year, domains), mode=mode)
    if year is None and ref is not None and ref.kind == "article" and re.search(r"\bCGI\b|code général des impôts", question, re.IGNORECASE) and not comparison:
        latest = max((row["edition_year"] or 0 for row in rows), default=0)
        rows = [row for row in rows if (row["edition_year"] or 0) == latest]
    if year is not None:
        day_match = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", question)
        months = {name: index for index, name in enumerate(("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"), 1)}
        month_match = re.search(r"\b(" + "|".join(months) + r")\b", question, re.IGNORECASE)
        period: tuple[date, date] | None = None
        try:
            if day_match:
                day = date(int(day_match.group(3)), int(day_match.group(2)), int(day_match.group(1)))
                period = (day, day)
            elif month_match:
                month = months[month_match.group(1).lower()]
                period = (date(year, month, 1), date(year, month, monthrange(year, month)[1]))
        except ValueError:
            return ChatResponse(status="needs_clarification", text="La date indiquée n'est pas valide. Précisez une date correcte.", mode=mode)
        partial_year = any((row["effective_from"] and row["effective_from"].year == year) or (row["effective_until"] and row["effective_until"].year == year) for row in rows)
        if partial_year and period is None:
            return ChatResponse(status="needs_clarification", text="Une disposition a changé pendant cette année. Précisez le mois ou la date de l'opération.", mode=mode)
        if period:
            if period[0].year != year:
                return ChatResponse(status="needs_clarification", text="L'année et la date indiquées ne correspondent pas.", mode=mode)
            overlapping = [row for row in rows if (not row["effective_from"] or row["effective_from"] <= period[1]) and (not row["effective_until"] or row["effective_until"] >= period[0])]
            if any((row["effective_from"] and row["effective_from"] > period[0]) or (row["effective_until"] and row["effective_until"] < period[1]) for row in overlapping):
                return ChatResponse(status="needs_clarification", text="Une disposition change pendant ce mois. Précisez le jour de l'opération.", mode=mode)
            rows = [row for row in overlapping if (not row["effective_from"] or row["effective_from"] <= period[0]) and (not row["effective_until"] or row["effective_until"] >= period[1])]
            if not rows:
                return ChatResponse(status="insufficient_sources", text="Aucune source indexée ne couvre cette date.", mode=mode)
    excerpts = {f"E{index}": row for index, row in enumerate(rows, 1)}
    edition_note = f"Selon le CGI et les textes indexés pour {year}.\n\n" if default_edition else ""
    quota_note = ""
    if mode == "gemini":
        try:
            output = gemini_answer(question, excerpts, identification_only=identification_only)
        except GeminiQuotaExceeded:
            mode = "extractive"
            quota_note = "Quota Gemini atteint. Voici les extraits des sources officielles.\n\n"
        except ValueError:
            return ChatResponse(status="insufficient_sources", text="La réponse du modèle n'a pas pu être vérifiée contre les sources.", mode="gemini")
    if mode == "extractive":
        output = demo_answer(question, excerpts)

    valid_ids = [source_id for source_id in dict.fromkeys(output.source_ids) if source_id in excerpts]
    has_unknown = any(source_id not in excerpts for source_id in output.source_ids)
    if not valid_ids or has_unknown:
        return ChatResponse(
            status="answer",
            text=f"{edition_note}Réponse non vérifiée : {output.text}",
            citations=[],
            simulated=False,
            unverified=True,
            mode="gemini",
        )
    citations = []
    for source_id in valid_ids:
        row = excerpts[source_id]
        citations.append(Citation(
            source_id=source_id,
            title=row["title"],
            url=f"{row['official_url']}#page={row['page']}",
            domain=row.get("domain") or "fiscal",
            authority=row.get("authority"),
            article=row["article"],
            section=row.get("section"),
            page=row["page"],
            edition_year=row["edition_year"],
            version=row["version"],
        ))
    return ChatResponse(
        status="answer", text=edition_note + quota_note + output.text, citations=citations,
        simulated=mode == "extractive", unverified=False, mode=mode,
    )
