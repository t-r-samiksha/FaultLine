# The demo video

`script.md` is the narration and `values.json` holds the numbers in it. Change them there, and the voice, the timing and the captions follow.

| Step | Command |
| --- | --- |
| 1. Voice | `python video/voice.py en_US-ljspeech-medium.onnx`, with `pip install piper-tts` and [this voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/medium) |
| 2. Film | `python video/film.py`, with `pip install playwright`. Both websites must run, with the AI on |
| 3. Join | `python video/join.py FOLDER_OF_FFMPEG` |

- Two kinds of picture: the real software, and simple drawings that explain an idea (`drawings.html`). A drawing never looks like a screen of the software.
- The film shows real runs. It stops if a number that is spoken is not the one of the run. The benchmark results are counted from the files in `bench/`.
- Waiting time is shown 8 times faster, with a label.
- The scenes are filmed in the order in which things happen, and joined in the order of the script.
