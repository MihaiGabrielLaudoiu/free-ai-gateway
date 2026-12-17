# Free AI Gateway

[English](README.md) | [Español](README.es.md)

![CI](https://github.com/MihaiGabrielLaudoiu/free-ai-gateway/actions/workflows/ci.yml/badge.svg)
![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)

**Started: December 2026**

A lightweight, self-hosted HTTP gateway that exposes **TTS**, **STT**, **OCR** and **search** over free-tier provider APIs and local tools. The gateway is a single Python file using only the standard library, packaged in a small read-only Docker container.

The repository also includes an optional Docker Compose setup and helper scripts for **OmniRoute**, an OpenAI-compatible LLM router that manages free-tier model combos.

![Architecture](docs/architecture.png)

## Features

- **Single authenticated API** — Bearer token required for every endpoint except `GET /health`.
- **TTS** — text to speech via Gemini TTS models, returns `audio/wav`.
- **STT** — speech to text via Groq Whisper (`whisper-large-v3-turbo`), accepts multipart or raw audio.
- **OCR** — local Tesseract by default with optional Gemini vision fallback (`engine=tesseract|gemini|auto`) and confidence score.
- **Search** — grounded answers with sources via Gemini Google Search grounding or Perplexity (`backend=gemini|perplexity`).
- **Safe defaults** — upstream keys are scrubbed from error messages, request size limits and timeouts are enforced, non-root read-only container.
- **Env-driven configuration** — no production addresses, ports or secrets are baked into the repository.

## Endpoints

| Endpoint | Method | Auth | Body | Response |
| --- | --- | --- | --- | --- |
| `/health` | `GET` | No | — | `{"ok": true, "tesseract_langs": "...", "backends": {...}}` |
| `/tts` | `POST` | Bearer | JSON `{"text": "...", "voice": "Kore", "lang": "es"}` | `audio/wav` |
| `/stt` | `POST` | Bearer | Multipart file field `audio`/`file`/`image`, or raw audio; optional `?lang=es` | `{"text": "..."}` |
| `/ocr` | `POST` | Bearer | Raw image or multipart file field; optional `?engine=tesseract\|gemini\|auto` | `{"text": "...", "engine": "...", "confidence": 0.0}` |
| `/search` | `POST` | Bearer | JSON `{"q": "...", "backend": "gemini\|perplexity"}` | `{"answer": "...", "sources": [...]}` |

## Quick start

1. Clone the repository and create your local env file:

```bash
git clone https://github.com/MihaiGabrielLaudoiu/free-ai-gateway.git
cd free-ai-gateway
cp .env.example .env
chmod 600 .env
```

2. Fill in `.env` (template only — never commit it):

```dotenv
PORT=8080
BIND=0.0.0.0
GATEWAY_BIND=127.0.0.1
GATEWAY_TOKEN=change-me
GEMINI_API_KEY=your-gemini-key
GROQ_API_KEY=your-groq-key
PERPLEXITY_API_KEY=your-perplexity-key
```

3. Start the gateway:

```bash
docker compose up -d --build
curl -s http://127.0.0.1:8080/health
```

### Example requests

```bash
# TTS → WAV
curl -s -X POST "http://127.0.0.1:8080/tts" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"text":"Hola mundo"}' --output hello.wav

# STT
curl -s -X POST "http://127.0.0.1:8080/stt?lang=es" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -F "audio=@hello.wav"

# OCR
curl -s -X POST "http://127.0.0.1:8080/ocr?engine=auto" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -F "image=@scan.png"

# Search
curl -s -X POST "http://127.0.0.1:8080/search" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"q":"What is a reverse proxy?"}'
```

## Configuration

All settings are read from environment variables. Copy `.env.example` and adjust values for your host.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8080` | HTTP listen port (container and host mapping) |
| `BIND` | `0.0.0.0` | Listen address inside the container |
| `GATEWAY_BIND` | `127.0.0.1` | Host interface published by Docker Compose |
| `GATEWAY_TOKEN` | — | Bearer token for all API endpoints except `/health` |
| `GEMINI_API_KEY` | — | Enables Gemini TTS, Gemini OCR fallback and Gemini search |
| `GROQ_API_KEY` | — | Enables Groq Whisper STT |
| `PERPLEXITY_API_KEY` | — | Enables Perplexity search backend |
| `MAX_BODY` | `10485760` | Maximum request body size in bytes |
| `OMNIROUTE_BIND` | `127.0.0.1` | Host interface for the OmniRoute companion stack |
| `OMNIROUTE_PORT` | `8081` | Host port for OmniRoute |
| `AGENTS_NETWORK` | `agents_agents_net` | External Docker network for OmniRoute integrations |

## Optional OmniRoute companion

The `omniroute/` directory contains a sanitized Compose stack and scripts for [OmniRoute](https://github.com/diegosouzapw/omniroute), an OpenAI-compatible router with free-tier provider combos.

```bash
cd omniroute
cp .env.example .env
chmod 600 .env
# Edit .env, then start:
docker compose up -d
# Or run the idempotent bootstrap (generates secrets, creates a client key, configures providers/combos):
./scripts/bootstrap.sh
# Verify combos with real calls:
OMNIROUTE_CLIENT_KEY=... ./scripts/verify.sh
```

`PROVIDER_ENV_FILES` (colon-separated paths) can point to local env files containing provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `OPENROUTER_API_KEY`). Those files and `omniroute/data/` are gitignored.

## Tests

Tests use `unittest` and mock all HTTP/subprocess calls; no network, API keys or Tesseract binary are required.

```bash
python -m unittest discover -s tests -v
```

CI runs the same suite on Python 3.11 and 3.12 via GitHub Actions.

## Security notes

- Never commit `.env` files, provider keys, tokens, private IPs or internal hostnames.
- `GATEWAY_BIND` defaults to `127.0.0.1`; put a TLS reverse proxy in front before exposing the service outside a trusted network.
- Set a strong random `GATEWAY_TOKEN`; `/health` is intentionally unauthenticated for liveness checks and only reports configuration booleans.
- OCR runs Tesseract locally inside the container; Gemini OCR is only used when configured/selected.
- OmniRoute data lives in `omniroute/data/` and is intentionally excluded from git.

## License

Licensed under the [GNU Affero General Public License v3.0](LICENSE).

Copyright (c) 2026 Mihai Gabriel Laudoiu
