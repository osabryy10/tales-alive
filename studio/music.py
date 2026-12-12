"""The app's own music engine: composes soft emotional piano + strings-like pads offline.
No samples, no internet, no copyright — every track is new (seeded), so it is safe on YouTube, TikTok and Reels."""
import subprocess
from pathlib import Path

import numpy as np

SR = 44100
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}

# chord progressions (root, minor?) per feeling
PROGRESSIONS = {
    "grief":      [("A", 1), ("F", 0), ("C", 0), ("G", 0)],
    "regret":     [("D", 1), ("A#", 0), ("F", 0), ("C", 0)],
    "loneliness": [("E", 1), ("C", 0), ("G", 0), ("D", 0)],
    "hope":       [("C", 0), ("G", 0), ("A", 1), ("F", 0)],
    "love":       [("F", 0), ("C", 0), ("D", 1), ("A#", 0)],
    "fear":       [("A", 1), ("A#", 0), ("A", 1), ("G#", 0)],
    "betrayal":   [("B", 1), ("G", 0), ("D", 0), ("A", 0)],
}


def _freq(name: str, octave: int) -> float:
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octave + 1) - 69) / 12)


def _chord(root: str, minor: int, octave: int) -> list:
    r = NOTE[root]
    names = list(NOTE)
    return [(names[(r + s) % 12], octave + (r + s) // 12) for s in (0, 3 if minor else 4, 7)]


def _piano(f: float, dur: float, vel: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    tone = sum(a * np.sin(2 * np.pi * f * h * t) for h, a in ((1, 1), (2, .45), (3, .18), (4, .08), (5, .04)))
    env = np.exp(-t * (2.2 + f / 900)) * (1 - np.exp(-t * 300))
    return tone * env * vel


def _pad(freqs: list, dur: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    sig = sum(np.sin(2 * np.pi * f * d * t + np.sin(2 * np.pi * 0.2 * t) * 0.3)
              for f in freqs for d in (0.997, 1.0, 1.003))
    env = np.minimum(1, t / 1.2) * np.minimum(1, (dur - t) / 1.2)
    return sig * env


def _reverb(x: np.ndarray, secs: float = 2.6, mix: float = 0.35, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(SR * secs)
    ir = rng.normal(0, 1, n) * np.exp(-np.arange(n) / SR * 3.2)
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    wet /= np.abs(wet).max() + 1e-9
    return x * (1 - mix) + wet * mix * np.abs(x).max()


def compose(seconds: float, feeling: str = "grief", seed: int = 0, bpm: int = 66) -> np.ndarray:
    rng = np.random.default_rng(seed)
    prog = PROGRESSIONS.get(feeling, PROGRESSIONS["grief"])
    beat = 60 / bpm
    bar = beat * 4
    n_bars = int(np.ceil(seconds / bar)) + 1
    out = np.zeros(int(SR * (n_bars * bar + 4)))
    melody_on = False
    for b in range(n_bars):
        root, minor = prog[b % len(prog)]
        chord = _chord(root, minor, 3)
        start = int(b * bar * SR)
        pad = _pad([_freq(n, o) for n, o in chord], bar + 1.0) * 0.035
        out[start:start + len(pad)] += pad
        bass = _piano(_freq(root, 2), bar, 0.30)
        out[start:start + len(bass)] += bass
        # gentle arpeggio, eighth notes
        tones = chord + [(chord[0][0], chord[0][1] + 1), chord[1]]
        pattern = [0, 1, 2, 3, 2, 1, 2, 4] if b % 2 == 0 else [0, 2, 1, 3, 4, 2, 1, 2]
        for k, idx in enumerate(pattern):
            n, o = tones[idx % len(tones)]
            s = start + int((k * beat / 2 + rng.uniform(0, 0.015)) * SR)
            note = _piano(_freq(n, o + 1), beat * 2.5, rng.uniform(0.10, 0.17))
            out[s:s + len(note)] += note[: len(out) - s]
        # sparse melody after the intro
        melody_on = melody_on or b >= 2
        if melody_on and rng.random() < 0.8:
            for k in range(rng.integers(1, 4)):
                n, o = chord[rng.integers(0, 3)]
                s = start + int(rng.choice([0, 1, 2, 3]) * beat * SR)
                note = _piano(_freq(n, o + 2), beat * 3, 0.16)
                out[s:s + len(note)] += note[: len(out) - s]
    out = _reverb(out, seed=seed)
    out = out[: int(SR * seconds)]
    fade = int(SR * min(3, seconds / 4))
    out[:int(SR * 1.5)] *= np.linspace(0, 1, int(SR * 1.5))
    out[-fade:] *= np.linspace(1, 0, fade)
    return out / (np.abs(out).max() + 1e-9) * 0.8


def make_score(out_file: Path, segments: list, seed: int = 0) -> Path:
    """A film score for a whole story: segments = [(seconds, feeling), ...] (one per chapter). Each chapter gets
    its own mood; neighbours overlap by 2 seconds so the music flows from one feeling into the next."""
    total = sum(s for s, _ in segments) + 2
    out = np.zeros(int(SR * total))
    pos = 0.0
    for k, (secs, feeling) in enumerate(segments):
        part = compose(secs + 2, feeling, seed + k, bpm=60 if feeling in ("grief", "loneliness") else 70)
        a = int(SR * pos)
        out[a:a + len(part)] += part[: len(out) - a]
        pos += secs
    _write(out_file, out / (np.abs(out).max() + 1e-9) * 0.8)
    return out_file


def make_track(out_file: Path, seconds: float, feeling: str = "grief", seed: int = 0) -> Path:
    """Writes an .m4a music track of the given length."""
    _write(out_file, compose(seconds, feeling, seed))
    return out_file


def _write(out_file: Path, x: np.ndarray):
    stereo = np.stack([x, np.roll(x, int(SR * 0.012))], 1)
    pcm = (stereo * 32767).astype("<i2").tobytes()
    wav = out_file.with_suffix(".raw")
    wav.write_bytes(pcm)
    from .editor import _ffmpeg
    subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(SR), "-ac", "2",
                    "-i", str(wav), "-c:a", "aac", "-b:a", "160k", str(out_file)], check=True)
    wav.unlink()
