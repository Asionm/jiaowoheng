"""Rebuild short, quiet UI cues. Python stdlib only; mono 24 kHz PCM.

Rounded attack/release envelopes avoid clicks. Damped, low-register tones keep
frequent actions subtle, with a slightly longer cue for focus completion.
"""

import math
import struct
import wave
from pathlib import Path

RATE = 24000
OUT = Path(__file__).resolve().parent.parent / "apps/client/assets/sounds"
# name -> (notes: start, length, frequency, decay; target peak)
SOUNDS = {
    "tap.wav": ([(0, 0.045, 330, 65)], 0.12),
    "todo_done.wav": ([(0, 0.13, 392, 20), (0.055, 0.19, 523.25, 18)], 0.25),
    "success.wav": ([(0, 0.19, 349.23, 17), (0.08, 0.24, 440, 16)], 0.24),
    "focus_done.wav": ([(0, 0.55, 293.66, 7), (0.19, 0.65, 440, 6)], 0.3),
}


def render(notes, peak):
    samples = [0.0] * (math.ceil(max(s + d for s, d, _, _ in notes) * RATE) + 1)
    for start, length, freq, decay in notes:
        base, count = round(start * RATE), round(length * RATE)
        for i in range(count):
            t = i / RATE
            attack = 0.5 - 0.5 * math.cos(math.pi * min(1, t / 0.008))
            release = 0.5 - 0.5 * math.cos(math.pi * min(1, (count - 1 - i) / (RATE * 0.035)))
            envelope = attack * release * math.exp(-decay * t)
            # A quiet overtone decays faster than the body of the note.
            tone = math.sin(2 * math.pi * freq * t)
            tone += 0.10 * math.exp(-20 * t) * math.sin(2 * math.pi * freq * 2.003 * t)
            samples[base + i] += envelope * tone
    gain = peak / max(abs(x) for x in samples)
    return [x * gain for x in samples]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (notes, peak) in SOUNDS.items():
        samples = render(notes, peak)
        with wave.open(str(OUT / name), "wb") as output:
            output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(
                struct.pack(f"<{len(samples)}h", *(round(x * 32767) for x in samples))
            )
        print(f"{name}: {len(samples) / RATE:.3f}s, peak {peak:.2f}")


if __name__ == "__main__":
    main()
