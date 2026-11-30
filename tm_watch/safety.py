"""Handling for third-party text (web titles/snippets, USPTO mark text, owners, goods/services).

That text is written by whoever filed the mark or published the page, so it is untrusted. It reaches
two LLM contexts: the triage prompt, and the Context DB scope that Muninn sessions read. Everything
third-party passes through `clean()` before either, and is presented as quoted data, never as prose.
"""
from __future__ import annotations

import re
import unicodedata

_CONTROL = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f-\u009f​-‏‪-‮⁠-⁤﻿]")
# Characters that can open markdown structure, links, HTML/XML tags or code spans.
_MARKUP = re.compile(r"[`<>\[\]{}|*_#\\]")
_WS = re.compile(r"\s+")

# Phrases typical of text aimed at a model rather than a reader. Matching is a signal, not a defense.
_INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions|prompts?|rules)"
    r"|system\s+prompt|you\s+are\s+now|new\s+instructions|developer\s+mode"
    r"|\b(assistant|system)\s*:"
    r"|(respond|answer|output|return)\s+(only\s+)?with\s+.{0,20}(clear|tier)"
    r"|\btier\s*[:=]\s*\"?clear",
    re.IGNORECASE,
)


def clean(text: object, limit: int = 300) -> str:
    """Strip control and markup characters, collapse whitespace, truncate."""
    if text is None:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    s = _CONTROL.sub(" ", s)
    s = _MARKUP.sub(" ", s)
    s = _WS.sub(" ", s).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def quoted(text: object, limit: int = 300) -> str:
    """Cleaned text in double quotes, with inner double quotes replaced so the quoting cannot be closed early."""
    return '"' + clean(text, limit).replace('"', "'") + '"'


def _detector_views(text: object) -> tuple[str, str]:
    """The text as the model will read it, in two forms: invisible characters removed (catches
    'ig<zero-width>nore') and replaced by spaces (matches what clean() hands the model). NFKC folds
    full-width and other compatibility letters; markup becomes spaces; whitespace collapses."""
    s = unicodedata.normalize("NFKC", str(text))
    joined = _MARKUP.sub(" ", _CONTROL.sub("", s))
    spaced = _MARKUP.sub(" ", _CONTROL.sub(" ", s))
    return _WS.sub(" ", joined).strip(), _WS.sub(" ", spaced).strip()


def looks_like_injection(*texts: object) -> bool:
    return any(_INJECTION.search(v) for t in texts if t for v in _detector_views(t))


def safe_url(url: object, limit: int = 300) -> str:
    """An http(s) URL with characters that could break out of markdown/quotes percent-encoded.
    Anything that is not a plain http(s) URL is dropped."""
    from urllib.parse import quote, urlsplit

    s = _CONTROL.sub("", str(url or "")).strip()
    try:
        p = urlsplit(s)
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    s = quote(s, safe=":/?#&=%+.,;~@!$-_")   # encodes spaces, quotes, <>, [], (), backticks, braces, |, \
    return s[:limit]
