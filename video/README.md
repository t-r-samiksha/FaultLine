# The demo video

`script.md` is the narration. Change it there, and the voice, the timing and the captions follow.

| Step | Command |
| --- | --- |
| 1. Voice | `python video/voice.py en_US-ljspeech-medium.onnx`, with `pip install piper-tts` and [this voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/medium) |
| 2. Film | `python video/film.py FRESH_CLONE PYTHON`, with `pip install playwright`. The top of the file lists what must be ready |
| 3. Join | `python video/join.py FOLDER_OF_FFMPEG` |

- The film shows real runs. It stops if a number that is spoken is not on the screen.
- Waiting time is shown 8 times faster, with a label.
- The terminal shows the real output of the command above it, drawn in a web page so that it is large enough to read.
- The scenes are filmed in the order of the story, except the first one. It is filmed after the fault.
