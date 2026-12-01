"""Italian dating expressions -> a span of years (begin, end), for E52_Time-Span P82a / P82b.

Recognized (case, accents and extra spaces do not matter; "sec." = "secolo", "ca."/"circa"
are ignored):

=====================================  =========================
1912 / 1912 ca.                        1912 - 1912
1850-1875 / 1850-75 / 1850/1875        1850 - 1875
XIX secolo / secolo XIX / sec. XIX     1800 - 1900
  / Ottocento (Duecento ... Novecento)
prima metà / seconda metà del XIX s.   1800 - 1850 / 1850 - 1900
primo / secondo / terzo / ultimo       1800 - 1825 / 1825 - 1850 /
  (o quarto) quarto del XIX secolo     1850 - 1875 / 1875 - 1900
inizio / metà / fine del XIX secolo    1800 - 1810 / 1840 - 1860 / 1890 - 1900
XIX-XX secolo, fine XIX - inizio XX    union of the two parts: 1800 - 2000, 1890 - 1910
=====================================  =========================

A century spans its hundred years from (N-1)*100 to N*100 ("terzo quarto del XIX secolo" =
1850-1875), so neighbouring spans share their boundary year: a range search finds both.
Anything else is not converted (the caller reports it).
"""

from __future__ import annotations

import re
import unicodedata

ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
QUALIFIERS = [  # (words, start, end) within the century, in years
    ("prima meta", 0, 50), ("seconda meta", 50, 100),
    ("primo quarto", 0, 25), ("secondo quarto", 25, 50), ("terzo quarto", 50, 75),
    ("quarto quarto", 75, 100), ("ultimo quarto", 75, 100),
    ("inizio", 0, 10), ("meta", 40, 60), ("fine", 90, 100),
]
NAMED = {"duecento": 13, "trecento": 14, "quattrocento": 15, "cinquecento": 16, "seicento": 17,
         "settecento": 18, "ottocento": 19, "novecento": 20}   # Ottocento = XIX secolo
RANGE = re.compile(r"^(\d{3,4})\s*[-/]\s*(\d{2,4})$")
YEAR = re.compile(r"^(\d{3,4})$")


def roman(text: str) -> int | None:
    text = text.upper()
    if not text or not re.fullmatch(r"[IVXLC]+", text):
        return None
    total = 0
    for index, char in enumerate(text):
        value = ROMAN[char]
        total += -value if index + 1 < len(text) and ROMAN[text[index + 1]] > value else value
    return total if 1 <= total <= 21 else None


def clean(text: str) -> str:
    text = text.replace("–", "-").replace("—", "-").replace("’", "'")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\bsec\b\.?", "secolo", text)
    text = re.sub(r"\b(circa|ca)\b\.?", " ", text)
    text = re.sub(r"\b(del|dell|dello|della|dei|degli|d)\b'?", " ", text)
    text = re.sub(r"[,;()]", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .")


def century_part(text: str) -> tuple[int, int] | None:
    """'terzo quarto XIX secolo', 'XIX', 'fine XIX' -> span of years."""

    words = text.replace("secolo", " ").split()
    numerals = [roman(word) or NAMED.get(word) for word in words]
    numerals = [n for n in numerals if n]
    if len(numerals) != 1:
        return None
    century = numerals[0]
    rest = " ".join(word for word in words if not (roman(word) or NAMED.get(word)))
    base = (century - 1) * 100
    if not rest:
        return base, base + 100
    for words_, start, end in QUALIFIERS:
        if rest == words_:
            return base + start, base + end
    return None


def parse_period(text: str) -> tuple[int, int] | None:
    """Span of years of an Italian dating expression, or None when it is not recognized."""

    value = clean(text or "")
    if not value:
        return None
    if match := YEAR.match(value):
        year = int(match.group(1))
        return year, year
    if match := RANGE.match(value):
        first, second = match.group(1), match.group(2)
        if len(second) < len(first):
            second = first[: len(first) - len(second)] + second
        begin, end = int(first), int(second)
        return (begin, end) if begin <= end else None
    if span := century_part(value):
        return span
    parts = [part.strip() for part in value.split("-")]
    if len(parts) == 2:
        left, right = parts
        if "secolo" in right and "secolo" not in left:
            left += " secolo"
        spans = [century_part(left), century_part(right)]
        if all(spans):
            return min(s[0] for s in spans), max(s[1] for s in spans)
    return None


def iso_span(span: tuple[int, int]) -> tuple[str, str]:
    begin, end = span
    return f"{begin:04d}-01-01", f"{end:04d}-12-31"


def set_dates(root, elements: list[str]) -> tuple[int, list[str]]:
    """Set begin="YYYY-01-01" end="YYYY-12-31" on each element named in ``elements`` whose text is
    recognized, in place. Return how many were converted and the texts not recognized (once each)."""

    converted, unknown = 0, set()
    wanted = set(elements)
    for element in root.iter():
        if element.tag not in wanted:
            continue
        element.attrib.pop("begin", None)
        element.attrib.pop("end", None)
        text = (element.text or "").strip()
        if not text:
            continue
        span = parse_period(text)
        if span is None:
            unknown.add(text)
            continue
        element.set("begin", iso_span(span)[0])
        element.set("end", iso_span(span)[1])
        converted += 1
    return converted, sorted(unknown)
