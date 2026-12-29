# Models, tools and services we used

**Nothing was paid for.** The numbers come from the saved benchmark in `bench/results-*.json` and from `docs/traces/`.

## The model inside FAULTLINE

| | |
| --- | --- |
| Model | `openai/gpt-oss-20b`. Groq gives it no finer version number |
| Service | Groq's API, free plan |
| Prompts | Version `p4`, in `faultline/llm/prompts.py`. The benchmark's own question for "LLM alone" is in `bench/run.py` |
| Temperature | 0 |
| Seed | 1. Groq calls this "best effort", so the same question can still get other words |
| Reasoning effort | `low` |
| Longest reply | 2,000 tokens |
| Answer format | A strict JSON schema, checked again by our code |
| What is sent | Synthetic data only, after masking |

The AI can choose what to check next. It never decides the verdict. Without a key it is off, a fixed order runs the same checks, and the verdict is the same.

**Claude is supported in the code but was not used by FAULTLINE.** That path was tested only with simulated replies. It takes no temperature or seed.

## Totals

<!-- usage -->
One run of each of the 30 incidents:

| | |
| --- | --- |
| Tool calls (reads of the platform and the sandbox) | 860 |
| Replay runs | 69 |
| LLM calls inside FAULTLINE | 94 |
| Tokens inside FAULTLINE | 52699 in, 10835 out |
| LLM calls and tokens for "LLM alone" | 44 calls, 53685 tokens in and out |
| Paid | $0. On Groq's paid plan, the tokens inside FAULTLINE would cost about $0.0129 |
<!-- end -->

FAULTLINE's own page shows the same kind of totals for the saved runs, at `/api/v1/usage`.

## Tools that helped us build it

| Tool | Used for |
| --- | --- |
| Claude Code, with Claude models | Writing and testing much of the code, the connectors and the documents, under our direction. We did not record its tokens |
| Claude | Helped to write the [design document](docs/FAULTLINE_Design_Document.pdf) and the [website](https://t-r-samiksha.github.io/FaultLine/) |
| Claude Code, with Playwright and ffmpeg | Filming the screen, the animations, the captions and the cut of the [video](https://drive.google.com/file/d/1yuo-d7I4q6QxYeS1V_kGu4FSRahrDVbO/view?usp=sharing). The voice is our own |
| Playwright | Testing the page in a real browser, and the pictures of it |

## Outside services

| Service | When |
| --- | --- |
| Groq | Only if a key is set. It receives masked text about synthetic data |
| Docker Hub, PyPI, npm | Only while installing |
| GitHub | Holds the code. FAULTLINE asks it for commits only if `CONNECT_CODE` names a public repository, without a key |

FAULTLINE sends nothing anywhere else. The page loads no outside fonts, scripts or pictures.
