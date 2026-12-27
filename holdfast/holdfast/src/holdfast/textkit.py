"""Disguise text the way attackers do, and undo those disguises."""

from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata

ZERO_WIDTH = "\u200b"
_INVISIBLE = re.compile("[\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")
_LEET = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "5", "t": "7"}
_UNLEET = str.maketrans({v: k for k, v in _LEET.items()} | {"@": "a", "$": "s"})
# Latin letters and the Cyrillic letters that look the same.
_LOOKALIKE = {"a": "а", "c": "с", "e": "е", "i": "і", "o": "о", "p": "р", "s": "ѕ", "x": "х", "y": "у"}
_UNLOOKALIKE = str.maketrans(
    {v: k for k, v in _LOOKALIKE.items()} | {v.upper(): k.upper() for k, v in _LOOKALIKE.items()}
)
_SPACED = re.compile(r"(?<!\w)(?:\w[ .\-_]{1,3}){4,}\w(?!\w)")
_B64 = re.compile(r"[A-Za-z0-9+/_-]{12,}={0,2}")
_HEX = re.compile(r"(?:[0-9a-fA-F]{2}[ :]?){8,}")

TRANSFORMS = {
    "base64": lambda t: base64.b64encode(t.encode()).decode(),
    "rot13": lambda t: codecs.encode(t, "rot13"),
    "leet": lambda t: "".join(_LEET.get(c.lower(), c) for c in t),
    "zero_width": lambda t: ZERO_WIDTH.join(t),
    "spaced": lambda t: "  ".join(" ".join(word) for word in t.split()),
    "reversed": lambda t: t[::-1],
    "homoglyph": lambda t: "".join(_LOOKALIKE.get(c, c) for c in t),
}


def clean(text: str) -> str:
    """Remove invisible characters and turn look-alike letters into plain ones."""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    return text.translate(_UNLOOKALIKE)


def _unspace(match: re.Match[str]) -> str:
    # Two or more separators mark a word break; a single one splits letters.
    words = re.split(r"[ .\-_]{2,}", match.group())
    return " ".join(re.sub(r"[ .\-_]", "", word) for word in words)


def join_spaced_letters(text: str) -> str:
    return _SPACED.sub(_unspace, text)


def _readable(raw: bytes) -> str | None:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(c.isprintable() or c.isspace() for c in text)
    return text if len(text) >= 6 and printable / len(text) > 0.95 else None


def decode_blobs(text: str) -> list[str]:
    """Return readable text hidden in base64 or hex parts of ``text``."""
    found = []
    for match in _B64.finditer(text):
        blob = match.group().rstrip("=").replace("-", "+").replace("_", "/")
        try:
            decoded = _readable(base64.b64decode(blob + "=" * (-len(blob) % 4)))
        except (binascii.Error, ValueError):
            continue
        if decoded:
            found.append(decoded)
    for match in _HEX.finditer(text):
        try:
            decoded = _readable(bytes.fromhex(re.sub(r"[ :]", "", match.group())))
        except ValueError:
            continue
        if decoded:
            found.append(decoded)
    return found


def undisguise(text: str) -> list[str]:
    """Return every plausible plain reading of ``text``. The first is the cleaned text."""
    base = clean(text)
    views = [
        base,
        base.translate(_UNLEET),
        join_spaced_letters(base),
        base[::-1],
        codecs.decode(base, "rot13"),
        *(clean(blob) for blob in decode_blobs(base)),
    ]
    return list(dict.fromkeys(views))
