"""Make the voice with Piper, on this computer. Needs `pip install piper-tts` and a voice file.

    python video/voice.py en_US-ljspeech-medium.onnx
"""
import json
import subprocess
import sys
import wave

from scenes import WORK, scenes

# Written one way, spoken another way.
SPOKEN = {"FAULTLINE": "Fault line", "SQL": "S Q L", "LLM": "L L M"}


def main() -> None:
    (WORK / "voice").mkdir(parents=True, exist_ok=True)
    seconds = {}
    for name, paragraphs in scenes().items():
        for n, text in enumerate(paragraphs):
            for written, spoken in SPOKEN.items():
                text = text.replace(written, spoken)
            path = WORK / "voice" / f"{name}-{n}.wav"
            subprocess.run([sys.executable, "-m", "piper", "-m", sys.argv[1], "--length-scale", "1.05", "--sentence-silence", "0.28",
                            "-f", str(path)], input=text.encode(), check=True, capture_output=True)
            with wave.open(str(path)) as sound:
                seconds[f"{name}-{n}"] = round(sound.getnframes() / sound.getframerate(), 3)
    (WORK / "seconds.json").write_text(json.dumps(seconds, indent=1))
    words = sum(len(p.split()) for ps in scenes().values() for p in ps)
    print(f"{len(seconds)} paragraphs, {sum(seconds.values()):.0f} seconds, {words} words, {60 * words / sum(seconds.values()):.0f} words a minute")


if __name__ == "__main__":
    main()
