"""Join pictures, voice and captions into the final files. Needs ffmpeg.

    python video/join.py [folder of ffmpeg]
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from scenes import GAP, MEDIA, WORK, scenes

BIN = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
RATE = 30


def ffmpeg(*words) -> None:
    done = subprocess.run([str(BIN / "ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *map(str, words)], cwd=WORK, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(done.stderr[-2000:])


def shown_at(moment: float, scene: dict) -> float:
    """When a real moment is shown in the video. Sped-up parts are shorter."""
    saved = sum((min(moment, end) - began) * (1 - 1 / times) for began, end, times in scene["fast"] if moment > began)
    return moment - scene["start"] - saved


def clock(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def split(text: str, longest: int = 95) -> list[str]:
    """One caption for each sentence. A long sentence is cut near its middle, after a comma where possible."""
    parts = []
    for sentence in re.split(r"(?<=[.?!]) ", text):
        if parts and len(parts[-1]) + len(sentence) < 60:
            parts[-1] += " " + sentence
        elif len(sentence) > longest:
            spaces = [m.start() for m in re.finditer(" ", sentence)]
            cut = min(spaces, key=lambda at: abs(at - len(sentence) / 2) - (25 if sentence[at - 1] in ",:" else 0))
            parts += [sentence[:cut], sentence[cut + 1:]]
        else:
            parts.append(sentence)
    return parts


def main() -> None:
    seconds, captions, sounds, at = json.loads((WORK / "seconds.json").read_text()), [], [], 0.0
    clips = []
    for name, paragraphs in scenes().items():
        folder = WORK / "frames" / name
        scene = json.loads((folder / "scene.json").read_text())
        length = shown_at(scene["end"], scene)
        times = [max(0.0, shown_at(t, scene)) for t, _ in scene["frames"]]
        times[0] = 0.0
        lines = ["ffconcat version 1.0"]
        missing = [file for _, file in scene["frames"] if not (folder / file).exists()]
        assert not missing, f"{name}: {len(missing)} pictures are missing, film it again"
        for (_, file), begins, ends in zip(scene["frames"], times, times[1:] + [length]):
            lines += [f"file '{file}'", f"duration {max(ends - begins, 0):.4f}"]
        (folder / "list.txt").write_text("\n".join(lines + [f"file '{scene['frames'][-1][1]}'"]))
        clip = WORK / f"{name}.mp4"
        ffmpeg("-f", "concat", "-safe", 0, "-i", folder / "list.txt", "-t", f"{length:.3f}", "-vf",
               f"scale=1920:980,pad=1920:1080:0:0:color=0x0d141b,fps={RATE},format=yuv420p", "-c:v", "libx264", "-crf", 14, "-preset", "fast", clip)
        clips.append(clip)
        for moment, n in scene["cues"]:
            begins, spoken = at + shown_at(moment, scene), seconds[f"{name}-{n}"]
            sounds.append((WORK / "voice" / f"{name}-{n}.wav", begins))
            parts = split(paragraphs[n])
            whole, done = sum(map(len, parts)), 0
            for part in parts:
                captions.append((begins + spoken * done / whole, begins + spoken * (done + len(part)) / whole + (0.25 if part is parts[-1] else 0), part))
                done += len(part)
        at += round(length * RATE) / RATE
    MEDIA.mkdir(parents=True, exist_ok=True)
    captions = [(a, min(b, after[0]), text) for (a, b, text), after in zip(captions, captions[1:] + [(at, at, "")])]       # never two at once
    srt = "\n".join(f"{n}\n{clock(a)} --> {clock(b)}\n{text}\n" for n, (a, b, text) in enumerate(captions, 1))
    (MEDIA / "demo-captions.srt").write_text(srt, encoding="utf-8")
    (WORK / "captions.srt").write_text(srt, encoding="utf-8")
    (WORK / "clips.txt").write_text("ffconcat version 1.0\n" + "\n".join(f"file '{c.name}'" for c in clips))

    inputs = [word for path, _ in sounds for word in ("-i", path)]
    mixed = ";".join(f"[{n}:a]aresample=48000,adelay={round(begins * 1000)}:all=1[a{n}]" for n, (_, begins) in enumerate(sounds))
    ffmpeg(*inputs, "-filter_complex", f"{mixed};{''.join(f'[a{n}]' for n in range(len(sounds)))}amix=inputs={len(sounds)}:normalize=0,"
           f"loudnorm=I=-16:TP=-1.5,aresample=48000,apad=whole_dur={at:.3f}[out]", "-map", "[out]", "-t", f"{at:.3f}", "voice.wav")
    style = "FontName=Segoe UI Semibold,FontSize=11.5,PrimaryColour=&H00FFFFFF,OutlineColour=&H000D141B,BorderStyle=1,Outline=1,Shadow=0,MarginV=7,Alignment=2"
    video = ("-f", "concat", "-safe", 0, "-i", "clips.txt", "-i", "voice.wav", "-vf", f"subtitles=captions.srt:force_style='{style}'", "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-t", f"{at:.3f}")
    ffmpeg(*video, "-crf", 20, "-preset", "slow", "-c:a", "aac", "-b:a", "160k", MEDIA / "demo.mp4")
    room = int(9.0 * 8e6 / at / 1000) - 96                # kbit/s that keep the small file under 9.5 MB
    for step in (1, 2):
        extra = ("-an", "-f", "null", "-") if step == 1 else ("-c:a", "aac", "-b:a", "96k", MEDIA / "demo-small.mp4")
        ffmpeg(*video, "-b:v", f"{room}k", "-maxrate", f"{room * 2}k", "-bufsize", f"{room * 4}k", "-preset", "slow", "-pass", step, *extra)
    # A silent preview: the investigation as it happens, then the four boxes.
    starts = {text: begins for begins, _, text in captions}
    live, proof = starts[split(scenes()["notice"][0])[0]] - 0.5, starts[split(scenes()["proof"][0])[0]] + 0.5
    ffmpeg("-ss", f"{live:.2f}", "-t", 6.5, "-i", MEDIA / "demo.mp4", "-ss", f"{proof:.2f}", "-t", 7.5, "-i", MEDIA / "demo.mp4", "-filter_complex",
           "[0:v][1:v]concat=n=2,fps=8,scale=1100:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=none", "-an", MEDIA / "demo-preview.gif")
    print(f"{int(at // 60)}:{at % 60:04.1f}", *[f"{p.name} {p.stat().st_size / 1e6:.1f} MB" for p in sorted(MEDIA.glob("demo*"))], sep="  ")


if __name__ == "__main__":
    main()
