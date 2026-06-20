"""Profanity detection for review submission (W7-01).

Self-contained and offline by design, mirroring the project's offline-first
ethos (see ``app/utils/hibp.py``). No third-party dependency is introduced.

Detection strategy
------------------
1. Normalise the candidate text: lower-case, fold a small set of common
   "leetspeak" substitutions (``$`` -> ``s``, ``@`` -> ``a`` ...), and collapse
   runs of 3+ repeated characters (``"fuuuuck"`` -> ``"fuck"``).
2. Match a curated word list using ``\b`` word boundaries. Boundary matching
   avoids the classic "Scunthorpe problem" (false positives such as ``class``
   or ``assess``) that naive substring matching produces.

Behaviour is configurable via application config:
    ``REVIEW_PROFANITY_MODE``         -> "moderate" (default) | "reject"
    ``REVIEW_PROFANITY_EXTRA_WORDS``  -> iterable of additional banned words
"""

from __future__ import annotations

import re
from functools import lru_cache

from flask import current_app

# Mode constants ------------------------------------------------------------
MODE_MODERATE = "moderate"  # Option B: persist the review flagged for moderation
MODE_REJECT = "reject"      # Option A: reject the submission outright
_VALID_MODES = {MODE_MODERATE, MODE_REJECT}

# Curated base word list. Kept deliberately small and maintainable; deployments
# extend it through ``REVIEW_PROFANITY_EXTRA_WORDS`` rather than editing source.
_DEFAULT_PROFANITY: frozenset[str] = frozenset(
    {
        "arse",
        "arsehole",
        "ass",
        "asshole",
        "bastard",
        "bitch",
        "bollocks",
        "bullshit",
        "cock",
        "crap",
        "cunt",
        "dick",
        "dickhead",
        "douche",
        "dumbass",
        "fuck",
        "fucked",
        "fucker",
        "fucking",
        "goddamn",
        "jackass",
        "motherfucker",
        "piss",
        "prick",
        "pussy",
        "shit",
        "shitty",
        "slut",
        "twat",
        "wanker",
        "whore",
    }
)

# Common leetspeak / obfuscation substitutions folded before matching.
_LEET_MAP = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "8": "b",
        "@": "a",
        "$": "s",
        "!": "i",
    }
)

_REPEAT_RUN = re.compile(r"(.)\1{2,}")


def _normalise(text: str) -> str:
    """Lower-case, fold leetspeak, and collapse 3+ char runs to a single char."""
    folded = text.lower().translate(_LEET_MAP)
    return _REPEAT_RUN.sub(r"\1", folded)


@lru_cache(maxsize=8)
def _compile_pattern(words: frozenset[str]) -> re.Pattern[str]:
    # Longest first so multi-word/compound terms win over their substrings.
    ordered = sorted((re.escape(w) for w in words), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(ordered) + r")\b")


def _active_wordset() -> frozenset[str]:
    extra = ()
    if current_app:
        extra = current_app.config.get("REVIEW_PROFANITY_EXTRA_WORDS", ()) or ()
    extra_normalised = frozenset(str(w).strip().lower() for w in extra if str(w).strip())
    if not extra_normalised:
        return _DEFAULT_PROFANITY
    return _DEFAULT_PROFANITY | extra_normalised


def find_profanity(text: str | None) -> list[str]:
    """Return the sorted, de-duplicated list of banned words found in ``text``."""
    if not text:
        return []
    pattern = _compile_pattern(_active_wordset())
    matches = pattern.findall(_normalise(text))
    return sorted(set(matches))


def contains_profanity(text: str | None) -> bool:
    """Return ``True`` if ``text`` contains any banned word."""
    return bool(find_profanity(text))


def get_profanity_mode() -> str:
    """Resolve the configured profanity-handling mode (defaults to moderate)."""
    mode = MODE_MODERATE
    if current_app:
        mode = str(current_app.config.get("REVIEW_PROFANITY_MODE", MODE_MODERATE)).lower()
    return mode if mode in _VALID_MODES else MODE_MODERATE
