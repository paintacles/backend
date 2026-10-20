"""Turn what a shopper typed into SQL, and decide what of it may be remembered.

Text in, expressions out; nothing here touches a session. Three tiers, cheapest first:

1. strict: PostgreSQL full text (stemmed, accent folded, quotes, `-exclude`, `or`) over the
   query plus its synonym variants, with the last word also matched as a prefix, so search
   as you type finds "hood" before the shopper reaches "hoodie".
2. fuzzy: when strict finds nothing, trigram word similarity over title and tags, which
   forgives a typo ("hodie").
3. ranking: field weight, exact and prefix title bonuses, then small nudges for products that
   can be bought, are on sale, or are new.

SQLite (the default test database) has neither full text nor trigrams, so it gets a plain
every-word LIKE: same results for ordinary queries, no stemming, no typo tolerance.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import reduce

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSQUERY, TSVECTOR
from sqlalchemy.sql.elements import ColumnElement, Grouping

from domains.catalog import collection_rules, search_synonyms
from domains.catalog.models import Product

MAX_QUERY_CHARS = 100
MAX_VARIANTS = 8
FUZZY_THRESHOLD = "0.45"
# D, C, B, A: how much a hit in each field counts toward ts_rank_cd (title is A, tags B).
FIELD_WEIGHTS = "{0.1,0.2,0.5,1.0}"

_SEGMENT = re.compile(r'-?"[^"]*"?|\S+')
_WORD = re.compile(r"[a-z0-9]+")
# What looks like personal data in a search box: an address, a link, a long number (phone,
# card, order id), or prose rather than a product search.
_NOT_A_PRODUCT_SEARCH = re.compile(r"@|https?:|www\.|\d{5,}|\d[\d\s().-]{8,}\d")
MAX_LOGGED_WORDS = 8
MAX_LOGGED_CHARS = 64


def normalize(raw: str | None) -> str:
    """The query as searched: NFKC, no control characters, single spaces, bounded length."""
    text = unicodedata.normalize("NFKC", raw or "")
    text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in text)
    return " ".join(text.split())[:MAX_QUERY_CHARS].strip()


@dataclass(frozen=True)
class Segment:
    text: str
    plain: bool  # a bare word: not a "quoted phrase", not -negated, not the word `or`


def segments(query: str) -> list[Segment]:
    found = []
    for raw in _SEGMENT.findall(query):
        plain = (
            not raw.startswith(('"', "-"))
            and raw.lower() != "or"
            and bool(search_synonyms.fold(raw))
        )
        found.append(Segment(raw, plain))
    return found


def variants(query: str) -> list[str]:
    """The query itself, then copies with one run of words swapped for each synonym."""
    parts = segments(query)
    found = [query]
    for start in range(len(parts)):
        for size in range(min(search_synonyms.LONGEST, len(parts) - start), 0, -1):
            window = parts[start : start + size]
            if not all(s.plain for s in window):
                continue
            key = search_synonyms.fold(" ".join(s.text for s in window))
            options = search_synonyms.alternatives(key.split()) if key else []
            for alternative in options:
                swapped = [*(s.text for s in parts[:start]), alternative]
                swapped += [s.text for s in parts[start + size :]]
                candidate = " ".join(swapped)
                if candidate not in found:
                    found.append(candidate)
            if options:
                break  # the longest term here is swapped; shorter ones inside it are not
    return found[:MAX_VARIANTS]


def positive_text(query: str) -> str:
    """The words the shopper wants: folded, without -exclusions or the word `or`."""
    kept = [
        s.text for s in segments(query) if not s.text.startswith("-") and s.text.lower() != "or"
    ]
    return search_synonyms.fold(" ".join(kept))


def exclusions(query: str) -> list[str]:
    """The folded text of each -excluded word or "phrase"."""
    found = []
    for part in segments(query):
        if part.text.startswith("-") and len(part.text) > 1:
            text = search_synonyms.fold(part.text[1:])
            if text:
                found.append(text)
    return found


def prefix_split(query: str) -> tuple[str, str] | None:
    """(everything before the last word, the last word) when the last word can be a prefix."""
    parts = segments(query)
    if not parts or not parts[-1].plain:
        return None
    word = search_synonyms.fold(parts[-1].text).replace(" ", "")
    if len(word) < 2 or not _WORD.fullmatch(word):
        return None  # non-latin or mixed: leave to the stemmed match
    return " ".join(s.text for s in parts[:-1]), word


def loggable_term(query: str) -> str | None:
    """The form of a search that may be counted, or None when it must not be stored.

    Words only (operators and punctuation dropped), lower case, short. Anything that looks
    like personal data or a sentence is not remembered at all."""
    text = normalize(query)
    if not text or _NOT_A_PRODUCT_SEARCH.search(text):
        return None
    folded = search_synonyms.fold(text)
    words = folded.split()
    if len(folded) < 2 or len(words) > MAX_LOGGED_WORDS or len(folded) > MAX_LOGGED_CHARS:
        return None
    return folded


# --- PostgreSQL -------------------------------------------------------------------------


def _vector() -> ColumnElement:
    return sa.literal_column("products.search_vector", type_=TSVECTOR)


def _text() -> ColumnElement:
    return sa.literal_column("products.search_text", type_=sa.Text)


def _english() -> ColumnElement:
    return sa.literal_column("'english'")


def _websearch(text: str) -> ColumnElement:
    return sa.func.websearch_to_tsquery(_english(), sa.func.immutable_unaccent(text), type_=TSQUERY)


def _tsquery_or(left: ColumnElement, right: ColumnElement) -> ColumnElement:
    return left.op("||", precedence=5)(right)


def tsquery(query: str) -> ColumnElement:
    """One tsquery: the query, its synonym variants, and the last word as a prefix."""
    options = [_websearch(v) for v in variants(query)]
    split = prefix_split(query)
    if split is not None:
        rest, word = split
        prefix = sa.func.to_tsquery(sa.literal_column("'simple'"), f"{word}:*", type_=TSQUERY)
        if rest:
            prefix = Grouping(_websearch(rest).op("&&", precedence=6)(prefix))
        options.append(prefix)
    # In PostgreSQL `@@`, `||` and `&&` share one precedence level, so group explicitly.
    return Grouping(reduce(_tsquery_or, options))


def strict_clause(query: str) -> ColumnElement[bool]:
    return _vector().op("@@", is_comparison=True)(tsquery(query))


def fuzzy_clause(query: str) -> ColumnElement[bool]:
    """Strict, or close enough by trigram word similarity (needs the threshold set first).
    The close matches still honor every -exclusion exactly."""
    needle = positive_text(query)
    if not needle:
        return strict_clause(query)
    keep = [~_vector().op("@@", is_comparison=True)(_websearch(word)) for word in exclusions(query)]
    close = sa.literal(needle).op("<%", is_comparison=True)(_text())
    return sa.or_(strict_clause(query), sa.and_(close, *keep))


def set_fuzzy_threshold() -> sa.TextClause:
    return sa.text(
        f"SELECT set_config('pg_trgm.word_similarity_threshold', '{FUZZY_THRESHOLD}', true)"
    )


def relevance(query: str, *, fuzzy: bool) -> ColumnElement[float]:
    """Higher is better. Field-weighted full text, plus exact/prefix title bonuses, plus small
    nudges so that between two equal text matches the buyable, discounted, newer one leads."""
    needle = positive_text(query)
    title = sa.func.lower(sa.func.immutable_unaccent(Product.title))
    score = sa.func.ts_rank_cd(
        sa.literal_column(f"'{FIELD_WEIGHTS}'::float4[]"), _vector(), tsquery(query), 32
    )
    if fuzzy and needle:
        score = score + sa.func.word_similarity(needle, _text())
    score = (
        score
        + sa.case(
            (title == needle, 1.0),
            (title.like(f"{_like_escape(needle)}%", escape="\\"), 0.4),
            else_=0.0,
        )
        + sa.case((collection_rules.has_sellable_variant(), 0.15), else_=0.0)
        + sa.case((collection_rules.on_sale_clause(), 0.05), else_=0.0)
        + 0.1
        / (1.0 + sa.func.extract("epoch", sa.func.now() - Product.created_at) / (30 * 86400.0))
    )
    return score


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def substring_clause(needle: str) -> ColumnElement[bool]:
    """Title or tags contain the (folded) text; served by the trigram index."""
    return _text().like(f"%{_like_escape(needle)}%", escape="\\")


# --- SQLite fallback --------------------------------------------------------------------


def _any_field_has(word: str) -> ColumnElement[bool]:
    pattern = f"%{_like_escape(word)}%"
    tags = sa.func.lower(sa.cast(sa.func.json_extract(Product.metafields, "$.tags"), sa.String))
    return sa.or_(
        sa.func.lower(Product.title).like(pattern, escape="\\"),
        sa.func.lower(sa.func.coalesce(Product.description, "")).like(pattern, escape="\\"),
        tags.like(pattern, escape="\\"),
    )


def like_clause(query: str) -> ColumnElement[bool]:
    """Every word must appear in the title, description or tags (or a synonym of it does)."""
    words = search_synonyms.fold(query).split()
    clauses = []
    for word in words:
        options = [_any_field_has(word)]
        options += [_any_field_has(alt.lower()) for alt in search_synonyms.alternatives([word])]
        clauses.append(sa.or_(*options))
    return sa.and_(*clauses) if clauses else sa.false()


def like_relevance(query: str) -> ColumnElement[int]:
    needle = search_synonyms.fold(query)
    return sa.case(
        (sa.func.lower(Product.title).like(f"%{_like_escape(needle)}%", escape="\\"), 2), else_=1
    )
