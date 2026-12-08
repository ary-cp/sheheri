"""Rules for the text people write: posts, comments, messages, aliases.

Text arrives from many keyboards. The same Hindi word can come in two Unicode
forms (a nukta letter such as ज़ precomposed or as ज + ़), which made a search
miss posts that look identical on screen. Invisible characters let one text
pose as another, and direction overrides (U+202E) make "txt.exe" display as
"exe.txt". So every text is put in one form (NFC), and characters with no
visible use in this app are removed: control characters other than line
breaks and tabs, direction overrides and isolates, zero-width spaces and the
byte-order mark. The joiners Indian scripts need for conjuncts (ZWJ, ZWNJ)
are kept in text, and refused in aliases, where they only hide differences.

Aliases have stricter rules, because people decide whom to trust by them:
letters, digits and . _ - or single spaces; English letters or one of the
scripts of India's languages (Devanagari, Bengali, Gurmukhi, Gujarati, Odia,
Tamil, Telugu, Kannada, Malayalam), one script per alias, not mixed (a
Cyrillic "а" inside "amber" is how one alias poses as another); no staff-like
words; and not the same as an existing alias once case and separators are
ignored ("Amber_Lane" is "amber lane" is "amber.lane").
"""
from __future__ import annotations

import re
import unicodedata

_INVISIBLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200b\u2060\ufeff"
                        # Characters that draw nothing yet count as letters or symbols, the
                        # usual way to post a "blank" title or alias (round 4): the Hangul
                        # fillers, the braille blank, the Mongolian vowel separator, the
                        # combining grapheme joiner, invisible math operators.
                        "\u115f\u1160\u3164\uffa0\u2800\u180e\u034f\u2061-\u2064\u17b4\u17b5]")
# Combining marks stacked on one letter. Indian scripts need up to three (ज़ु
# with chandrabindu: nukta, vowel sign, chandrabindu); "zalgo" text piles up
# dozens, which draw over the lines above and below, covering other posts.
MAX_MARKS = 4
_MANY_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t 　]+")


def _cap_marks(text: str) -> str:
    out, run = [], 0
    for ch in text:
        if unicodedata.category(ch) in ("Mn", "Me"):
            run += 1
            if run > MAX_MARKS:
                continue
        else:
            run = 0
        out.append(ch)
    return "".join(out)


def visible(text: str) -> bool:
    """Whether the text shows anything: a letter, digit, symbol (emoji) or punctuation."""
    return any(unicodedata.category(ch)[0] in "LNSP" for ch in text)


def clean_text(value, *, multiline: bool = True):
    """One Unicode form, no invisible or direction-changing characters, no
    towers of combining marks. Text that had something in it but shows
    nothing is refused (ValueError), instead of becoming an empty-looking post."""
    if not isinstance(value, str):
        return value
    text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    text = _cap_marks(_INVISIBLE.sub("", text))
    if multiline:
        text = _MANY_BLANK_LINES.sub("\n\n", text)
    else:
        text = _SPACES.sub(" ", text.replace("\n", " "))
    text = text.strip()
    if (text or value.strip()) and not visible(text):
        raise ValueError("This text would show as blank. Write some letters, numbers or emoji.")
    return text


def clean_line(value):
    return clean_text(value, multiline=False)


# ── aliases ────────────────────────────────────────────────────────────────

ALIAS_MIN, ALIAS_MAX = 3, 30
_SEPARATORS = re.compile(r"[ ._\-]")
_WORDS = re.compile(r"^[^ ._\-]+(?:[ ._\-][^ ._\-]+)*$")      # single separators between words
# The scripts of India's languages that have their own letters (Unicode
# blocks). Within a block only letters, vowel signs and digits count, not
# punctuation (the danda), currency or other symbols. Urdu, Kashmiri and
# Sindhi (Arabic script), Ol Chiki or Meetei Mayek: add their blocks here.
INDIAN_SCRIPTS = (("Devanagari", 0x0900, 0x097F), ("Bengali", 0x0980, 0x09FF), ("Gurmukhi", 0x0A00, 0x0A7F),
                  ("Gujarati", 0x0A80, 0x0AFF), ("Odia", 0x0B00, 0x0B7F), ("Tamil", 0x0B80, 0x0BFF),
                  ("Telugu", 0x0C00, 0x0C7F), ("Kannada", 0x0C80, 0x0CFF), ("Malayalam", 0x0D00, 0x0D7F))


def _script_of(ch: str) -> str | None:
    """"Latin", "digit" (0-9, fits any script), an Indian script's name, or
    None for a character an alias may not contain."""
    if ch.isascii():
        return "Latin" if ch.isalpha() else "digit" if ch.isdigit() else None
    code = ord(ch)
    for name, low, high in INDIAN_SCRIPTS:
        if low <= code <= high:
            return name if unicodedata.category(ch)[0] in "LM" or unicodedata.category(ch) == "Nd" else None
    return None


def _tokens(alias: str) -> list[str]:
    """Runs of one script, or of digits: "admin123" -> admin, 123."""
    runs: list[str] = []
    kind = None
    for ch in _SEPARATORS.sub(" ", alias):
        this = _script_of(ch) if ch != " " else None
        if runs and this is not None and this == kind:
            runs[-1] += ch
        elif this is not None:
            runs.append(ch)
        kind = this
    return runs
# Words that read as the app or its staff speaking. Matched as whole words
# ("admin_raj", "admin123"), so "badminton" stays free.
RESERVED_WORDS = {"admin", "administrator", "moderator", "mod", "mods", "sheheri", "official", "support",
                  "staff", "helpdesk", "system", "security", "verified", "police", "शहरी"}
# Matched anywhere in the alias, separators ignored ("TheSheheriTeam").
RESERVED_INSIDE = ("sheheri", "moderator", "शहरी")


def alias_skeleton(alias: str) -> str:
    """The form two aliases are compared in: case and separators ignored.
    Must match ALIAS_SKELETON_SQL below, which the database uses."""
    return _SEPARATORS.sub("", unicodedata.normalize("NFC", alias)).lower()


# The same transformation in SQL (lower() and replace() exist in PostgreSQL
# and SQLite); migration 010 indexes it.
ALIAS_SKELETON_SQL = "lower(replace(replace(replace(replace(anonymous_name, '_', ''), '.', ''), '-', ''), ' ', ''))"


def check_alias(value: str) -> str:
    """The cleaned alias, or ValueError with a message for the person."""
    alias = unicodedata.normalize("NFC", value or "").strip()
    alias = re.sub(r" {2,}", " ", alias)
    if not ALIAS_MIN <= len(alias) <= ALIAS_MAX:
        raise ValueError(f"An alias is {ALIAS_MIN} to {ALIAS_MAX} characters.")
    scripts = {_script_of(ch) for ch in _SEPARATORS.sub("", alias)}
    if not _WORDS.match(alias) or None in scripts:
        raise ValueError("Use letters, numbers and . _ - or single spaces between words.")
    if len(scripts - {"digit"}) > 1:
        raise ValueError("Write the alias in one script: English letters or one Indian script, not mixed.")
    words = {token.lower() for token in _tokens(alias)}
    compact = alias_skeleton(alias)
    if words & RESERVED_WORDS or any(word in compact for word in RESERVED_INSIDE):
        raise ValueError("That alias looks like Sheheri staff. Choose another one.")
    return alias
