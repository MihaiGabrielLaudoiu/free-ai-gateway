# Free AI Gateway

[English](README.md) | [Español](README.es.md)

![CI](https://github.com/MihaiGabrielLaudoiu/free-ai-gateway/actions/workflows/ci.yml/badge.svg)
![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)

**Inicio: diciembre 2026**

Gateway HTTP ligero y autoalojado que expone **TTS**, **STT**, **OCR** y **búsqueda** sobre APIs de proveedores con nivel gratuito y herramientas locales. El gateway es un único fichero Python usando solo la biblioteca estándar, empaquetado en un contenedor Docker pequeño en modo solo lectura.

El repositorio incluye además un stack opcional de Docker Compose y scripts de ayuda para **OmniRoute**, un router de LLMs compatible con OpenAI que gestiona combos de modelos gratuitos.

![Arquitectura](docs/architecture.png)

## Características

- **Una única API autenticada** — token Bearer obligatorio en todos los endpoints salvo `GET /health`.
- **TTS** — texto a voz con modelos Gemini TTS, devuelve `audio/wav`.
- **STT** — voz a texto con Groq Whisper (`whisper-large-v3-turbo`), acepta multipart o audio crudo.
- **OCR** — Tesseract local por defecto con fallback opcional a Gemini Vision (`engine=tesseract|gemini|auto`) y puntuación de confianza.
- **Búsqueda** — respuestas con fuentes mediante Gemini Google Search grounding o Perplexity (`backend=gemini|perplexity`).
- **Valores seguros por defecto** — las claves de los proveedores se ocultan en los errores, se aplican límites de tamaño y timeouts, contenedor sin root y en solo lectura.
- **Configuración por entorno** — ninguna dirección, puerto ni secreto de producción está incrustado en el repositorio.

## Endpoints

| Endpoint | Método | Auth | Cuerpo | Respuesta |
| --- | --- | --- | --- | --- |
| `/health` | `GET` | No | — | `{"ok": true, "tesseract_langs": "...", "backends": {...}}` |
| `/tts` | `POST` | Bearer | JSON `{"text": "...", "voice": "Kore", "lang": "es"}` | `audio/wav` |
| `/stt` | `POST` | Bearer | Campo multipart `audio`/`file`/`image`, o audio crudo; `?lang=es` opcional | `{"text": "..."}` |
| `/ocr` | `POST` | Bearer | Imagen cruda o campo multipart; `?engine=tesseract\|gemini\|auto` opcional | `{"text": "...", "engine": "...", "confidence": 0.0}` |
| `/search` | `POST` | Bearer | JSON `{"q": "...", "backend": "gemini\|perplexity"}` | `{"answer": "...", "sources": [...]}` |

## Inicio rápido

1. Clona el repositorio y crea tu fichero de entorno local:

```bash
git clone https://github.com/MihaiGabrielLaudoiu/free-ai-gateway.git
cd free-ai-gateway
cp .env.example .env
chmod 600 .env
```

2. Rellena `.env` (solo plantilla — nunca lo subas a git):

```dotenv
PORT=8080
BIND=0.0.0.0
GATEWAY_BIND=127.0.0.1
GATEWAY_TOKEN=change-me
GEMINI_API_KEY=tu-clave-gemini
GROQ_API_KEY=tu-clave-groq
PERPLEXITY_API_KEY=tu-clave-perplexity
```

3. Arranca el gateway:

```bash
docker compose up -d --build
curl -s http://127.0.0.1:8080/health
```

### Peticiones de ejemplo

```bash
# TTS → WAV
curl -s -X POST "http://127.0.0.1:8080/tts" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"text":"Hola mundo"}' --output hola.wav

# STT
curl -s -X POST "http://127.0.0.1:8080/stt?lang=es" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -F "audio=@hola.wav"

# OCR
curl -s -X POST "http://127.0.0.1:8080/ocr?engine=auto" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -F "image=@escaneo.png"

# Búsqueda
curl -s -X POST "http://127.0.0.1:8080/search" \
  -H "Authorization: Bearer $GATEWAY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"q":"¿Qué es un proxy inverso?"}'
```

## Configuración

Toda la configuración se lee de variables de entorno. Copia `.env.example` y ajusta los valores a tu máquina.

| Variable | Por defecto | Uso |
| --- | --- | --- |
| `PORT` | `8080` | Puerto HTTP de escucha (contenedor y mapeo del host) |
| `BIND` | `0.0.0.0` | Dirección de escucha dentro del contenedor |
| `GATEWAY_BIND` | `127.0.0.1` | Interfaz del host publicada por Docker Compose |
| `GATEWAY_TOKEN` | — | Token Bearer para todos los endpoints salvo `/health` |
| `GEMINI_API_KEY` | — | Activa Gemini TTS, fallback OCR y búsqueda Gemini |
| `GROQ_API_KEY` | — | Activa Groq Whisper STT |
| `PERPLEXITY_API_KEY` | — | Activa el backend de búsqueda Perplexity |
| `MAX_BODY` | `10485760` | Tamaño máximo de petición en bytes |
| `OMNIROUTE_BIND` | `127.0.0.1` | Interfaz del host para el stack opcional OmniRoute |
| `OMNIROUTE_PORT` | `8081` | Puerto del host para OmniRoute |
| `AGENTS_NETWORK` | `agents_agents_net` | Red Docker externa para integraciones con OmniRoute |

## Compañero opcional OmniRoute

El directorio `omniroute/` contiene un stack Compose saneado y scripts para [OmniRoute](https://github.com/diegosouzapw/omniroute), un router compatible con OpenAI con combos de proveedores gratuitos.

```bash
cd omniroute
cp .env.example .env
chmod 600 .env
# Edita .env y arranca:
docker compose up -d
# O ejecuta el bootstrap idempotente (genera secretos, crea clave de cliente, configura proveedores/combos):
./scripts/bootstrap.sh
# Verifica los combos con llamadas reales:
OMNIROUTE_CLIENT_KEY=... ./scripts/verify.sh
```

`PROVIDER_ENV_FILES` (rutas separadas por `:`) puede apuntar a ficheros env locales con claves de proveedores (`GROQ_API_KEY`, `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `OPENROUTER_API_KEY`). Esos ficheros y `omniroute/data/` están en `.gitignore`.

## Tests

Los tests usan `unittest` y simulan todas las llamadas HTTP/subprocesos; no requieren red, claves API ni el binario de Tesseract.

```bash
python -m unittest discover -s tests -v
```

La CI ejecuta la misma suite en Python 3.11 y 3.12 mediante GitHub Actions.

## Notas de seguridad

- No subas nunca ficheros `.env`, claves de proveedores, tokens, IPs privadas ni hostnames internos.
- `GATEWAY_BIND` usa `127.0.0.1` por defecto; coloca un proxy inverso con TLS delante antes de exponer el servicio fuera de una red de confianza.
- Usa un `GATEWAY_TOKEN` aleatorio y fuerte; `/health` no requiere autenticación a propósito para comprobaciones de vida y solo devuelve booleanos de configuración.
- El OCR ejecuta Tesseract localmente dentro del contenedor; Gemini OCR solo se usa si está configurado/seleccionado.
- Los datos de OmniRoute viven en `omniroute/data/` y quedan excluidos de git intencionadamente.

## Licencia

Bajo la [GNU Affero General Public License v3.0](LICENSE).

Copyright (c) 2026 Mihai Gabriel Laudoiu
