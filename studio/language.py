"""Which language a narration line is in: Amharic or English (FAILURES.md F-32).

Amharic is written in Ge'ez script (ፊደል), which has its own Unicode blocks, so the
line itself says which language it is; no menu for a visitor to get wrong. Words are
counted, not letters: one Ge'ez letter is a whole syllable, so letter counts would
under-count Amharic. The voice is told the language only to pronounce the words
correctly; it never translates them.

Known limits: Tigrinya uses the same script and is read as Amharic; Afaan Oromo and
other languages in Latin letters are read as English.
"""
from __future__ import annotations

_GEEZ = ((0x1200, 0x139F), (0x2D80, 0x2DDF), (0xAB00, 0xAB2F))
_LATIN = ((0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F))

NO_WORDS = "Write a few words for the voice to say."
OTHER_SCRIPT = "Write the line in Amharic or English: the voice reads only those two."


def _in(ch: str, ranges) -> bool:
    return any(lo <= ord(ch) <= hi for lo, hi in ranges)


def word_counts(text: str) -> dict[str, int]:
    """How many words are Amharic, English or something else, by their letters.
    Punctuation, digits and emoji are not letters, so a word made only of them is skipped."""
    counts = {"am": 0, "en": 0, "other": 0}
    for word in text.split():
        letters = [c for c in word if c.isalpha()]
        if not letters:
            continue
        geez = sum(_in(c, _GEEZ) for c in letters)
        latin = sum(_in(c, _LATIN) for c in letters)
        if geez and geez >= latin:
            counts["am"] += 1
        elif latin > len(letters) - latin - geez:
            counts["en"] += 1
        else:
            counts["other"] += 1
    return counts


def detect_language(text: str) -> str:
    """'am' if at least as many words are Amharic as English (the site's own language
    wins a tie), otherwise 'en'."""
    c = word_counts(text)
    return "am" if c["am"] and c["am"] >= c["en"] else "en"


def line_problem(text: str) -> str | None:
    """Why the voice couldn't read this line, or None. Checked BEFORE any model call,
    so a visitor never spends a picture call on a line that can't be spoken."""
    c = word_counts(text)
    if not any(c.values()):
        return NO_WORDS
    if c["other"] > c["am"] + c["en"]:
        return OTHER_SCRIPT
    return None
