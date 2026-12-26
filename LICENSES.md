# Licences

Read from the installed packages and lock files on 2026-12-25. Versions are the ones we tested with. **We found no conflict.** Five things to know are marked with "Note".

Our own code, documents and video are under the MIT licence, in [LICENSE](LICENSE). The parts below keep their own licences.

## Used when FAULTLINE runs

| Part | Version | Licence |
| --- | --- | --- |
| psycopg, psycopg-binary | 3.3.11 | LGPL-3.0-only. **Note:** used unchanged, as a library installed by pip, which this licence allows |
| pydantic, pydantic_core, fastapi, anyio, h11, annotated-types, annotated-doc, typing-inspection | see `requirements.txt` | MIT |
| uvicorn, starlette, click, idna | | BSD-3-Clause |
| tzdata, opentelemetry-api (installed by a dependency, sends nothing by itself) | | Apache-2.0 |
| typing_extensions | | PSF-2.0 |
| colorama (Windows only) | | BSD |
| react, react-dom, recharts and the libraries they need | 19.3.1, 19.3.1, 3.11.3 | MIT, ISC and BSD-3-Clause |
| PostgreSQL (Docker image `postgres:16`) | 16 | PostgreSQL Licence. The image also holds Debian packages with their own licences |
| Python (Docker image `python:3.12-slim`) | 3.12 | PSF-2.0. The image also holds Debian packages |

## Used only with the company's other systems

The normal demo installs and starts none of these. They are in `requirements-connectors.txt` and in the Compose profile `connectors`.

| Part | Version | Licence |
| --- | --- | --- |
| pymongo, boto3, botocore, s3transfer | 4.15.4, 1.45.8, 1.45.8, 0.19.5 | Apache-2.0 |
| PyMySQL, duckdb, jmespath, urllib3 | 1.1.2, 2.0.1, 1.1.0, 2.8.1 | MIT |
| cryptography | 51.0.1 | Apache-2.0 or BSD-3-Clause |
| cffi / dnspython / pycparser, python-dateutil | 2.1.1 / 2.9.2 / 3.12, 4.0.0 | MIT-0 / ISC / BSD-3-Clause |
| dbt-core, dbt-postgres (only inside their own image) | 1.10.23, 1.9.1 | Apache-2.0 |
| SeaweedFS (Docker image) | 4.59 | Apache-2.0 |
| MongoDB (Docker image `mongo:7`) | 7 | SSPL-1.0. **Note:** used unchanged as a local test server. We offer it to nobody as a service |
| MySQL (Docker image `mysql:8.4`) | 8.4 | GPL-2.0. **Note:** used unchanged as a local test server |
| Git (in the image of `connectors.env`) | | GPL-2.0. Only run as a tool |

## Used only to build and test

| Part | Version | Licence |
| --- | --- | --- |
| pytest, pluggy, iniconfig / packaging / Pygments | 9.2.0 | MIT / Apache-2.0 or BSD-2-Clause / BSD-2-Clause |
| vite, vitest, @vitejs/plugin-react and most of what they need | 8.4.6, 5.1.2, 6.4.0 | MIT |
| typescript | 7.1.2 | Apache-2.0 |
| lightningcss (used by vite) | 1.33.0 | MPL-2.0. **Note:** used unchanged and not part of the built page |
| Node.js (Docker image `node:24-slim`) | 24 | MIT |
| Playwright and its Chromium | 1.66.1 | Apache-2.0, and Chromium's BSD-style licences |

## Used only to make the demo video

These are not in this repository and FAULTLINE does not need them.

| Part | Version | Licence |
| --- | --- | --- |
| Piper (speech, runs on this computer) | 1.9.2 | GPL-3.0-or-later. **Note:** we only ran it as a tool. No Piper code is in this project |
| Voice `en_US-ljspeech-medium` | | From the `piper-voices` collection, which is marked MIT. Its [model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/medium/MODEL_CARD) says it was trained from scratch, only on the LJ Speech dataset, which is in the public domain |
| ffmpeg | 9.1, full build | GPL-3.0. Only run as a tool |

## Language models and services

| Part | Terms |
| --- | --- |
| `openai/gpt-oss-20b`, the model we call | Its weights are published under Apache-2.0 |
| Groq, which runs it | Groq's own terms of service. We used the free plan |

## Fonts, pictures and data

The page uses the fonts that are already on the reader's computer. There are no downloaded fonts, stock pictures, logos or music. All data is synthetic, and the companies in it are invented.
