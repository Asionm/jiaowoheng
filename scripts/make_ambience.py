"""Build focus ambience from attributed field recordings, not synthetic hiss.

Requires ffmpeg on PATH. Sources are checked in under scripts/audio_sources;
no network or Python packages are needed. Output is stereo 24 kHz PCM WAV.
The tail overlaps the head, then joins its original continuation: no silent
fade-to-zero or discontinuity is introduced at the loop boundary.
"""

import array
import math
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "scripts/audio_sources"
OUT = ROOT / "apps/client/assets/sounds"
RATE = 24000
CHANNELS = 2
# source, offset, duration, overlap seconds, low-pass frequency
TRACKS = {
    "rain": ("rain.ogg", 0, 27, 2, 2800),
    "waves": ("waves.mp3", 20, 48, 3, 3000),
    "stream": ("stream.ogg", 0.2, 15.7, 1.5, 2600),
}


def make_loop(samples, overlap):
    """Remove one overlap; keep the original continuation across the seam."""
    frames = len(samples) // CHANNELS
    fade = round(overlap * RATE)
    if frames < 3 * fade:
        raise ValueError("recording too short for overlap")
    result = array.array("f", samples[fade * CHANNELS : (frames - fade) * CHANNELS])
    for i in range(fade):
        t = i / (fade - 1)
        a, b = math.cos(t * math.pi / 2), math.sin(t * math.pi / 2)
        for ch in range(CHANNELS):
            tail = samples[(frames - fade + i) * CHANNELS + ch]
            head = samples[i * CHANNELS + ch]
            result.append(a * tail + b * head)
    return result


def main():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required to rebuild ambience")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (source, offset, duration, overlap, cutoff) in TRACKS.items():
        raw = subprocess.run(
            [
                ffmpeg,
                "-v",
                "error",
                "-ss",
                str(offset),
                "-i",
                str(SOURCES / source),
                "-t",
                str(duration),
                "-af",
                f"highpass=f=90,lowpass=f={cutoff}:p=2",
                "-ar",
                str(RATE),
                "-ac",
                str(CHANNELS),
                "-f",
                "f32le",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
        ).stdout
        samples = array.array("f")
        samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
        samples = make_loop(samples, overlap)
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        # Gentle saturation catches isolated splashes before level matching,
        # instead of turning an entire track down because of one transient.
        pre_gain = 10 ** (-27 / 20) / max(rms, 1e-9)
        samples = array.array("f", (0.14 * math.tanh(x * pre_gain / 0.14) for x in samples))
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        peak = max(abs(x) for x in samples)
        # Shared RMS target prevents large level changes on track selection.
        gain = min(10 ** (-27 / 20) / max(rms, 1e-9), 0.35 / max(peak, 1e-9))
        pcm = [round(x * gain * 32767) for x in samples]
        path = OUT / f"amb_{name}.wav"
        with wave.open(str(path), "wb") as output:
            output.setparams((CHANNELS, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(struct.pack(f"<{len(pcm)}h", *pcm))
        print(
            f"{path.name}: {len(pcm) / CHANNELS / RATE:.2f}s, "
            f"RMS {20 * math.log10(rms * gain):.1f} dBFS, peak {peak * gain:.3f}"
        )


if __name__ == "__main__":
    main()
