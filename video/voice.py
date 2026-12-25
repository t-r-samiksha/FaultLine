"""Make the voice with Piper, on this computer. Needs `pip install piper-tts` and a voice file.

    python video/voice.py en_US-ljspeech-medium.onnx            all scenes
    python video/voice.py en_US-ljspeech-medium.onnx fix         only the scenes that are named
"""
import json
import subprocess
import sys
import wave

from scenes import WORK, scenes

# Written one way, spoken another way.
SPOKEN = {"FAULTLINE": "Fault line", "PostgreSQL": "Postgres", "SQL": "S Q L", "sandbox": "sand box"}


def main() -> None:
    (WORK / "voice").mkdir(parents=True, exist_ok=True)
    only, saved = sys.argv[2:], WORK / "seconds.json"
    seconds = json.loads(saved.read_text()) if only else {}
    for name, paragraphs in scenes().items():
        if only and name not in only:
            continue
        for n, text in enumerate(paragraphs):
            for written, spoken in SPOKEN.items():
                text = text.replace(written, spoken)
            path = WORK / "voice" / f"{name}-{n}.wav"
            subprocess.run([sys.executable, "-m", "piper", "-m", sys.argv[1], "--length-scale", "1.05", "--sentence-silence", "0.28",
                            "-f", str(path)], input=text.encode(), check=True, capture_output=True)
            with wave.open(str(path)) as sound:
                seconds[f"{name}-{n}"] = round(sound.getnframes() / sound.getframerate(), 3)
    saved.write_text(json.dumps(seconds, indent=1))
    words = sum(len(p.split()) for ps in scenes().values() for p in ps)
    print(f"{len(seconds)} paragraphs, {sum(seconds.values()):.0f} seconds, {words} words, {60 * words / sum(seconds.values()):.0f} words a minute")


if __name__ == "__main__":
    main()
