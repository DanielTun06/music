"""Detect Zawgyi-encoded Burmese text and convert it to real Unicode.

Lots of Burmese lyrics online are still typed in Zawgyi, an old font hack that
reuses Myanmar code points for different letters and stores some marks in
visual order (ေ and ြ before the consonant). Shown in a proper Unicode font
like Myanmar Text it looks broken (e.g. "အတိတ္ေတြက" instead of "အတိတ်တွေက"),
so lyrics are converted before they're drawn.
"""

import re

# Zawgyi code point -> Unicode replacement (applied all at once, not in sequence)
_KINZI = ""  # placeholder: kinzi is typed after the consonant in Zawgyi, before it in Unicode

_MAP = {
    "္": "်",          # asat
    "်": "ျ",          # medial ya
    "ျ": "ြ",          # medial ra
    "ြ": "ွ",          # medial wa
    "ွ": "ှ",          # medial ha
    "ဳ": "ု",          # long-leg u
    "ဴ": "ူ",          # long-leg uu
    "ၚ": "ါ်",
    "ၠ": "္က",
    "ၡ": "္ခ",
    "ၢ": "္ဂ",
    "ၣ": "္ဃ",
    "ၤ": _KINZI,
    "ၥ": "္စ",
    "ၦ": "္ဆ",
    "ၧ": "္ဆ",
    "ၨ": "္ဆ",
    "ၩ": "္ဇ",
    "ၪ": "ဉ",
    "ၫ": "ည",
    "ၬ": "္ဋ",
    "ၭ": "္ဌ",
    "ၮ": "ဍ္ဍ",
    "ၯ": "ဍ္ဎ",
    "ၰ": "္ဏ",
    "ၱ": "္တ",
    "ၲ": "္တ",
    "ၳ": "္ထ",
    "ၴ": "္ထ",
    "ၵ": "္ဒ",
    "ၶ": "္ဓ",
    "ၷ": "္န",
    "ၸ": "္ပ",
    "ၹ": "္ဖ",
    "ၺ": "္ဗ",
    "ၻ": "္ဘ",
    "ၼ": "္မ",
    "ၽ": "ျ",
    "ၾ": "ြ",
    "ၿ": "ြ",
    "ႀ": "ြ",
    "ႁ": "ြ",
    "ႂ": "ြ",
    "ႃ": "ြ",
    "ႄ": "ြ",
    "ႅ": "္လ",
    "ႆ": "ဿ",
    "ႇ": "ှ",
    "ႈ": "ှု",
    "ႉ": "ှူ",
    "ႊ": "ွှ",
    "ႋ": _KINZI + "ိ",
    "ႌ": _KINZI + "ီ",
    "ႍ": _KINZI + "ံ",
    "ႎ": "ိံ",
    "ႏ": "န",
    "႐": "ရ",
    "႑": "ဏ္ဍ",
    "႒": "ဋ္ဌ",
    "႓": "္ဘ",
    "႔": "့",
    "႕": "့",
    "႖": "္တွ",
    "႗": "ဋ္ဋ",
}
_TABLE = str.maketrans(_MAP)

# Things Unicode Burmese never contains but Zawgyi text is full of:
# ေ/ြ at the start of a word, and Zawgyi's private stacked/variant letters.
_ZAWGYI_SIGNS = re.compile(r"(?:^|[\s(\"'])[ေျ]|[ၠ-႗]|္(?=$|[\s့း])")

_BASE = "[က-ဪဿ၌-၏]"
_PRE = "[ေြ]"
# One syllable in (mapped) Zawgyi order: pre-base ေ/ြ, the base, then its marks
_SYLLABLE = re.compile(
    rf"({_PRE}*)({_BASE})((?:္[က-အ]|[ါ-ူဲ-ျွှ{_KINZI}])*)"
    # (ေ and ြ are left out of the marks: in Zawgyi they belong to the *next* syllable)
)

# Unicode storage order for the marks after the base (UTN #11)
_RANK = {
    "ျ": 1, "ြ": 2, "ွ": 3, "ှ": 4,
    "ေ": 5,
    "ိ": 6, "ီ": 6, "ဲ": 6,
    "ု": 7, "ူ": 7,
    "ါ": 8, "ာ": 8,
    "ံ": 9, "့": 10, "်": 11, "း": 12,
}


def looks_zawgyi(text):
    return len(_ZAWGYI_SIGNS.findall(text)) >= 2


def _fix_digits(text):
    # Zawgyi typists use ၀ (zero) for ဝ (wa) and ၇ (seven) for ရ (ra)
    def swap(m):
        ch = m.group(0)
        return "ဝ" if ch == "၀" else "ရ"

    letter = "[က-ဿၠ-႗]"
    return re.sub(rf"(?<={letter})[၀၇]|[၀၇](?={letter})", swap, text)


def _reorder(m):
    pre, base, marks = m.group(1), m.group(2), m.group(3)

    kinzi = _KINZI in marks
    marks = marks.replace(_KINZI, "")

    stacks = re.findall("္[က-အ]", marks)
    rest = re.sub("္[က-အ]", "", marks) + pre

    seen = set()
    ordered = []
    for ch in sorted(rest, key=lambda c: _RANK.get(c, 50)):
        if ch in seen:  # typing mistakes like a doubled ု
            continue
        seen.add(ch)
        ordered.append(ch)

    out = base + "".join(stacks) + "".join(ordered)
    if kinzi:
        out = "င်္" + out
    return out


def zawgyi_to_unicode(text):
    text = _fix_digits(text).translate(_TABLE)
    text = text.replace("ဦ", "ဦ")
    text = re.sub("ဥ(?=[်ာ])", "ဉ", text)
    text = _SYLLABLE.sub(_reorder, text)
    return text.replace(_KINZI, "င်္")


def fix_lyrics(lyric_lines):
    """Convert a whole song's (timestamp, text) lines if the song is in Zawgyi.
    Decided per song, since short lines alone often have nothing telltale."""
    if not lyric_lines:
        return lyric_lines
    all_text = "\n".join(text for _, text in lyric_lines)
    if not looks_zawgyi(all_text):
        return lyric_lines
    return [(t, zawgyi_to_unicode(text)) for t, text in lyric_lines]
