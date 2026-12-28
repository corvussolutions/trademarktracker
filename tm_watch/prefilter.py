"""Deterministic pre-filter (spec 4.4). No LLM. Pure functions so they can be tested with fixtures."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import urlsplit

from metaphone import doublemetaphone
from rapidfuzz import fuzz

from . import seed

_PUNCT = re.compile(r"[^A-Z0-9 ]+")
_WS = re.compile(r"\s+")
_TM_SYMBOLS = re.compile("[\u2122\u2120\u00ae\u00a9]")    # ™ ℠ ® ©
FUZZY_ANCHOR = "CORVUS"
FUZZY_RATIO = 0.85
_ANCHOR_DM = {c for c in doublemetaphone(FUZZY_ANCHOR) if c}
# Common English words whose Double Metaphone equals CORVUS's (KRFS). Without this, every CURVES
# fitness filing in Class 041/044 would reach the LLM. Typosquats (KORVUS, CORVIS, KORVAS) still match.
FUZZY_STOPWORDS = {"CURVES", "CARVES", "CRAVES", "GRAVES", "GROVES", "GROOVES", "CURVS", "KRAVES"}


def normalize(text: str | None) -> str:
    """Uppercase, strip punctuation, collapse whitespace, drop a leading THE."""
    if not text:
        return ""
    # Fold accents first (Gróa -> GROA, Vǫxtr -> VOXTR) so they are not stripped as punctuation.
    # Trademark symbols become spaces first: NFKD alone turns ™/℠ into letters (CORVUS™ -> CORVUSTM). NFKD then
    # folds full-width and math-alphabet letters (ＣＯＲＶＵＳ, 𝐂𝐎𝐑𝐕𝐔𝐒) so a styled name still matches.
    t = _TM_SYMBOLS.sub(" ", text)
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    t = t.upper().replace("&", " AND ").replace("'", "")
    t = _WS.sub(" ", _PUNCT.sub(" ", t)).strip()
    if t.startswith("THE "):
        t = t[4:]
    return t


def contains_phrase(haystack_norm: str, phrase: str) -> bool:
    p = normalize(phrase)
    return bool(p) and re.search(rf"(?<![A-Z0-9]){re.escape(p)}(?![A-Z0-9])", haystack_norm) is not None


def fuzzy_corvus_token(mark_norm: str) -> str | None:
    """Return the token that fuzzily matches CORVUS (Levenshtein ratio >= 0.85 or equal Double Metaphone)."""
    for tok in mark_norm.split():
        if len(tok) < 4 or tok in FUZZY_STOPWORDS:
            continue
        if fuzz.ratio(tok, FUZZY_ANCHOR) / 100.0 >= FUZZY_RATIO:
            return tok
        # Sound-alike only for tokens starting like CORVUS; Double Metaphone also maps G-words
        # (GIRAFFES, GARVIS, GRAVAS) to KRFS.
        if tok[0] in "CKQ" and _ANCHOR_DM & {c for c in doublemetaphone(tok) if c}:
            return tok
    return None


def norm_class(c: Any) -> str | None:
    s = str(c).strip()
    if not s:
        return None
    if s.isdigit():
        return s.zfill(3)
    return s.upper()


def norm_design_code(c: str) -> str:
    return re.sub(r"\D", "", c or "")


@dataclass
class MarkMatch:
    mark_key: str
    reason: str          # e.g. "term:KORVUS", "fuzzy:CORVIS", "design:031501"
    scope: str           # primary | related | unknown
    classes: list[str] = field(default_factory=list)


@dataclass
class FilterResult:
    keep: bool
    matches: list[MarkMatch] = field(default_factory=list)
    drop_reason: str | None = None

    @property
    def mark_keys(self) -> list[str]:
        return sorted({m.mark_key for m in self.matches})

    @property
    def best_scope(self) -> str:
        scopes = {m.scope for m in self.matches}
        for s in ("primary", "related", "unknown"):
            if s in scopes:
                return s
        return "none"


def is_own_filing(owner: str | None, attorney: str | None = None, correspondent: str | None = None) -> bool:
    o = normalize(owner)
    if any(x in o for x in seed.OWNER_EXCLUSIONS):
        return True
    a = normalize(" ".join(filter(None, [attorney, correspondent])))
    return any(x in a for x in seed.ATTORNEY_EXCLUSIONS)


def _word_matches(mark_norm: str, marks: dict[str, dict]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for key, m in marks.items():
        for term in m.get("terms") or []:
            if contains_phrase(mark_norm, term):
                out.append((key, f"term:{normalize(term)}"))
                break
    if not any(k == "corvus" for k, _ in out) and "corvus" in marks:
        tok = fuzzy_corvus_token(mark_norm)
        if tok:
            out.append(("corvus", f"fuzzy:{tok}"))
    return out


def _design_matches(design_codes: Iterable[str], marks: dict[str, dict]) -> list[tuple[str, str]]:
    codes = [norm_design_code(c) for c in design_codes if c]
    out = []
    for key, m in marks.items():
        # Any one entry matches; an entry "A+B" needs every part (each part is a code prefix).
        combos = [[norm_design_code(x) for x in c.split("+")] for c in m.get("design_codes") or []]
        letters = [norm_design_code(c) for c in m.get("letter_codes") or []]
        if not combos:
            continue
        hit_bird = None
        for parts in combos:
            found = [next((c for c in codes if c.startswith(p)), None) for p in parts]
            if all(found):
                hit_bird = "+".join(found)
                break
        hit_letter = next((c for c in codes if any(c.startswith(p) for p in letters)), None) if letters else None
        require_both = bool(letters) and m.get("require_both", False)
        if hit_bird and (hit_letter or not require_both):
            out.append((key, f"design:{hit_bird}"))
    return out


def evaluate_uspto(rec: dict[str, Any], marks: dict[str, dict]) -> FilterResult:
    """rec: parsed case file (see uspto.parse_case_file)."""
    if is_own_filing(rec.get("owner"), rec.get("attorney"), rec.get("correspondent")):
        return FilterResult(False, drop_reason="own_filing")
    mark_norm = normalize(rec.get("mark_text"))
    raw = _word_matches(mark_norm, marks) if mark_norm else []
    raw += _design_matches(rec.get("design_codes") or [], marks)
    if not raw:
        return FilterResult(False, drop_reason="no_term_match")

    classes = {c for c in (norm_class(x) for x in rec.get("classes") or []) if c}
    matches: list[MarkMatch] = []
    for key, reason in raw:
        m = marks[key]
        prim = classes & set(m.get("classes_primary") or [])
        rel = classes & set(m.get("classes_related") or [])
        if prim:
            matches.append(MarkMatch(key, reason, "primary", sorted(prim)))
        elif rel:
            matches.append(MarkMatch(key, reason, "related", sorted(rel)))
        elif not classes:
            matches.append(MarkMatch(key, reason, "unknown", []))
    if not matches:
        return FilterResult(False, drop_reason="class_out_of_scope")
    return FilterResult(True, matches)


def evaluate_web(title: str, snippet: str, marks: dict[str, dict], queried_mark: str | None = None) -> FilterResult:
    """Web results have no class data; require an exact watch term in the title or snippet."""
    text_norm = normalize(f"{title} {snippet}")
    matches = []
    for key, m in marks.items():
        for term in m.get("terms") or []:
            if contains_phrase(text_norm, term):
                matches.append(MarkMatch(key, f"term:{normalize(term)}", "unknown"))
                break
    if not matches:
        return FilterResult(False, drop_reason="no_term_match")
    # Prefer the most specific mark: a "CORVUS EFFECT" hit is not also reported as plain "corvus".
    keys = {mm.mark_key for mm in matches}
    if keys & {"corvus_effect", "corvus_roost"} and "corvus" in keys:
        matches = [mm for mm in matches if mm.mark_key != "corvus"]
    return FilterResult(True, matches)


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def own_url(url: str) -> bool:
    """True if the URL's host and path exactly match one of our own listings (seed.OWN_URLS)."""
    from urllib.parse import urlsplit
    try:
        p = urlsplit(url or "")
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or p.username or p.password:
        return False
    host = (p.hostname or "").lower().rstrip(".")
    return any(re.fullmatch(h, host) and re.fullmatch(pat, p.path) for h, pat in seed.OWN_URLS)


def match_own_web(entities: list[dict], title: str, snippet: str, url: str) -> dict | None:
    """Own properties: exact host+path listings (seed.OWN_URLS) or own domains. Titles, snippets and other
    free text are deliberately not used: anyone can write our names or handles into their own page."""
    if own_url(url):
        return {"name": "own listing (seed.OWN_URLS)", "kind": "own"}
    return match_entity([e for e in entities if e["kind"] == "own"], text=title, url=url)


def match_entity(entities: list[dict], *, text: str = "", url: str = "", owner: str = "") -> dict | None:
    """Return the first seeded known/noise/own entity this hit belongs to, if any."""
    host = host_of(url) if url else ""
    text_norm = normalize(f"{text} {owner}")
    for e in entities:
        for d in e.get("domains") or []:
            d = d.lower()
            if host and (host == d or host.endswith("." + d)):
                return e
        if e["kind"] == "own":
            continue   # own properties: domains above or seed.OWN_URLS only, never free text or URL substrings
        for t in e.get("match_terms") or []:
            if contains_phrase(text_norm, t):
                return e
    return None
