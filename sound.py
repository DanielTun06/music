"""Measure how a song actually sounds (energy, beat, key) from its free 30-second
Deezer preview. The preview is only held in memory, never played or saved."""

import io
import os

import numpy as np
import requests

# pygame is only used to decode the MP3, so it must not open the speakers
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import pygame  # noqa: E402

RATE = 22050
FRAME, HOP = 1024, 512
pygame.mixer.pre_init(RATE, -16, 1)  # so a later pygame.init() uses this format too

# Krumhansl key profiles: how much each note of the scale belongs in major / minor
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def fetch_preview(isrc):
    """The preview's samples as a float array, or None. `isrc` is the ID of the exact recording."""
    if not isrc:
        return None
    try:
        track = requests.get(f"https://api.deezer.com/track/isrc:{isrc}", timeout=6).json()
        if not track.get("preview"):
            return None
        resp = requests.get(track["preview"], timeout=10)
        resp.raise_for_status()
        if not pygame.mixer.get_init():
            pygame.mixer.init(RATE, -16, 1)
        rate, _, channels = pygame.mixer.get_init()
        samples = np.frombuffer(pygame.mixer.Sound(io.BytesIO(resp.content)).get_raw(), np.int16)
        samples = samples.reshape(-1, channels).mean(axis=1) / 32768.0
        if rate != RATE:
            at = np.arange(0, len(samples) - 1, rate / RATE)
            samples = np.interp(at, np.arange(len(samples)), samples)
        return samples if len(samples) > RATE * 5 else None
    except Exception:
        return None


def measure(samples):
    """Plain numbers describing the sound; see mood.py for what they're used for."""
    frames = np.lib.stride_tricks.sliding_window_view(samples, FRAME)[::HOP] * np.hanning(FRAME)
    spec = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(FRAME, 1 / RATE)
    power = spec ** 2
    total = power.sum() + 1e-12

    # Attacks: how much louder each moment is than the one before it, over all pitches
    logspec = np.log1p(100 * spec / (spec.max() + 1e-9))
    attack = np.maximum(0, np.diff(logspec, axis=0)).mean(axis=1)
    centred = attack - attack.mean()

    # Tempo: the beat spacing at which the attacks repeat best
    fps = RATE / HOP
    corr = np.correlate(centred, centred, "full")[len(centred) - 1:]
    corr /= corr[0] + 1e-12
    lags = np.arange(int(fps * 60 / 190), int(fps * 60 / 60))
    prefer = np.exp(-0.5 * (np.log2(60 * fps / lags / 120) / 0.9) ** 2)
    best = lags[np.argmax(corr[lags] * prefer)]

    # Key: fold all pitches into one octave and see which scale fits
    big = np.lib.stride_tricks.sliding_window_view(samples, 8192)[::4096] * np.hanning(8192)
    bigspec = np.abs(np.fft.rfft(big, axis=1)).sum(axis=0)
    bigfreq = np.fft.rfftfreq(8192, 1 / RATE)
    keep = (bigfreq > 80) & (bigfreq < 2000)
    notes = np.round(12 * np.log2(bigfreq[keep] / 440)).astype(int) % 12
    chroma = np.bincount(notes, bigspec[keep], 12)
    fit = lambda profile: max(np.corrcoef(np.roll(profile, k), chroma)[0, 1] for k in range(12))

    return {
        "loud": float(20 * np.log10(np.sqrt(np.mean(samples ** 2)) + 1e-9)),
        "attack": float(attack.mean()),
        "tempo": float(60 * fps / best),
        "beat": float(corr[best]),
        "bright": float((power * freqs).sum() / total),
        "treble": float(power[:, freqs > 4000].sum() / total),
        "bass": float(power[:, freqs < 150].sum() / total),
        "major": float(fit(_MAJOR) - fit(_MINOR)),
    }
