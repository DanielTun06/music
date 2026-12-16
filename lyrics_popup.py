import bisect
import colorsys
import ctypes
import html
import io
import json
import math
import os
import random
import re
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pygame
import requests
import syncedlyrics
import yt_dlp

import mood as song_mood
import spotify_client
import zawgyi

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes.wintypes

# -------------------------------------------------
# SETTINGS
# -------------------------------------------------
# Placeholder size — replaced with the actual screen resolution at startup (see run_popup)
WIDTH, HEIGHT = 900, 600
FPS = 120

# How many seconds before a line's timestamp it's allowed to start easing into view
PREROLL_SEC = 2.0

# How long each card's own slide+fade animation takes, independent of the gap to the
# next line — a new card spawns the instant its line's timestamp arrives regardless
# of whether earlier cards are still on screen, so pacing follows the song directly
# and multiple cards can be visible at once during fast-paced lyrics
CARD_ANIMATION_DURATION = 4.5

# Cap on how many cards can be alive at once — the oldest is retired early if a new
# line would push past this, but eased into a quick finish rather than cut instantly
MAX_ACTIVE_CARDS = 2
RETIRE_FADE_SEC = 0.4

# Top band of the screen (as a fraction of height) where the card fades out as it arrives
CARD_FADE_ZONE_FRAC = 0.16

# Typewriter reveal speed for the card text (milliseconds per character)
TYPE_MS_PER_CHAR = 45

# Card look — "frosted glass": a smoked, translucent panel tinted by the album
# art's accent color, with a hairline edge and a soft shadow underneath
CARD_GLASS_BASE = (16, 16, 24)       # dark smoked-glass base the accent is mixed into
CARD_GLASS_ALPHA = 200               # panel opacity (0-255): see-through but readable
CARD_TINT_FRESH = 0.45               # how much accent color a new card carries
CARD_TINT_AGED = 0.06                # ...and what it settles to as it ages
CARD_EDGE_COLOR = (255, 255, 255)
CARD_EDGE_ALPHA = 70                 # hairline border opacity
CARD_TEXT_COLOR = (248, 248, 252)
CARD_TEXT_AGED_COLOR = (190, 190, 200)
CARD_TEXT_GLOW = (0, 0, 0)           # kept for LyricCard's text_glow arg (cards now use a drop shadow)
CARD_CORNER_RADIUS = 26
CARD_MAX_TEXT_WIDTH = 300
CARD_MIN_WIDTH = 340
CARD_MIN_HEIGHT = 200

# Fraction of a card's lifetime over which its tint fades from fresh to aged
CARD_AGE_START_FRAC = 0.15
CARD_AGE_END_FRAC = 0.65

# How much UP/DOWN nudges the sync offset per press, in seconds
OFFSET_STEP = 0.1

HERE = os.path.dirname(os.path.abspath(__file__))
OFFSET_FILE = os.path.join(HERE, ".lyrics_offset.json")

# -------------------------------------------------
# COLORS
# -------------------------------------------------
PANEL = (36, 36, 49)
BORDER = (141, 38, 58)

WHITE = (240, 240, 245)
DIM = (170, 170, 185)
DEFAULT_ACCENT = (150, 130, 255)  # soft violet, used when there's no album art
RED = (255, 51, 77)
DARK_RED = (128, 26, 38)

SNOW_COLOR = (247, 252, 255)
LEAF_COLORS = [(214, 138, 96), (226, 170, 110), (190, 120, 100), (232, 196, 140)]
NOTE_COLORS = [(255, 0, 30), (255, 40, 60)]
NOTE_GLYPHS = ["♪", "♫"]

WEATHER_MODES = ["mood", "notes", "snow", "leaves", "off"]  # "mood" = whatever suits the song


# -------------------------------------------------
# MOOD STYLES
# -------------------------------------------------
# One look per mood (see mood.py for how a song's mood is guessed). The colours
# still come from the cover; `tint` only leans them toward the mood.
#   font / italic / bold / size   lettering for Latin + Cyrillic; other scripts keep
#                                 their own font (bold applies where one exists)
#   chinese                       lettering for Chinese, best first; several of these only
#                                 have simplified characters (see MultiScriptFont.fit_chinese)
#   type_ms                       typing speed, ms per letter
#   tilt / sway                   how crooked a card sits and how much it floats
#   text                          how the words are drawn: shadow, glow or glitch
#   pulse                         (beats per second, strength) of the glow's throb
CALM_STYLE = {
    "font": None, "chinese": [], "italic": False, "bold": False, "size": 28,
    "tint": None, "tint_amount": 0.0, "saturation": 1.0,
    "radius": CARD_CORNER_RADIUS, "glass_alpha": CARD_GLASS_ALPHA,
    "type_ms": TYPE_MS_PER_CHAR, "tilt": 1.0, "sway": 1.0,
    "text": "shadow", "pulse": None, "particles": "notes", "spawn": 0.15,
}
MOOD_STYLES = {
    "calm": CALM_STYLE,
    "romantic": {
        **CALM_STYLE, "font": "Segoe Script", "chinese": ["STXingkai", "FZShuTi", "STKaiti"], "bold": True, "size": 26,
        "tint": (255, 120, 165), "tint_amount": 0.22,
        "radius": 44, "type_ms": 60, "tilt": 0.5, "sway": 1.4,
        "text": "glow", "pulse": (1.1, 0.35), "particles": "hearts", "spawn": 0.07,
    },
    "chaotic": {
        **CALM_STYLE, "font": "Bahnschrift", "bold": True, "size": 31,
        "saturation": 1.5, "radius": 3, "glass_alpha": 215,
        "type_ms": 18, "tilt": 1.9, "sway": 1.6,
        "text": "glitch", "pulse": (2.1, 0.30), "particles": "shards", "spawn": 0.40,
    },
    "moody": {
        **CALM_STYLE, "font": "Georgia", "chinese": ["STKaiti", "STFangsong"], "italic": True, "size": 27,
        "tint": (84, 118, 185), "tint_amount": 0.30, "saturation": 0.75,
        "radius": 14, "glass_alpha": 175, "type_ms": 75, "tilt": 0.25, "sway": 0.6,
        "particles": "rain", "spawn": 0.75,
    },
    "hype": {
        **CALM_STYLE, "font": "Segoe UI Black", "italic": True, "bold": True, "size": 30,
        "saturation": 1.25, "radius": 10, "glass_alpha": 220,
        "type_ms": 26, "tilt": 0.8, "sway": 0.8,
        "pulse": (1.6, 0.35), "particles": "embers", "spawn": 0.30,
    },
    "happy": {
        **CALM_STYLE, "font": "Segoe Print", "chinese": ["STHupo", "YouYuan"], "bold": True, "size": 26,
        "tint": (255, 205, 90), "tint_amount": 0.20, "saturation": 1.2,
        "radius": 36, "type_ms": 38, "tilt": 1.1, "sway": 2.2,
        "particles": "confetti", "spawn": 0.16,
    },
}


# Several versions of each mood, so two songs with the same mood still look different.
# The popup works through them in turn. Each one replaces parts of the mood's style.
MOOD_VARIANTS = {
    "calm": [
        {},
        {"particles": "stars", "spawn": 0.10, "chinese": ["YouYuan"], "radius": 40},
        {"particles": "bubbles", "spawn": 0.08, "chinese": ["STXihei"], "radius": 18},
    ],
    "romantic": [
        {},
        {"particles": "petals", "spawn": 0.13, "chinese": ["STXinwei", "STKaiti"], "font": "Gabriola",
         "size": 36, "radius": 26},
        {"particles": "stars", "spawn": 0.12, "chinese": ["FZShuTi", "STKaiti"], "font": "Segoe Print"},
    ],
    "chaotic": [
        {},
        {"particles": "embers", "font": "Consolas", "size": 28, "radius": 0},
        {"particles": "shards", "spawn": 0.55, "font": "Impact", "radius": 22},
    ],
    "moody": [
        {},
        {"particles": "snow", "spawn": 0.22, "chinese": ["STFangsong"], "font": "Palatino Linotype", "radius": 30},
        {"particles": "petals", "spawn": 0.07, "chinese": ["STZhongsong"], "font": "Cambria", "radius": 4},
    ],
    "hype": [
        {},
        {"particles": "shards", "spawn": 0.22, "chinese": ["LiSu", "STLiti"], "font": "Impact", "radius": 2},
        {"particles": "stars", "spawn": 0.20, "chinese": ["STHupo"], "radius": 26},
    ],
    "happy": [
        {},
        {"particles": "bubbles", "spawn": 0.14, "chinese": ["YouYuan"], "radius": 50},
        {"particles": "petals", "spawn": 0.16, "chinese": ["FZYaoTi", "YouYuan"], "font": "Ink Free", "size": 30},
    ],
}


def build_style(mood, variant=0, energy=0.5):
    """The finished look for one song. `energy` (0..1, measured from its sound)
    makes a livelier song type, move and throw off particles faster."""
    style = {**MOOD_STYLES[mood], "mood": mood}
    style.update(MOOD_VARIANTS[mood][variant % len(MOOD_VARIANTS[mood])])
    lively = 0.6 + 0.8 * energy  # 0.6x for a ballad ... 1.4x for a club track
    style["type_ms"] = style["type_ms"] / lively
    style["sway"] = style["sway"] * lively
    style["tilt"] = style["tilt"] * lively
    style["spawn"] = style["spawn"] * lively
    if style["pulse"]:
        style["pulse"] = (style["pulse"][0] * lively, style["pulse"][1])
    return style


def load_offset():
    if not os.path.exists(OFFSET_FILE):
        return 0.0
    try:
        with open(OFFSET_FILE) as f:
            return json.load(f).get("offset_sec", 0.0)
    except Exception:
        return 0.0


def save_offset(offset_sec):
    try:
        with open(OFFSET_FILE, "w") as f:
            json.dump({"offset_sec": offset_sec}, f)
    except Exception:
        pass


# -------------------------------------------------
# SPOTIFY METADATA (no API key needed for this part)
# -------------------------------------------------
def resolve_spotify_track(url):
    """Pull track title, artist, and cover art URL from a Spotify track link."""
    match = re.search(r"track/([a-zA-Z0-9]+)", url)
    if not match:
        raise ValueError("That doesn't look like a Spotify track link.")
    track_id = match.group(1)
    

    page_url = f"https://open.spotify.com/track/{track_id}"
    resp = requests.get(page_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    resp.raise_for_status()
    page_html = resp.text

    title_match = re.search(r'property="og:title" content="([^"]+)"', page_html)
    desc_match = re.search(r'property="og:description" content="([^"]+)"', page_html)
    image_match = re.search(r'property="og:image" content="([^"]+)"', page_html)

    if not title_match:
        raise ValueError("Couldn't read track info from that link.")

    title = html.unescape(title_match.group(1))
    artist = html.unescape(desc_match.group(1).split(" · ")[0]) if desc_match else ""
    art_url = image_match.group(1) if image_match else None

    return title, artist, track_id, art_url


def download_album_art(art_url):
    if not art_url:
        return None
    try:
        resp = requests.get(art_url, timeout=10)
        resp.raise_for_status()
        return pygame.image.load(io.BytesIO(resp.content)).convert()
    except Exception:
        return None


# -------------------------------------------------
# LYRICS (LRC parsing)
# -------------------------------------------------
LRC_TIME_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


# Tried in this order, one provider at a time — syncedlyrics.search() always
# tries its own internal list Musixmatch-first regardless of what order we
# pass in `providers`, and Musixmatch's free-tier match is sometimes for the
# wrong version of a track (e.g. an extended/looped edit), giving a
# technically-synced but badly mistimed result. Querying providers ourselves,
# in this order, lets Lrclib/NetEase's usually-correct timing win first.
SYNCED_LYRICS_PROVIDERS = ["Lrclib", "NetEase", "Musixmatch", "Genius", "Megalobiz"]


def _parse_lrc(lrc):
    lines = []
    for raw_line in lrc.splitlines():
        times = LRC_TIME_RE.findall(raw_line)
        if not times:
            continue

        text = LRC_TIME_RE.sub("", raw_line).strip()

        for minutes, seconds in times:
            timestamp = int(minutes) * 60 + float(seconds)
            lines.append((timestamp, text))

    lines.sort(key=lambda pair: pair[0])
    return lines


def _looks_degenerate(lines):
    """Flags an LRC that is mostly a handful of lines looping over a long
    span — a sign the match is for the wrong edit/version of the track
    rather than genuine repeated lyrics (verse/chorus repetition is normal,
    but this ratio of unique-to-total is not)."""
    non_blank = [text for _, text in lines if text]
    if len(non_blank) < 10:
        return False
    unique_ratio = len(set(non_blank)) / len(non_blank)
    return unique_ratio < 0.4


def fetch_synced_lyrics(title, artist):
    query = f"{title} {artist}".strip()
    fallback_lines = None

    for provider in SYNCED_LYRICS_PROVIDERS:
        try:
            lrc = syncedlyrics.search(query, providers=[provider], synced_only=True)
        except Exception:
            continue

        if not lrc:
            continue

        lines = _parse_lrc(lrc)
        if not lines:
            continue

        if not _looks_degenerate(lines):
            return lines

        if fallback_lines is None:
            fallback_lines = lines

    return fallback_lines


def _pick_caption_track(video_info):
    """Prefer a manually-uploaded caption track in any language over
    auto-generated ones — a human-uploaded track is almost always the real
    lyric transcript, while auto captions are just speech-to-text noise for
    songs. Only fall back to auto-generated English captions if no manual
    track exists at all. Requests json3 since it's the simplest to parse."""
    manual = video_info.get("subtitles") or {}
    for lang, formats in manual.items():
        for fmt in formats:
            if fmt.get("ext") == "json3":
                return fmt.get("url")

    auto = video_info.get("automatic_captions") or {}
    for lang in ("en", "en-US", "en-GB", "a.en"):
        for fmt in auto.get(lang, []):
            if fmt.get("ext") == "json3":
                return fmt.get("url")
    return None


def fetch_youtube_lyrics(title, artist):
    """Last-resort fallback: find a YouTube lyric video for the track and pull
    its captions as synced lyrics. Caption quality/timing varies a lot more
    than Spotify or LRC sources, but it's better than nothing."""
    query = f"{title} {artist} lyrics".strip()
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query}", download=False)
    except Exception:
        return None

    entries = info.get("entries") if info else None
    video = entries[0] if entries else info
    if not video:
        return None

    caption_url = _pick_caption_track(video)
    if not caption_url:
        return None

    try:
        resp = requests.get(caption_url, timeout=10)
        resp.raise_for_status()
        events = resp.json().get("events", [])
    except Exception:
        return None

    lines = []
    for event in events:
        segs = event.get("segs")
        if not segs:
            continue
        text = "".join(seg.get("utf8", "") for seg in segs).replace("\n", " ").strip()
        if not text:
            continue
        lines.append((event.get("tStartMs", 0) / 1000, text))

    lines.sort(key=lambda pair: pair[0])
    return lines or None


def get_lyrics(title, artist, track_id):
    """Find the song's synced lyrics, converting Zawgyi-typed Burmese to real
    Unicode so it renders properly."""
    return zawgyi.fix_lyrics(_find_lyrics(title, artist, track_id))


def _find_lyrics(title, artist, track_id):
    """Prefer Spotify's own lyrics for this track; fall back to a
    title/artist lyric search when they're unavailable (no Premium account,
    no sp_dc cookie set up, no lyrics for this track, etc.), and finally to
    a YouTube lyric video's captions if even that search comes up empty."""
    print("Fetching lyrics from Spotify...")
    try:
        lyric_lines = spotify_client.get_spotify_lyrics(track_id)
    except Exception as exc:
        print(f"Couldn't get Spotify's own lyrics ({exc}); falling back to lyric search...")
        lyric_lines = None

    if lyric_lines:
        return lyric_lines

    print("Searching for synced lyrics...")
    lyric_lines = fetch_synced_lyrics(title, artist)
    if lyric_lines:
        return lyric_lines

    print("Searching YouTube for lyrics...")
    return fetch_youtube_lyrics(title, artist)


# -------------------------------------------------
# SPOTIFY PLAYBACK CONTROL
# -------------------------------------------------
def pick_device(token, wait_seconds=30):
    """Return an active (or first available) device id, waiting for the
    user to open Spotify somewhere if nothing is currently available."""
    waited = 0
    printed_prompt = False

    while waited <= wait_seconds:
        devices = spotify_client.list_devices(token)

        if devices:
            active = next((d for d in devices if d.get("is_active")), None)
            chosen = active or devices[0]
            return chosen["id"]

        if not printed_prompt:
            print("No Spotify device found. Open Spotify on your phone or computer...")
            printed_prompt = True

        time.sleep(3)
        waited += 3

    return None


def _fire_and_forget(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


class TrackLoader:
    """Fetches lyrics + album art for a track on a background thread, so the
    popup keeps animating while a new song's lyrics are being looked up."""

    def __init__(self):
        self._lock = threading.Lock()
        self._result = None  # (track, lyric_lines, art_bytes, mood, energy) once a load finishes
        self.loading_id = None

    def load(self, track):
        self.loading_id = track["id"]
        threading.Thread(target=self._work, args=(track,), daemon=True).start()

    def _work(self, track):
        # Genre and sound are looked up alongside the lyrics, so they barely add any wait
        pool = ThreadPoolExecutor(1)
        about = pool.submit(song_mood.look_up, track["title"], track["artist"], track.get("isrc"))
        pool.shutdown(wait=False)
        try:
            lyric_lines = get_lyrics(track["title"], track["artist"], track["id"])
        except Exception:
            lyric_lines = None
        art_bytes = None
        if track.get("art_url"):
            try:
                resp = requests.get(track["art_url"], timeout=10)
                resp.raise_for_status()
                art_bytes = resp.content
            except Exception:
                pass
        try:
            mood, energy = song_mood.detect_mood(track["title"], lyric_lines, *about.result(timeout=20))
        except Exception:
            mood, energy = "calm", 0.5
        with self._lock:
            # ignore results for a song that was already skipped past
            if track["id"] == self.loading_id:
                self._result = (track, lyric_lines or [], art_bytes, mood, energy)

    def take_result(self):
        with self._lock:
            result, self._result = self._result, None
            return result


# -------------------------------------------------
# VISUAL HELPERS
# -------------------------------------------------
def extract_accent_color(art_surface):
    """Average the art's color, then re-saturate it to a fixed, legible vividness."""
    if art_surface is None:
        return DEFAULT_ACCENT

    tiny = pygame.transform.smoothscale(art_surface, (8, 8))
    r_total = g_total = b_total = 0
    count = 0

    for x in range(8):
        for y in range(8):
            r, g, b, *_ = tiny.get_at((x, y))
            r_total += r
            g_total += g
            b_total += b
            count += 1

    avg_r, avg_g, avg_b = r_total / count / 255, g_total / count / 255, b_total / count / 255
    hue, _, _ = colorsys.rgb_to_hsv(avg_r, avg_g, avg_b)

    r, g, b = colorsys.hsv_to_rgb(hue, 0.55, 0.95)
    return (int(r * 255), int(g * 255), int(b * 255))


def _hsv_to_rgb255(h, sat, val):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, sat)), max(0.0, min(1.0, val)))
    return (int(r * 255), int(g * 255), int(b * 255))


DEFAULT_PALETTE = {
    "main": DEFAULT_ACCENT,
    "second": (110, 190, 255),
    "dark": (16, 16, 24),
}


def extract_palette(art_surface):
    """Find the cover's real colour theme: its most prominent vivid colour
    ("main"), a clearly different colour that also stands out ("second"), and
    a deep shade of the cover's overall tone for the glass ("dark")."""
    if art_surface is None:
        return dict(DEFAULT_PALETTE)

    small = pygame.transform.smoothscale(art_surface, (48, 48))
    rgb = pygame.surfarray.array3d(small).reshape(-1, 3).astype(np.float32) / 255.0

    mx = rgb.max(axis=1)
    mn = rgb.min(axis=1)
    val = mx
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    hues = np.array([colorsys.rgb_to_hsv(*px)[0] for px in rgb])

    # Overall tone of the cover → a very dark version of it for the glass panel
    avg_h, avg_s, _ = colorsys.rgb_to_hsv(*rgb.mean(axis=0))
    dark = _hsv_to_rgb255(avg_h, min(avg_s * 1.2, 0.6), 0.12)

    # Only pixels with some colour and some light count toward the theme
    colourful = (sat > 0.22) & (val > 0.18)
    if colourful.sum() < len(rgb) * 0.03:
        # Black-and-white / grey cover: keep it monochrome instead of inventing a colour
        light = float(np.percentile(val, 90))
        main = _hsv_to_rgb255(avg_h, 0.06, max(0.75, light))
        return {"main": main, "second": _hsv_to_rgb255(avg_h, 0.04, 0.55), "dark": (14, 14, 16)}

    # Bucket by hue, weighting each pixel by how vivid it is so a small bright
    # splash can beat a big dull background, but sheer coverage still matters
    bins = 24
    weight = (sat * val) ** 1.5
    idx = (hues * bins).astype(int) % bins
    scores = np.zeros(bins)
    np.add.at(scores, idx, np.where(colourful, weight, 0.0))

    def bin_colour(b):
        mask = colourful & (idx == b)
        w = weight[mask]
        # circular mean of hue inside the bin
        ang = hues[mask] * 2 * math.pi
        h = (math.atan2((np.sin(ang) * w).sum(), (np.cos(ang) * w).sum()) / (2 * math.pi)) % 1.0
        sv = (sat[mask] * w).sum() / w.sum()
        vv = (val[mask] * w).sum() / w.sum()
        # make it pop on a dark glass panel while keeping the cover's character
        return h, _hsv_to_rgb255(h, max(0.45, min(0.85, sv * 1.1)), max(0.85, vv))

    order = np.argsort(scores)[::-1]
    main_h, main = bin_colour(order[0])

    second = None
    for b in order[1:]:
        if scores[b] < scores[order[0]] * 0.08:
            break
        h, col = bin_colour(b)
        gap = min(abs(h - main_h), 1 - abs(h - main_h))
        if gap > 0.08:  # at least ~30 degrees of hue away
            second = col
            break
    if second is None:
        # one-colour cover: use a lighter, shifted shade of the main colour
        second = _hsv_to_rgb255(main_h + 0.06, 0.35, 1.0)

    return {"main": main, "second": second, "dark": dark}


def apply_mood_to_palette(palette, style):
    """Lean the cover's colours toward the song's mood (pinker, greyer, more vivid...)."""
    def shift(color):
        if style["tint"]:
            color = lerp_color(color, style["tint"], style["tint_amount"])
        h, sat, val = colorsys.rgb_to_hsv(*(c / 255 for c in color))
        return _hsv_to_rgb255(h, sat * style["saturation"], val)

    dark = palette["dark"]
    if style["tint"]:
        dark = lerp_color(dark, lerp_color((0, 0, 0), style["tint"], 0.16), style["tint_amount"])
    return {"main": shift(palette["main"]), "second": shift(palette["second"]), "dark": dark}


def lerp_palette(pal_a, pal_b, t):
    return {k: lerp_color(pal_a[k], pal_b[k], t) for k in pal_a}


def lerp_color(color_a, color_b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a + (b - a) * t) for a, b in zip(color_a, color_b))


GLOW_TEXT_OFFSETS = [(-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, -2), (-2, 2), (2, 2)]


def blit_glow_text(surface, font, text, pos, text_color, glow_color, glow_alpha=110):
    """Draw text with a soft glowing halo (cheap poor-man's blur via offset copies)
    behind the crisp main text, anchored at `pos` (midleft)."""
    glow_surf = font.render(text, True, glow_color)
    glow_surf.set_alpha(glow_alpha)
    for dx, dy in GLOW_TEXT_OFFSETS:
        surface.blit(glow_surf, glow_surf.get_rect(midleft=(pos[0] + dx, pos[1] + dy)))

    main_surf = font.render(text, True, text_color)
    main_rect = main_surf.get_rect(midleft=pos)
    surface.blit(main_surf, main_rect)
    return main_rect


SHADOW_TEXT_OFFSETS = [(0, 2), (1, 2), (-1, 2), (0, 3)]


def blit_shadow_text(surface, font, text, pos, text_color, shadow_alpha=70):
    """Draw text with a soft dark drop shadow underneath (a few faint offset copies)
    so it stays legible on the translucent glass, anchored at `pos` (midleft)."""
    shadow_surf = font.render(text, True, (0, 0, 0))
    shadow_surf.set_alpha(shadow_alpha)
    for dx, dy in SHADOW_TEXT_OFFSETS:
        surface.blit(shadow_surf, shadow_surf.get_rect(midleft=(pos[0] + dx, pos[1] + dy)))

    main_surf = font.render(text, True, text_color)
    main_rect = main_surf.get_rect(midleft=pos)
    surface.blit(main_surf, main_rect)
    return main_rect


def blit_glitch_text(surface, font, text, pos, text_color, color_a, color_b, split):
    """Text with its colours torn apart sideways, like a broken screen."""
    for color, dx in ((color_a, -split), (color_b, split)):
        ghost = font.render(text, True, color)
        ghost.set_alpha(190)
        surface.blit(ghost, ghost.get_rect(midleft=(pos[0] + dx, pos[1])))

    main_surf = font.render(text, True, text_color)
    main_rect = main_surf.get_rect(midleft=pos)
    surface.blit(main_surf, main_rect)
    return main_rect


def shift_random_slices(surface, rng, count=3, max_shift=14):
    """Knock a few horizontal strips of the surface sideways."""
    w, h = surface.get_size()
    for _ in range(count):
        strip = pygame.Rect(0, rng.randrange(0, max(1, h - 18)), w, rng.randint(5, 16))
        piece = surface.subsurface(strip).copy()
        surface.fill((0, 0, 0, 0), strip)
        surface.blit(piece, (rng.randint(-max_shift, max_shift), strip.y))


_heart_cache = {}


def heart_surface(size, color):
    """A filled heart about `size` px wide (drawn big, then shrunk so it's smooth)."""
    size = max(4, int(size))
    color = tuple(c // 8 * 8 for c in color)
    heart = _heart_cache.get((size, color))
    if heart is None:
        big = size * 4
        points = []
        for i in range(60):
            a = math.tau * i / 60
            x = 16 * math.sin(a) ** 3
            y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
            points.append((big / 2 + x * big / 34, big * 0.46 - y * big / 34))
        # start from the transparent version of the colour so the edge doesn't go dark
        surf = pygame.Surface((big, big), pygame.SRCALPHA)
        surf.fill((*color, 0))
        pygame.draw.polygon(surf, (*color, 255), points)
        heart = pygame.transform.smoothscale(surf, (size, size))
        if len(_heart_cache) > 200:
            _heart_cache.clear()
        _heart_cache[(size, color)] = heart
    return heart


def soft_blur(surface, factor=10):
    """Cheap smooth blur: shrink then re-enlarge with smoothscale. Works on
    per-pixel-alpha surfaces, so shadows fade out with no visible steps."""
    w, h = surface.get_size()
    small = pygame.transform.smoothscale(surface, (max(1, w // factor), max(1, h // factor)))
    small = pygame.transform.smoothscale(small, (max(1, w // (factor // 2)), max(1, h // (factor // 2))))
    return pygame.transform.smoothscale(small, (w, h))


_glow_cache = {}


def build_card_glow_surface(card_w, card_h, color, alpha_scale=1.0, radius=CARD_CORNER_RADIUS):
    """Build a soft, blurred drop shadow + faint accent bloom sized to an unrotated
    card_w x card_h box, as its own Surface — so the caller can rotate it together
    with the card to keep the glow aligned with its tilt."""
    pad = 48
    surf_w, surf_h = card_w + pad * 2, card_h + pad * 2

    # The blurred shape only depends on size + color, so cache it (blurring every
    # frame would be wasteful); the fade is applied per-frame via set_alpha below
    color = tuple(c // 12 * 12 for c in color)  # quantize so aging hits the cache
    key = (card_w, card_h, color, radius)
    base = _glow_cache.get(key)
    if base is None:
        base = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
        # accent bloom, slightly larger than the card
        pygame.draw.rect(
            base, (*color, 70), (pad - 10, pad - 10, card_w + 20, card_h + 20),
            border_radius=radius + 10,
        )
        # dark shadow, offset downward so the glass reads as floating
        pygame.draw.rect(
            base, (0, 0, 0, 95), (pad, pad + 12, card_w, card_h),
            border_radius=radius,
        )
        base = soft_blur(base, factor=12)
        if len(_glow_cache) > 64:
            _glow_cache.clear()
        _glow_cache[key] = base

    glow_surf = base.copy()
    glow_surf.set_alpha(int(255 * alpha_scale))
    return glow_surf


def smoothstep(t):
    """Ease-in-out curve (0 -> 1) so motion accelerates then decelerates instead of
    moving at constant speed."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


# -------------------------------------------------
# MULTI-SCRIPT TEXT RENDERING
# -------------------------------------------------
# Segoe UI (the card font) only has glyphs for Latin/Greek/Cyrillic, so lyrics
# in CJK, Hangul, Arabic, Myanmar, etc. would otherwise render as
# empty tofu boxes. Map Unicode blocks to Windows fonts that actually have
# those glyphs, and fall back to those on a per-character basis.
SCRIPT_FONT_NAMES = {
    "cjk": ["Microsoft YaHei", "Microsoft JhengHei", "SimSun", "MS Gothic"],
    "japanese_kana": ["Yu Gothic", "MS Gothic", "Meiryo"],
    "korean": ["Malgun Gothic", "Gulim", "Batang"],
    "arabic": ["Segoe UI", "Tahoma", "Arial"],
    "hebrew": ["Segoe UI", "Tahoma", "Arial"],
    "indic": ["Nirmala UI"],
    "myanmar": ["Myanmar Text", "Padauk", "Noto Sans Myanmar"],  # Unicode-encoded Myanmar; Zawgyi text needs separate conversion
    "armenian_georgian": ["Segoe UI"],
    # English, German, Dutch and other Latin-alphabet languages, plus Russian (Cyrillic)
    "default": ["Segoe UI Semibold", "Segoe UI", "Arial"],
}


def _char_script_key(ch):
    cp = ord(ch)
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF:
        return "cjk"
    if 0x3040 <= cp <= 0x30FF or 0xFF65 <= cp <= 0xFF9F:
        return "japanese_kana"
    if 0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF:
        return "cjk"  # full-width punctuation: ，。！？「」
    if 0xAC00 <= cp <= 0xD7A3 or 0x1100 <= cp <= 0x11FF:
        return "korean"
    if 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F:
        return "arabic"
    if 0x0590 <= cp <= 0x05FF:
        return "hebrew"
    if 0x0980 <= cp <= 0x0DFF:  # Bengali through Sinhala
        return "indic"
    if 0x1000 <= cp <= 0x109F or 0xA9E0 <= cp <= 0xA9FF or 0xAA60 <= cp <= 0xAA7F:
        return "myanmar"
    if 0x0530 <= cp <= 0x10FF:  # Armenian + Georgian
        return "armenian_georgian"
    return "default"


# Scripts whose letters change shape/position depending on their neighbours
# (Myanmar medials, ေ before the consonant, stacked consonants). SDL_ttf only does that "shaping" when told the script.
SCRIPT_SHAPING = {"myanmar": "Mymr"}

MYANMAR_VIRAMA = "\u1039"  # stacks the next consonant under this one (ကမ္ဘာ)
MYANMAR_ASAT = "\u103a"    # kills a consonant's vowel; that consonant ends the previous syllable


def _is_mark(ch):
    """Combining marks and invisible joiners never stand on their own."""
    return unicodedata.category(ch) in ("Mn", "Mc", "Me", "Cf")


def text_units(text):
    """Split text into the smallest pieces that can be shown or line-broken
    without tearing a letter from its vowel signs: one character + its marks
    for most scripts, and a whole syllable for Myanmar (so မြန် is one unit,
    not မ / ြ / န / ်)."""
    clusters = []
    for ch in text:
        if clusters and (_is_mark(ch) or clusters[-1].endswith(MYANMAR_VIRAMA)):
            clusters[-1] += ch
        else:
            clusters.append(ch)

    units = []
    for cluster in clusters:
        # a killed consonant (with asat) belongs to the syllable before it
        if units and MYANMAR_ASAT in cluster and _char_script_key(units[-1][0]) == "myanmar":
            units[-1] += cluster
        else:
            units.append(cluster)
    return units


class MultiScriptFont:
    """Drop-in replacement for a pygame Font that picks a fallback font per
    character based on Unicode script, so a single lyric line can mix Latin,
    CJK, Hangul, Arabic, Myanmar, etc. and still render correctly.
    Exposes the render()/size()/get_height() subset of the Font API that the
    rest of this file actually uses."""

    def __init__(self, size, bold=False, name=None, italic=False, chinese=()):
        """`name` is an optional decorative font for Latin/Cyrillic text. Any
        letter it doesn't have falls back to the plain default font."""
        self.size_px = size
        self.bold = bold
        self._fonts = {}
        self._has_glyph = {}
        self._styled = None
        path = pygame.font.match_font(name, bold=bold, italic=italic) if name else None
        if path:
            self._styled = pygame.font.Font(path, size)
            self._missing_box = self._pixels("\uffff")
        self._default = self._styled or self._get_font("default")

        self._chinese_fonts = []
        for chinese_name in chinese:
            path = pygame.font.match_font(chinese_name)
            if path:
                # brush/kai letters are drawn smaller than Latin ones, so scale them up
                self._chinese_fonts.append(pygame.font.Font(path, round(size * 1.15)))
        self._chinese = None
        self._chinese_has = set()

    def fit_chinese(self, text):
        """Pick the decorative Chinese font for a whole song: the first one that has
        every character in it, so a line never mixes two styles. Japanese songs keep
        their normal font, since these have no matching kana."""
        self._chinese = None
        keys = {ch: _char_script_key(ch) for ch in set(text)}
        if "japanese_kana" in keys.values():
            return
        chinese = [ch for ch, key in keys.items() if key == "cjk"]
        needed = [ch for ch in chinese if ch.isalpha()]  # odd punctuation may come from another font
        for font in self._chinese_fonts if needed else []:
            def pixels(ch):
                return pygame.image.tobytes(font.render(ch, True, WHITE), "RGBA")

            missing_box = pixels("\uffff")
            if all(pixels(ch) != missing_box for ch in needed):
                self._chinese = font
                self._chinese_has = {ch for ch in chinese if pixels(ch) != missing_box}
                return

    def _pixels(self, ch):
        return pygame.image.tobytes(self._styled.render(ch, True, WHITE), "RGBA")

    def _styled_has(self, ch):
        """Does the decorative font really contain this letter? (Font.metrics()
        doesn't tell: it also reports the empty-box placeholder.)"""
        if ch not in self._has_glyph:
            self._has_glyph[ch] = self._pixels(ch) != self._missing_box
        return self._has_glyph[ch]

    def _get_font(self, script_key):
        font = self._fonts.get(script_key)
        if font is not None:
            return font

        names = ",".join(SCRIPT_FONT_NAMES.get(script_key, SCRIPT_FONT_NAMES["default"]))
        match_path = pygame.font.match_font(names, bold=self.bold)
        if match_path:
            font = pygame.font.Font(match_path, self.size_px)
        else:
            font = pygame.font.SysFont("segoeui,arial", self.size_px, bold=self.bold)

        shaping = SCRIPT_SHAPING.get(script_key)
        if shaping:
            try:
                font.set_script(shaping)
            except Exception:
                pass  # older pygame without shaping support: still renders, just less accurately

        self._fonts[script_key] = font
        return font

    def _font_for_char(self, ch):
        if ch.isspace():
            return self._default
        script_key = _char_script_key(ch)
        if script_key == "default" and self._styled and self._styled_has(ch):
            return self._styled
        if self._chinese and ch in self._chinese_has:
            return self._chinese
        return self._get_font(script_key)

    def _split_runs(self, text):
        runs = []
        current_font, current_text = None, ""

        for ch in text:
            # marks/joiners stay with the letter before them, so a Myanmar sign
            # or zero-width joiner never gets split off into a different font
            font = current_font if (current_font is not None and _is_mark(ch)) else self._font_for_char(ch)
            if font is current_font:
                current_text += ch
            else:
                if current_text:
                    runs.append((current_font, current_text))
                current_font, current_text = font, ch

        if current_text:
            runs.append((current_font, current_text))

        return runs or [(self._default, "")]

    def size(self, text):
        if not text:
            return self._default.size(text)
        width = sum(font.size(chunk)[0] for font, chunk in self._split_runs(text))
        return width, self.get_height()

    def get_height(self):
        return self._default.get_height()

    def render(self, text, antialias, color):
        runs = self._split_runs(text)
        chunk_surfs = [(font, font.render(chunk, antialias, color)) for font, chunk in runs if chunk]

        if not chunk_surfs:
            return self._default.render("", antialias, color)

        common_ascent = max(font.get_ascent() for font, _ in chunk_surfs)
        common_descent = min(font.get_descent() for font, _ in chunk_surfs)
        height = common_ascent - common_descent
        total_width = sum(surf.get_width() for _, surf in chunk_surfs)

        composite = pygame.Surface((total_width, height), pygame.SRCALPHA)
        x = 0
        for font, surf in chunk_surfs:
            y = common_ascent - font.get_ascent()
            composite.blit(surf, (x, y))
            x += surf.get_width()

        return composite


CLOSING_PUNCTUATION = set("”’\"'.,!?:;)]}…，。！？：；、）】》」』၊။")


def _wrap_word_by_char(font, word, max_width, lines):
    """Break a single 'word' character-by-character instead of all at once —
    needed for scripts like CJK/Myanmar that don't use spaces, where a whole
    line can otherwise arrive as one unbreakable chunk wider than the card."""
    units = []
    for unit in text_units(word):
        # never start a line with closing punctuation, e.g. a lonely ”
        if units and all(ch in CLOSING_PUNCTUATION for ch in unit):
            units[-1] += unit
        else:
            units.append(unit)

    current = ""
    for ch in units:
        trial = current + ch
        if font.size(trial)[0] <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = ch
    return current


def wrap_text(font, text, max_width):
    words = text.split()
    lines = []
    current = ""

    for word in words:
        trial = f"{current} {word}".strip()
        if font.size(trial)[0] <= max_width:
            current = trial
        elif font.size(word)[0] > max_width:
            # The word alone is wider than the card (long unbroken CJK/
            # Myanmar run) — break it by syllable/character instead of letting
            # it overflow, even when it's the very first word of the line.
            if current:
                lines.append(current)
            current = _wrap_word_by_char(font, word, max_width, lines)
        else:
            lines.append(current)
            current = word

    if current:
        lines.append(current)

    return lines


class LyricCard:
    """One independently-animating popup for a single lyric line. Its whole
    animation (slide + fade + typewriter) is driven purely by how much time has
    passed since `timestamp`, so any number of these can be alive at once."""

    def __init__(self, text, timestamp, duration, text_color=CARD_TEXT_COLOR, text_glow=CARD_TEXT_GLOW):
        self.text = text
        self.text_color = text_color
        self.text_glow = text_glow
        self.timestamp = timestamp
        self.duration = duration
        # Scatter each card a little so simultaneous cards don't stack in one column
        self.x_offset = random.uniform(-0.16, 0.16) * WIDTH
        self.rotation = random.uniform(-6, 6)
        # Set when retired early (cap on simultaneous cards) so it finishes smoothly
        # from wherever it currently is, instead of jumping or cutting instantly
        self.retiring_since = None
        self.retiring_start_progress = None

        # Ambient floating motion, layered on top of the main bottom-to-top slide —
        # each card gets its own phase/speed/amount so several on screen never move
        # in lockstep
        self.float_phase = random.uniform(0, math.tau)
        self.float_speed = random.uniform(0.6, 1.0)
        self.float_amount = random.uniform(3, 6)

        self.bob_phase = random.uniform(0, math.tau)
        self.bob_speed = random.uniform(0.4, 0.8)
        self.bob_amount = random.uniform(1, 3)

        self.rotation_phase = random.uniform(0, math.tau)
        self.rotation_speed = random.uniform(0.3, 0.7)
        self.rotation_sway = random.uniform(0.5, 1.5)

        # One-shot overshoot that decays away during the card's first ~12% of
        # life, so it settles into its ambient float instead of starting stiff
        self.entrance_sign = random.choice((-1, 1))
        self.layout = None  # cached line breaks, see draw_lyric_card
        self.seed = random.randrange(1 << 16)  # so two glitching cards don't twitch together

    def retire(self, synced_elapsed):
        if self.retiring_since is not None:
            return
        elapsed_so_far = max(0.0, synced_elapsed - self.timestamp)
        self.retiring_since = synced_elapsed
        self.retiring_start_progress = min(1.0, elapsed_so_far / self.duration)


def draw_card_decoration(card_surf, mood, accent, second, pulse):
    """The small extras that give each mood's card its character."""
    w, h = card_surf.get_size()
    if mood == "romantic":
        heart = heart_surface(20 + 5 * pulse, lerp_color(accent, WHITE, 0.15))
        heart.set_alpha(255)  # the cached image may have been faded by a background heart
        card_surf.blit(heart, heart.get_rect(center=(w // 2, 22)))
    elif mood == "chaotic":
        for y in range(4, h - 2, 5):  # scanlines
            pygame.draw.line(card_surf, (0, 0, 0, 60), (2, y), (w - 3, y))
        arm = 22  # bright corner brackets
        for x, y, dx, dy, color in (
            (1, 1, 1, 1, accent), (w - 3, 1, -1, 1, second),
            (1, h - 3, 1, -1, second), (w - 3, h - 3, -1, -1, accent),
        ):
            pygame.draw.line(card_surf, (*color, 255), (x, y), (x + dx * arm, y), 3)
            pygame.draw.line(card_surf, (*color, 255), (x, y), (x, y + dy * arm), 3)
    elif mood == "hype":
        pygame.draw.rect(card_surf, (*accent, 255), (0, 18, 7, h - 36), border_radius=3)
    elif mood == "happy":
        colors = (accent, second, (255, 214, 90), (120, 220, 190), (255, 140, 160))
        for i, color in enumerate(colors):
            hop = math.sin(pygame.time.get_ticks() / 260 + i * 0.9) * 3
            pygame.draw.circle(card_surf, (*color, 235), (w // 2 + (i - 2) * 18, int(20 + hop)), 5)


def draw_lyric_card(canvas, card, synced_elapsed, active_font, palette, style):
    """Render one LyricCard at whatever point in its slide/fade/typewriter
    animation it's currently at. Returns its on-screen Rect (for click-to-seek
    hit-testing), or None if it's fully faded out."""
    accent = palette["main"]
    second = palette["second"]
    glass_base = palette["dark"]
    mood = style["mood"]
    radius = style["radius"]
    now = pygame.time.get_ticks() / 1000.0

    # Throb of the glow (and the romantic heart), 0..1
    pulse = 0.0
    if style["pulse"]:
        pulse = (math.sin(now * style["pulse"][0] * math.tau) + 1) / 2

    # Chaotic cards twitch in short bursts: a new random state ~8x a second, and
    # calm in between so the words stay readable
    glitch = None
    if style["text"] == "glitch":
        rng = random.Random(int(now * 8) * 7919 + card.seed)
        if rng.random() < 0.35:
            glitch = rng

    if card.retiring_since is not None:
        # Continue smoothly from wherever it already was, finishing quickly
        t = min(1.0, (synced_elapsed - card.retiring_since) / RETIRE_FADE_SEC)
        card_progress = card.retiring_start_progress + (1.0 - card.retiring_start_progress) * t
        card_elapsed = card.duration  # text stays fully revealed while retiring
    else:
        card_elapsed = max(0.0, synced_elapsed - card.timestamp)
        card_progress = min(1.0, card_elapsed / card.duration)

    # The line breaks and sizes only change with the font, so work them out once per card
    if card.layout is None or card.layout[0] is not active_font:
        lines = wrap_text(active_font, f"“{card.text}”", CARD_MAX_TEXT_WIDTH)
        line_surfs = [active_font.render(line, True, WHITE) for line in lines]  # sizing only
        card.layout = (active_font, lines, line_surfs, [text_units(line) for line in lines])
    _, lines, line_surfs, line_units = card.layout
    total_chars = sum(len(units) for units in line_units)

    pad_x = 36
    line_gap = 4
    handle_zone = 30
    bottom_zone = 34

    text_block_h = sum(s.get_height() for s in line_surfs) + line_gap * (len(line_surfs) - 1)
    card_w = max(max(s.get_width() for s in line_surfs) + pad_x * 2, CARD_MIN_WIDTH)
    card_h = max(handle_zone + text_block_h + bottom_zone, CARD_MIN_HEIGHT)

    # Center the text block in the space between the handle and the bottom accent
    available_middle = card_h - handle_zone - bottom_zone
    top_margin = handle_zone + max(0, (available_middle - text_block_h) / 2)

    # Slide from fully off-screen below (its top edge starting right at the
    # bottom of the screen) to fully off-screen above the top, eased so it
    # accelerates/decelerates instead of moving at constant speed
    card_bottom_y = HEIGHT + card_h / 2
    card_top_y = -card_h / 2
    eased_progress = smoothstep(card_progress)
    card_y = card_bottom_y + (card_top_y - card_bottom_y) * eased_progress

    # Fade out only once it's actually arrived near the top of the screen
    fade_zone_px = HEIGHT * CARD_FADE_ZONE_FRAC
    card_alpha = int(255 * max(0.0, min(1.0, card_y / fade_zone_px))) if card_y < fade_zone_px else 255

    if card_alpha <= 0:
        return None

    # Glass tint fades from accent-colored toward neutral smoke as the card ages
    age_t = max(0.0, min(1.0, (card_progress - CARD_AGE_START_FRAC) / (CARD_AGE_END_FRAC - CARD_AGE_START_FRAC)))
    tint = CARD_TINT_FRESH + (CARD_TINT_AGED - CARD_TINT_FRESH) * age_t
    card_color = lerp_color(glass_base, accent, tint)
    # card.text_color is white for lyrics, accent-colored for instrumental ♪ cards
    text_color = lerp_color(card.text_color, CARD_TEXT_AGED_COLOR, age_t)
    glow_color = lerp_color(accent, glass_base, age_t)

    # Text types in right alongside the popup's own entrance, not delayed behind it
    reveal_count = int((card_elapsed * 1000) / style["type_ms"])
    typing_done = reveal_count >= total_chars

    revealed_lines = []
    remaining = reveal_count
    for line, units in zip(lines, line_units):
        if remaining <= 0:
            revealed_lines.append("")
        elif remaining >= len(units):
            revealed_lines.append(line)
            remaining -= len(units)
        else:
            # reveal whole syllables/letters so vowel signs never dangle
            revealed_lines.append("".join(units[:remaining]))
            remaining = 0

    card_surf = pygame.Surface((card_w, card_h), pygame.SRCALPHA)
    # One flat, smooth glass fill (no banding) + hairline edge
    pygame.draw.rect(card_surf, (*card_color, style["glass_alpha"]), (0, 0, card_w, card_h), border_radius=radius)
    pygame.draw.rect(
        card_surf, (*lerp_color(CARD_EDGE_COLOR, second, 0.55), CARD_EDGE_ALPHA + 30),
        (0, 0, card_w, card_h), 1, border_radius=radius
    )
    draw_card_decoration(card_surf, mood, accent, second, pulse)

    # Slim progress track along the bottom: fills in the accent color over the
    # card's life, so it doubles as a "how long this line lasts" indicator
    track_w = card_w - pad_x * 2
    track_rect = pygame.Rect(pad_x, card_h - 20, track_w, 3)
    pygame.draw.rect(card_surf, (255, 255, 255, 35), track_rect, border_radius=2)
    fill_w = int(track_w * card_progress)
    if fill_w > 2:
        # progress bar runs from the cover's main colour into its second colour
        bar_color = lerp_color(accent, second, card_progress)
        pygame.draw.rect(card_surf, (*bar_color, 220), (track_rect.x, track_rect.y, fill_w, 3), border_radius=2)

    y_cursor = top_margin
    cursor_pos = None
    for full_surf, revealed_line in zip(line_surfs, revealed_lines):
        # Left edge the full (centered) line would start at — keeps revealed
        # text growing left-to-right in place instead of re-centering per letter
        start_x = card_w // 2 - full_surf.get_width() // 2
        mid_y = y_cursor + full_surf.get_height() // 2

        if revealed_line:
            text_pos = (start_x, mid_y)
            if style["text"] == "glitch":
                revealed_rect = blit_glitch_text(
                    card_surf, active_font, revealed_line, text_pos, text_color, accent, second,
                    split=glitch.randint(4, 8) if glitch else 2,
                )
            elif style["text"] == "glow":
                revealed_rect = blit_glow_text(
                    card_surf, active_font, revealed_line, text_pos, text_color, accent,
                    glow_alpha=int(22 + 22 * pulse),
                )
            else:
                revealed_rect = blit_shadow_text(
                    card_surf, active_font, revealed_line, text_pos, text_color
                )
            cursor_pos = (revealed_rect.right + 2, mid_y)
        elif cursor_pos is None:
            cursor_pos = (start_x, mid_y)

        y_cursor += full_surf.get_height() + line_gap

    if not typing_done and cursor_pos is not None:
        blink_alpha = int(200 * ((math.sin(pygame.time.get_ticks() / 150) + 1) / 2))
        cursor_h = active_font.get_height() - 6
        cursor_rect = pygame.Rect(0, 0, 2, cursor_h)
        cursor_rect.midleft = cursor_pos
        cursor_surf = pygame.Surface(cursor_rect.size, pygame.SRCALPHA)
        cursor_surf.fill((*second, blink_alpha))
        card_surf.blit(cursor_surf, cursor_rect)

    if glitch:
        shift_random_slices(card_surf, glitch)

    glow_strength = 1.0 - style["pulse"][1] * (1.0 - pulse) if style["pulse"] else 1.0
    glow_surf = build_card_glow_surface(
        card_w, card_h, glow_color, alpha_scale=card_alpha / 255 * glow_strength, radius=radius
    )

    # Subtle ambient float/bob/sway on top of the main slide — each card has its
    # own phase so multiple cards never move identically
    sway = style["sway"]
    float_x = math.sin(now * card.float_speed + card.float_phase) * card.float_amount * sway
    bob_y = math.sin(now * card.bob_speed + card.bob_phase) * card.bob_amount * sway
    rotation_offset = math.sin(now * card.rotation_speed + card.rotation_phase) * card.rotation_sway * sway
    if mood == "happy":
        bob_y -= abs(math.sin(now * 3.2 + card.bob_phase)) * 12  # little hops
    if glitch:
        float_x += glitch.randint(-9, 9)
        bob_y += glitch.randint(-5, 5)

    # Entrance settle: a tiny sideways/rotation overshoot that decays away over
    # the card's first ~12% of life, so it eases into the ambient motion above
    # instead of starting stiff
    entrance_t = min(1.0, card_progress / 0.12)
    settle_decay = (1.0 - entrance_t) ** 2
    float_x += settle_decay * 7 * card.entrance_sign
    rotation_offset += settle_decay * 1.6 * card.entrance_sign

    display_rotation = card.rotation * style["tilt"] + rotation_offset
    if abs(display_rotation) > 0.01:
        card_surf = pygame.transform.rotate(card_surf, display_rotation)
        glow_surf = pygame.transform.rotate(glow_surf, display_rotation)

    card_surf.set_alpha(card_alpha)

    final_center = (WIDTH // 2 + card.x_offset + float_x, int(card_y + bob_y))
    canvas.blit(glow_surf, glow_surf.get_rect(center=final_center))

    card_rect = card_surf.get_rect(center=final_center)
    canvas.blit(card_surf, card_rect)

    return card_rect if card_alpha > 20 else None


# -------------------------------------------------
# FLOATING PARTICLES (notes / snow / leaves)
# -------------------------------------------------
class WeatherParticle:
    def __init__(self, mode, note_font=None, note_colors=NOTE_COLORS):
        self.mode = mode
        self.x = random.uniform(0, WIDTH)

        if mode == "notes":
            self.y = random.uniform(HEIGHT + 10, HEIGHT + 40)
            self.speed_y = -random.uniform(25, 55)
            self.glyph = random.choice(NOTE_GLYPHS)
            self.color = random.choice(note_colors)
            self.note_font = note_font
        elif mode == "snow":
            self.y = random.uniform(-40, -10)
            self.speed_y = random.uniform(25, 55)
            self.size = random.uniform(2, 4)
            self.color = SNOW_COLOR
        else:
            self.y = random.uniform(-40, -10)
            self.speed_y = random.uniform(40, 75)
            self.size = random.uniform(5, 9)
            self.color = random.choice(LEAF_COLORS)

        self.drift_amount = random.uniform(10, 30)
        self.sway_phase = random.uniform(0, math.tau)
        self.sway_speed = random.uniform(0.8, 1.8)
        self.angle = random.uniform(0, 360)
        self.spin = random.uniform(-90, 90)
        self.alpha = random.randint(90, 180)

    def update(self, dt):
        self.y += self.speed_y * dt
        self.x += math.sin(self.sway_phase + pygame.time.get_ticks() / 1000 * self.sway_speed) * self.drift_amount * dt
        self.angle += self.spin * dt

    def offscreen(self):
        if self.mode == "notes":
            return self.y < -30
        return self.y - self.size > HEIGHT

    def draw(self, surface):
        if self.mode == "notes":
            glyph_surf = self.note_font.render(self.glyph, True, self.color)
            glyph_surf.set_alpha(self.alpha)
            rect = glyph_surf.get_rect(center=(self.x, self.y))
            surface.blit(glyph_surf, rect)
            return

        size = int(self.size)

        if self.mode == "snow":
            particle_surf = pygame.Surface((size * 2, size * 2), pygame.SRCALPHA)
            pygame.draw.circle(particle_surf, (*self.color, self.alpha), (size, size), size)
            surface.blit(particle_surf, (self.x - size, self.y - size))
        else:
            particle_surf = pygame.Surface((size * 2, size * 2), pygame.SRCALPHA)
            pygame.draw.ellipse(particle_surf, (*self.color, self.alpha), (0, 0, size * 2, int(size * 1.3)))
            rotated = pygame.transform.rotate(particle_surf, self.angle)
            rect = rotated.get_rect(center=(self.x, self.y))
            surface.blit(rotated, rect)


class MoodParticle:
    """Background bits that go with a mood: hearts, shards, rain, embers or confetti."""

    def __init__(self, kind, colors):
        self.kind = kind
        self.color = random.choice(colors)
        self.x = random.uniform(0, WIDTH)
        self.age = 0.0
        self.life = None  # seconds, for the kinds that fade instead of leaving the screen
        self.vx = 0.0
        self.phase = random.uniform(0, math.tau)
        self.alpha = random.randint(110, 200)

        if kind == "bubbles":
            self.size = random.uniform(10, 34)
            self.y = HEIGHT + self.size
            self.vy = -random.uniform(25, 70)
        elif kind == "petals":
            self.size = random.uniform(10, 18)
            self.y = -self.size
            self.vy = random.uniform(35, 75)
            self.vx = random.uniform(-25, 5)
            self.spin = random.uniform(-70, 70)
        elif kind == "stars":
            self.size = random.uniform(8, 20)
            self.y = random.uniform(0, HEIGHT)
            self.vy = -6
            self.life = random.uniform(1.5, 3.5)
        elif kind == "hearts":
            self.size = random.uniform(12, 30)
            self.y = HEIGHT + self.size
            self.vy = -random.uniform(30, 60)
        elif kind == "shards":
            self.size = random.uniform(20, 130)
            self.y = random.uniform(0, HEIGHT)
            self.vx = random.choice((-1, 1)) * random.uniform(500, 1500)
            self.vy = 0.0
            self.life = random.uniform(0.15, 0.45)
        elif kind == "rain":
            self.size = random.uniform(14, 34)
            self.x = random.uniform(0, WIDTH * 1.1)
            self.y = -self.size
            self.vy = self.size * 26  # longer drops look closer, so they fall faster
            self.vx = -self.vy * 0.10
            self.alpha = int(30 + self.size * 2.6)
            self.color = lerp_color(self.color, (190, 208, 235), 0.6)
        elif kind == "embers":
            self.size = random.uniform(2, 5)
            self.y = HEIGHT + 5
            self.vy = -random.uniform(140, 380)
            self.life = random.uniform(1.2, 2.8)
        else:  # confetti
            self.size = random.uniform(8, 14)
            self.y = -self.size
            self.vy = random.uniform(70, 140)
            self.color = random.choice([*colors, (255, 214, 90), (120, 220, 190), (255, 140, 160)])
            self.alpha = 220

    def update(self, dt):
        self.age += dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.kind in ("hearts", "confetti", "embers", "bubbles", "petals"):
            self.x += math.sin(self.phase + self.age * 1.8) * 28 * dt

    def offscreen(self):
        if self.life is not None and self.age >= self.life:
            return True
        return self.y < -40 or self.y > HEIGHT + 40

    def draw(self, surface):
        alpha = self.alpha
        if self.life is not None:
            alpha = int(alpha * max(0.0, 1.0 - self.age / self.life))
        if self.kind == "stars":  # twinkle: fade in, then out
            alpha = int(255 * math.sin(math.pi * min(1.0, self.age / self.life)))

        if self.kind == "hearts":
            image = heart_surface(self.size, self.color)
            image.set_alpha(alpha)
            surface.blit(image, image.get_rect(center=(self.x, self.y)))
            return

        if self.kind in ("bubbles", "petals", "stars"):
            s = int(self.size)
            image = pygame.Surface((s, s), pygame.SRCALPHA)
            if self.kind == "bubbles":
                pygame.draw.circle(image, (*self.color, alpha // 4), (s // 2, s // 2), s // 2)
                pygame.draw.circle(image, (*self.color, alpha), (s // 2, s // 2), s // 2, 2)
                pygame.draw.circle(image, (255, 255, 255, alpha), (s // 3, s // 3), max(1, s // 10))
            elif self.kind == "petals":
                pygame.draw.ellipse(image, (*self.color, alpha), (0, s // 4, s, s // 2))
                image = pygame.transform.rotate(image, math.degrees(self.phase) + self.age * self.spin)
            else:
                m, n = s / 2, s / 9  # four-pointed sparkle
                pygame.draw.polygon(image, (*self.color, alpha), [
                    (m, 0), (m + n, m - n), (s, m), (m + n, m + n), (m, s), (m - n, m + n), (0, m), (m - n, m - n)])
            surface.blit(image, image.get_rect(center=(self.x, self.y)))
            return

        if self.kind == "shards":
            w, h = int(self.size), 3 if self.size > 60 else 6
        elif self.kind == "confetti":
            w, h = int(self.size), max(1, int(self.size * 0.6 * abs(math.cos(self.phase + self.age * 5))))
        elif self.kind == "embers":
            w = h = int(self.size)
        else:  # rain: a slanted line
            w, h = int(self.size * 0.10) + 2, int(self.size)
            drop = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.line(drop, (*self.color, alpha), (w - 1, 0), (0, h - 1))
            surface.blit(drop, (self.x, self.y))
            return
        bit = pygame.Surface((w, h), pygame.SRCALPHA)
        bit.fill((*self.color, alpha))
        surface.blit(bit, (self.x, self.y))


def set_console_visible(visible):
    """Show/hide the terminal window this script was launched from."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            SW_HIDE, SW_SHOW = 0, 5
            ctypes.windll.user32.ShowWindow(hwnd, SW_SHOW if visible else SW_HIDE)
    except Exception:
        pass


if IS_WINDOWS:
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    ULW_ALPHA = 0x00000002
    AC_SRC_OVER = 0x00
    AC_SRC_ALPHA = 0x01
    DIB_RGB_COLORS = 0
    BI_RGB = 0


class LayeredWindow:
    """Pushes a 32-bit ARGB pygame Surface onto a Windows layered window each frame
    via UpdateLayeredWindow, so its per-pixel alpha blends against the real desktop
    instead of pygame's normal (opaque) window presentation."""

    def __init__(self, hwnd, width, height):
        self.hwnd = hwnd
        self.width = width
        self.height = height
        self.user32 = ctypes.windll.user32
        self.gdi32 = ctypes.windll.gdi32

        ex_style = self.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        self.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED)

        self.hdc_screen = self.user32.GetDC(None)
        self.hdc_mem = self.gdi32.CreateCompatibleDC(self.hdc_screen)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # negative = top-down rows
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        self.ppv_bits = ctypes.c_void_p()
        self.hbitmap = self.gdi32.CreateDIBSection(
            self.hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS,
            ctypes.byref(self.ppv_bits), None, 0,
        )
        self.old_bitmap = self.gdi32.SelectObject(self.hdc_mem, self.hbitmap)

    def make_canvas(self):
        """A surface that draws straight into the window's own bitmap, so showing a
        frame needs no copying at all."""
        bits = (ctypes.c_ubyte * (self.width * self.height * 4)).from_address(self.ppv_bits.value)
        self.canvas = pygame.image.frombuffer(bits, (self.width, self.height), "BGRA")
        return self.canvas

    def _to_bgra(self, surface):
        """Slower conversion for surfaces with any other pixel layout."""
        # pixels3d/pixels_alpha are direct views into the surface's own buffer
        # (no copy), unlike array3d/array_alpha — meaningful at 60 FPS full-screen.
        rgb = np.transpose(pygame.surfarray.pixels3d(surface), (1, 0, 2))     # (H, W, 3)
        alpha = np.transpose(pygame.surfarray.pixels_alpha(surface), (1, 0))  # (H, W)

        alpha16 = alpha.astype(np.uint16)
        premult = (rgb.astype(np.uint16) * alpha16[:, :, None] // 255).astype(np.uint8)

        bgra = np.empty((self.height, self.width, 4), dtype=np.uint8)
        bgra[:, :, 0] = premult[:, :, 2]
        bgra[:, :, 1] = premult[:, :, 1]
        bgra[:, :, 2] = premult[:, :, 0]
        bgra[:, :, 3] = alpha

        return bgra.tobytes()

    def present(self, surface):
        """Convert the surface to premultiplied-alpha BGRA and push it to the window."""
        if surface is getattr(self, "canvas", None):
            # Already in the window's bitmap; only the premultiplying is left to do.
            # (This changes `surface`, which is fine: it's redrawn from blank every frame.)
            surface.premul_alpha_ip()
        else:
            data = self._to_bgra(surface)
            ctypes.memmove(self.ppv_bits, data, len(data))

        size = SIZE(self.width, self.height)
        point_src = ctypes.wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

        self.user32.UpdateLayeredWindow(
            self.hwnd, self.hdc_screen, None, ctypes.byref(size),
            self.hdc_mem, ctypes.byref(point_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )

    def close(self):
        try:
            self.gdi32.SelectObject(self.hdc_mem, self.old_bitmap)
            self.gdi32.DeleteObject(self.hbitmap)
            self.gdi32.DeleteDC(self.hdc_mem)
            self.user32.ReleaseDC(None, self.hdc_screen)
        except Exception:
            pass


# -------------------------------------------------
# WINDOWS WIDGET-MODE HELPERS (frameless / always-on-top / draggable)
# -------------------------------------------------
class WindowController:
    def __init__(self):
        self.enabled = IS_WINDOWS
        self.hwnd = None

        if self.enabled:
            try:
                self.hwnd = pygame.display.get_wm_info()["window"]
                self.user32 = ctypes.windll.user32
            except Exception:
                self.enabled = False

    def apply_topmost(self):
        if not self.enabled:
            return
        HWND_TOPMOST = -1
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOACTIVATE = 0x0010
        self.user32.SetWindowPos(
            self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )

    def get_cursor_pos(self):
        pt = ctypes.wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def get_window_pos(self):
        rect = ctypes.wintypes.RECT()
        self.user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        return rect.left, rect.top

    def move_to(self, x, y):
        self.user32.MoveWindow(self.hwnd, x, y, WIDTH, HEIGHT, True)


# -------------------------------------------------
# POPUP
# -------------------------------------------------
def run_popup(tracker):
    global WIDTH, HEIGHT

    desktop_sizes = pygame.display.get_desktop_sizes()
    if desktop_sizes:
        WIDTH, HEIGHT = desktop_sizes[0]

    os.environ["SDL_VIDEO_WINDOW_POS"] = "0,0"
    screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.NOFRAME)
    pygame.display.set_caption("Lyrics")

    window = WindowController()
    window.apply_topmost()

    layered_window = LayeredWindow(window.hwnd, WIDTH, HEIGHT) if window.enabled else None
    if layered_window is not None:
        canvas = layered_window.make_canvas()
    else:
        canvas = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)

    pygame.key.set_repeat(300, 50)

    last_frame = next_frame = time.perf_counter()

    lyric_lines = []

    def font_for(st):
        font = MultiScriptFont(
            st["size"], bold=st["bold"], name=st["font"], italic=st["italic"], chinese=st["chinese"]
        )
        font.fit_chinese("".join(text for _, text in lyric_lines))
        return font

    variants_used = {}   # (song id, mood) -> which version of the look it got
    next_variant = {}    # mood -> version the next song with this mood gets

    def style_for(track, mood_name, energy):
        """Songs that share a mood take turns through its versions; a song keeps its own."""
        key = (track["id"], mood_name)
        if key not in variants_used:
            variants_used[key] = next_variant.get(mood_name, 0)
            next_variant[mood_name] = variants_used[key] + 1
        return build_style(mood_name, variants_used[key], energy)

    guessed_mood, song_energy = "calm", 0.5  # what mood.py makes of the current song
    style = build_style("calm")
    active_font = font_for(style)
    cover_palette = dict(DEFAULT_PALETTE)
    mood_label, mood_label_until = "", 0
    line_font = pygame.font.SysFont("segoeuisemibold,segoeui,arial", 22)
    hint_font = pygame.font.SysFont("segoeuisemibold,segoeui,arial", 15)
    note_font = pygame.font.SysFont("segoeuisymbol,segoeui,arial", 22)

    # The colours come from each song's cover; `palette` fades toward `target_palette`
    # over about a second whenever the song changes, instead of snapping
    palette = dict(DEFAULT_PALETTE)
    target_palette = dict(DEFAULT_PALETTE)
    accent = palette["main"]
    note_colors = [palette["main"], palette["second"]]

    # Follows whatever Spotify is playing: these get swapped every time the song changes
    loader = TrackLoader()
    current_track = None   # track whose lyrics are on screen
    timestamps = []
    offset_sec = load_offset()

    mouse_down_pos = None
    drag_started = False
    drag_offset = (0, 0)
    line_rects = []  # [(pygame.Rect, timestamp_sec), ...] for the previously drawn frame
    DRAG_THRESHOLD_SQ = 6 * 6

    weather_mode_index = 0  # WEATHER_MODES[0] == "mood" by default
    weather_particles = []

    active_cards = []  # LyricCard instances currently animating (possibly several at once)
    next_spawn_index = 0  # index into `timestamps` of the next line still waiting to spawn

    def draw_text_centered(surface_font, text, color, y, alpha=255):
        surf = surface_font.render(text, True, color)
        if alpha < 255:
            surf.set_alpha(alpha)
        rect = surf.get_rect(center=(WIDTH // 2, y))
        canvas.blit(surf, rect)

    set_console_visible(False)

    running = True
    while running:
        # Wait for this frame's turn. Counting from a fixed schedule instead of from
        # the last frame means a slightly late frame doesn't slow all the others down.
        # (pygame's Clock only counts whole milliseconds, too coarse at 120 FPS.)
        next_frame += 1 / FPS
        wait = next_frame - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        elif wait < -0.05:
            next_frame = time.perf_counter()  # fell far behind: don't rush to catch up
        now = time.perf_counter()
        dt, last_frame = min(now - last_frame, 0.1), now

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False

                if event.key == pygame.K_SPACE:
                    _, is_playing = tracker.get_position_seconds()
                    token = spotify_client.get_access_token()
                    if is_playing:
                        _fire_and_forget(spotify_client.pause_playback, token)
                    else:
                        _fire_and_forget(spotify_client.resume_playback, token)

                if event.key == pygame.K_r:
                    token = spotify_client.get_access_token()
                    _fire_and_forget(spotify_client.seek_playback, token, 0)

                if event.key == pygame.K_p:
                    weather_mode_index = (weather_mode_index + 1) % len(WEATHER_MODES)
                    weather_particles.clear()

                if event.key == pygame.K_m and current_track is not None:
                    # auto -> each mood in turn -> auto, remembered for this song
                    choices = [None, *song_mood.MOODS]
                    saved = song_mood.get_saved_mood(current_track["id"])
                    picked = choices[(choices.index(saved) + 1) % len(choices)]
                    song_mood.save_mood(current_track["id"], picked)
                    style = style_for(current_track, picked or guessed_mood, song_energy)
                    active_font = font_for(style)
                    target_palette = apply_mood_to_palette(cover_palette, style)
                    weather_particles.clear()
                    mood_label = f"Mood: {picked}" if picked else f"Mood: auto ({guessed_mood})"
                    mood_label_until = pygame.time.get_ticks() + 2000

                if event.key == pygame.K_UP:
                    offset_sec += OFFSET_STEP
                    save_offset(offset_sec)

                if event.key == pygame.K_DOWN:
                    offset_sec -= OFFSET_STEP
                    save_offset(offset_sec)

            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mouse_down_pos = event.pos
                drag_started = False

                if window.enabled:
                    cursor_x, cursor_y = window.get_cursor_pos()
                    win_x, win_y = window.get_window_pos()
                    drag_offset = (cursor_x - win_x, cursor_y - win_y)

            if event.type == pygame.MOUSEMOTION and mouse_down_pos is not None:
                dx = event.pos[0] - mouse_down_pos[0]
                dy = event.pos[1] - mouse_down_pos[1]

                if not drag_started and (dx * dx + dy * dy) > DRAG_THRESHOLD_SQ:
                    drag_started = True

                if drag_started and window.enabled:
                    cursor_x, cursor_y = window.get_cursor_pos()
                    window.move_to(cursor_x - drag_offset[0], cursor_y - drag_offset[1])

            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if not drag_started and mouse_down_pos is not None:
                    for rect, timestamp in line_rects:
                        if rect.collidepoint(event.pos):
                            token = spotify_client.get_access_token()
                            _fire_and_forget(spotify_client.seek_playback, token, int(timestamp * 1000))
                            tracker.force_position(timestamp)
                            break

                mouse_down_pos = None
                drag_started = False

        # Song changed in Spotify? Start fetching the new one's lyrics in the background.
        playing_track = tracker.get_track()
        if playing_track and playing_track["id"] != loader.loading_id:
            loader.load(playing_track)
            active_cards.clear()

        loaded = loader.take_result()
        if loaded is not None:
            current_track, lyric_lines, art_bytes, guessed_mood, song_energy = loaded
            timestamps = [t for t, _ in lyric_lines]
            art_surface = None
            if art_bytes:
                try:
                    art_surface = pygame.image.load(io.BytesIO(art_bytes)).convert()
                except Exception:
                    art_surface = None
            picked = song_mood.get_saved_mood(current_track["id"])
            style = style_for(current_track, picked or guessed_mood, song_energy)
            active_font = font_for(style)
            mood_label = f"Mood: {style['mood']}  ·  M to change"
            mood_label_until = pygame.time.get_ticks() + 3000
            cover_palette = extract_palette(art_surface)
            target_palette = apply_mood_to_palette(cover_palette, style)
            active_cards.clear()
            next_spawn_index = 0
            pygame.display.set_caption(f"Lyrics — {current_track['title']}")

        is_loading = loader.loading_id is not None and (
            current_track is None or current_track["id"] != loader.loading_id
        )

        # Ease the on-screen colours toward the current song's cover colours
        palette = lerp_palette(palette, target_palette, min(1.0, dt * 3.0))
        accent = palette["main"]
        note_colors = [palette["main"], palette["second"]]

        elapsed_sec, is_playing = tracker.get_position_seconds()
        synced_elapsed = elapsed_sec - offset_sec
        if is_loading:
            # don't animate the old song's lines against the new song's clock
            lyric_lines, timestamps = [], []

        # Spawn a fresh card the instant each line's timestamp arrives, independent
        # of whether earlier cards are still animating — this is what lets pacing
        # follow the song directly instead of being gated to one card at a time
        spawn_target = bisect.bisect_right(timestamps, synced_elapsed)
        if spawn_target > next_spawn_index:
            if spawn_target - next_spawn_index > 1:
                # big forward jump (seek) — don't burst-spawn every skipped line
                next_spawn_index = spawn_target - 1
            while next_spawn_index < spawn_target:
                spawn_text = lyric_lines[next_spawn_index][1]
                spawn_timestamp = timestamps[next_spawn_index]

                # Blank line (instrumental gap) — show an album-art colored note instead
                if spawn_text:
                    text_color, text_glow = CARD_TEXT_COLOR, CARD_TEXT_GLOW
                else:
                    spawn_text = "♪"
                    text_color, text_glow = lerp_color(accent, WHITE, 0.3), accent

                # Never let a card disappear before the next one arrives — stretch
                # its lifetime to cover the actual gap when lines are far apart,
                # but never shrink it below the base animation time when they're close
                if next_spawn_index + 1 < len(timestamps):
                    gap_to_next = timestamps[next_spawn_index + 1] - spawn_timestamp
                    spawn_duration = max(CARD_ANIMATION_DURATION, gap_to_next)
                else:
                    spawn_duration = CARD_ANIMATION_DURATION

                active_cards.append(
                    LyricCard(spawn_text, spawn_timestamp, spawn_duration, text_color, text_glow)
                )
                if len(active_cards) > MAX_ACTIVE_CARDS:
                    # Retire the oldest to make room, but let it finish its slide
                    # and fade quickly instead of vanishing instantly
                    active_cards[0].retire(synced_elapsed)
                next_spawn_index += 1
        elif spawn_target < next_spawn_index:
            # backward jump (seek) — drop stale cards and resync
            active_cards.clear()
            next_spawn_index = spawn_target

        active_cards[:] = [
            c for c in active_cards
            if (
                (synced_elapsed - c.retiring_since) < RETIRE_FADE_SEC
                if c.retiring_since is not None
                else (synced_elapsed - c.timestamp) < c.duration
            )
        ]

        waiting_for_start = bool(
            not active_cards
            and next_spawn_index == 0
            and timestamps
            and (timestamps[0] - synced_elapsed) > PREROLL_SEC
        )

        current_weather = WEATHER_MODES[weather_mode_index]

        particle_kind, spawn_chance = current_weather, 0.25 if current_weather == "snow" else 0.15
        if current_weather == "mood":
            particle_kind, spawn_chance = style["particles"], style["spawn"]

        # spawn rates are written per 1/60 s, so scale them to the real frame time
        if particle_kind != "off" and random.random() < spawn_chance * dt * 60:
            if particle_kind in ("notes", "snow", "leaves"):
                weather_particles.append(
                    WeatherParticle(particle_kind, note_font=note_font, note_colors=note_colors)
                )
            else:
                weather_particles.append(MoodParticle(particle_kind, note_colors))

        for particle in weather_particles[:]:
            particle.update(dt)
            if particle.offscreen():
                weather_particles.remove(particle)

        # -----------------------------------------
        # DRAW
        # -----------------------------------------
        canvas.fill((0, 0, 0, 0))

        for particle in weather_particles:
            particle.draw(canvas)

        next_line_rects = []

        if loader.loading_id is None:
            draw_text_centered(line_font, "Waiting for Spotify — play a song", WHITE, HEIGHT // 2)
        elif is_loading:
            title = (playing_track or {}).get("title", "")
            draw_text_centered(line_font, f"Loading lyrics…  {title}", DIM, HEIGHT // 2)
        elif not lyric_lines:
            draw_text_centered(
                line_font, f"No synced lyrics found for {current_track['title']}.", WHITE, HEIGHT // 2
            )
        elif waiting_for_start:
            pulse = (math.sin(pygame.time.get_ticks() / 400) + 1) / 2
            note_surf = active_font.render("♪", True, accent)
            note_surf.set_alpha(int(80 + pulse * 120))
            rect = note_surf.get_rect(center=(WIDTH // 2, HEIGHT // 2))
            canvas.blit(note_surf, rect)
        else:
            for card in active_cards:
                card_rect = draw_lyric_card(canvas, card, synced_elapsed, active_font, palette, style)
                if card_rect is not None:
                    next_line_rects.append((card_rect, card.timestamp))

            if active_cards and not is_playing:
                draw_text_centered(hint_font, "Paused  ·  press Space to resume", DIM, HEIGHT - 20)

        if pygame.time.get_ticks() < mood_label_until:
            draw_text_centered(line_font, mood_label, WHITE, HEIGHT - 50)

        line_rects = next_line_rects

        hovering_line = any(rect.collidepoint(pygame.mouse.get_pos()) for rect, _ in line_rects)
        pygame.mouse.set_cursor(
            pygame.SYSTEM_CURSOR_HAND if hovering_line else pygame.SYSTEM_CURSOR_ARROW
        )

        if layered_window is not None:
            layered_window.present(canvas)
        else:
            screen.blit(canvas, (0, 0))
            pygame.display.flip()

    if layered_window is not None:
        layered_window.close()

    set_console_visible(True)
    pygame.quit()


# -------------------------------------------------
# MAIN
# -------------------------------------------------
def main():
    print("Connecting to Spotify (this may open a browser to log in the first time)...")
    try:
        token = spotify_client.get_access_token()
    except Exception as exc:
        print(f"Spotify login failed: {exc}")
        sys.exit(1)

    # Optional: `python lyrics_popup.py <spotify track link>` starts that song first.
    # With no link it just follows whatever you're already playing.
    if len(sys.argv) > 1:
        try:
            _, _, track_id, _ = resolve_spotify_track(sys.argv[1])
            device_id = pick_device(token)
            if device_id:
                spotify_client.start_playback(token, device_id, f"spotify:track:{track_id}")
        except Exception as exc:
            print(f"Couldn't start that link ({exc}); following current playback instead.")

    print("Following your Spotify playback — lyrics change with the song. Esc to close.")

    tracker = spotify_client.PlaybackTracker()
    tracker.start()

    pygame.init()
    run_popup(tracker)

    tracker.stop()


if __name__ == "__main__":
    main()
