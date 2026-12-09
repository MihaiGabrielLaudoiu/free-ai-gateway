#!/usr/bin/env python3
# Copyright (c) 2026 Mihai Gabriel Laudoiu
# SPDX-License-Identifier: AGPL-3.0-or-later
"""free-ai gateway: TTS / STT / OCR / search over free-tier APIs. Stdlib only."""
import base64, hmac, json, os, struct, subprocess, tempfile, time, uuid
import urllib.request, urllib.error
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

TOKEN = os.environ.get("GATEWAY_TOKEN", "")
GEMINI = os.environ.get("GEMINI_API_KEY", "")
GROQ = os.environ.get("GROQ_API_KEY", "")
PPLX = os.environ.get("PERPLEXITY_API_KEY", "")
BIND = os.environ.get("BIND", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))
MAX_BODY = int(os.environ.get("MAX_BODY", str(10 * 1024 * 1024)))
MAX_TEXT = 5000
TIMEOUT = 60
GBASE = "https://generativelanguage.googleapis.com/v1beta/models/"
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]
VISION_MODEL = "gemini-2.5-flash"
SEARCH_MODELS = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]  # flash grounding is 429 on the free tier today


class HttpErr(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


def call(url, data, headers, timeout=TIMEOUT):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        code = 429 if e.code == 429 else 502
        raise HttpErr(code, f"upstream {e.code}: {scrub(body)}")
    except Exception as e:
        raise HttpErr(504, f"upstream unreachable: {type(e).__name__}")


def scrub(s):
    for k in (GEMINI, GROQ, PPLX, TOKEN):
        if k:
            s = s.replace(k, "***")
    return s


def gemini(model, payload):
    if not GEMINI:
        raise HttpErr(503, "GEMINI_API_KEY not configured")
    raw = call(GBASE + model + ":generateContent", json.dumps(payload).encode(),
               {"Content-Type": "application/json", "x-goog-api-key": GEMINI})
    return json.loads(raw)


def wav(pcm, rate=24000):
    hdr = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm))
    return hdr + pcm


def tts(text, voice, lang):
    if not text or len(text) > MAX_TEXT:
        raise HttpErr(400, f"text required, max {MAX_TEXT} chars")
    payload = {"contents": [{"parts": [{"text": text}]}],
               "generationConfig": {"responseModalities": ["AUDIO"],
                                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice or "Kore"}}}}}
    last = None
    for m in TTS_MODELS:
        try:
            res = gemini(m, payload)
            part = res["candidates"][0]["content"]["parts"][0]["inlineData"]
            audio = base64.b64decode(part["data"])
            if audio[:4] == b"RIFF":
                return audio
            rate = 24000
            if "rate=" in part.get("mimeType", ""):
                rate = int(part["mimeType"].split("rate=")[1].split(";")[0])
            return wav(audio, rate)
        except HttpErr as e:
            last = e
            if e.code != 429 and e.code != 502:
                raise
        except (KeyError, IndexError):
            last = HttpErr(502, "tts: no audio in response")
    raise last


def multipart(fields, fname, fbytes, ctype):
    b = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{fname}"\r\n'
            f'Content-Type: {ctype}\r\n\r\n').encode() + fbytes + f"\r\n--{b}--\r\n".encode()
    return out, f"multipart/form-data; boundary={b}"


def stt(audio, fname, ctype, lang):
    if not GROQ:
        raise HttpErr(503, "GROQ_API_KEY not configured")
    fields = {"model": "whisper-large-v3-turbo", "response_format": "json"}
    if lang:
        fields["language"] = lang
    body, ct = multipart(fields, fname, audio, ctype)
    raw = call("https://api.groq.com/openai/v1/audio/transcriptions", body,
               {"Content-Type": ct, "Authorization": "Bearer " + GROQ, "User-Agent": "free-ai-gateway/1"})
    return json.loads(raw).get("text", "").strip()


def tesseract(img):
    with tempfile.NamedTemporaryFile(suffix=".img") as f:
        f.write(img)
        f.flush()
        try:
            r = subprocess.run(["tesseract", f.name, "stdout", "-l", LANGS, "tsv"],
                               capture_output=True, timeout=45)
        except subprocess.TimeoutExpired:
            raise HttpErr(504, "tesseract timeout")
    if r.returncode:
        raise HttpErr(422, "tesseract could not read the image")
    lines, confs, cur, key = [], [], [], None
    for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        k = c[2:5]
        if key is not None and k != key:
            lines.append(" ".join(cur)); cur = []
        key = k
        cur.append(c[11])
        if float(c[10]) >= 0:
            confs.append(float(c[10]))
    if cur:
        lines.append(" ".join(cur))
    return "\n".join(lines), (sum(confs) / len(confs) if confs else 0.0)


def gemini_ocr(img, mime):
    res = gemini(VISION_MODEL, {"contents": [{"parts": [
        {"text": "Transcribe all text in this image verbatim, preserving line breaks and "
                 "tables (use Markdown tables). Output only the transcription."},
        {"inlineData": {"mimeType": mime, "data": base64.b64encode(img).decode()}}]}]})
    try:
        return "".join(p.get("text", "") for p in res["candidates"][0]["content"]["parts"]).strip()
    except (KeyError, IndexError):
        raise HttpErr(502, "gemini: no text in response")


def ocr(img, mime, engine):
    if engine == "gemini":
        return gemini_ocr(img, mime), "gemini", None
    text, conf = tesseract(img)
    if engine == "auto" and (conf < 75 or len(text.strip()) < 5 or "|" in text or "\t" in text):
        try:
            return gemini_ocr(img, mime), "gemini", conf
        except HttpErr:
            pass  # fall back to tesseract result
    return text, "tesseract", conf


def search(q, backend):
    if backend == "perplexity":
        if not PPLX:
            raise HttpErr(503, "PERPLEXITY_API_KEY not configured")
        raw = call("https://api.perplexity.ai/chat/completions",
                   json.dumps({"model": "sonar", "messages": [{"role": "user", "content": q}]}).encode(),
                   {"Content-Type": "application/json", "Authorization": "Bearer " + PPLX})
        j = json.loads(raw)
        srcs = [{"title": u, "url": u} for u in j.get("citations", [])]
        return j["choices"][0]["message"]["content"], srcs
    for i, m in enumerate(SEARCH_MODELS):
        try:
            res = gemini(m, {"contents": [{"parts": [{"text": q}]}], "tools": [{"google_search": {}}]})
            break
        except HttpErr as e:
            if e.code != 429 or i == len(SEARCH_MODELS) - 1:
                raise
    try:
        cand = res["candidates"][0]
        ans = "".join(p.get("text", "") for p in cand["content"]["parts"]).strip()
    except (KeyError, IndexError):
        raise HttpErr(502, "gemini: no answer")
    srcs = [{"title": c["web"].get("title", ""), "url": c["web"].get("uri", "")}
            for c in cand.get("groundingMetadata", {}).get("groundingChunks", []) if "web" in c]
    return ans, srcs


def langs():
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=10).stdout.decode()
        have = set(out.split()[1:]) if out else set()
    except Exception:
        have = set()
    want = [l for l in ("spa", "eng") if l in have]
    return "+".join(want) or "eng"


LANGS = langs()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "free-ai"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        got = self.headers.get("Authorization", "")
        return bool(TOKEN) and hmac.compare_digest(got.encode(), ("Bearer " + TOKEN).encode())

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self.close_connection = True
            raise HttpErr(413, f"body too large (max {MAX_BODY} bytes)")
        return self.rfile.read(n)

    def file_part(self, raw, names):
        """Return (bytes, filename, ctype, fields) from multipart or raw body."""
        ct = self.headers.get("Content-Type", "")
        q = parse_qs(urlparse(self.path).query)
        fields = {k: v[0] for k, v in q.items()}
        if ct.startswith("multipart/"):
            msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + raw)
            data = None
            for p in msg.iter_parts():
                n = p.get_param("name", header="content-disposition")
                if n in names:
                    data = (p.get_payload(decode=True), p.get_filename() or "file", p.get_content_type())
                elif n:
                    fields[n] = p.get_content().strip() if p.get_content_type().startswith("text/") else ""
            if not data:
                raise HttpErr(400, "missing file field")
            return (*data, fields)
        if not raw:
            raise HttpErr(400, "empty body")
        return raw, "file", ct.split(";")[0] or "application/octet-stream", fields

    def route(self, method):
        t0 = time.time()
        path = urlparse(self.path).path
        code = 500
        try:
            if path == "/health" and method == "GET":
                code = 200
                return self.send(200, {"ok": True, "tesseract_langs": LANGS,
                                       "backends": {"gemini": bool(GEMINI), "groq": bool(GROQ), "perplexity": bool(PPLX)}})
            if not self.authed():
                code = 401
                self.close_connection = True
                return self.send(401, {"error": "unauthorized"})
            if method != "POST" or path not in ("/tts", "/stt", "/ocr", "/search"):
                code = 404
                return self.send(404, {"error": "not found"})
            raw = self.body()
            if path in ("/tts", "/search"):
                try:
                    j = json.loads(raw or b"{}")
                except ValueError:
                    raise HttpErr(400, "invalid JSON")
                if path == "/tts":
                    out = tts(j.get("text", ""), j.get("voice"), j.get("lang"))
                    code = 200
                    return self.send(200, out, "audio/wav")
                q = (j.get("q") or "").strip()
                if not q or len(q) > 1000:
                    raise HttpErr(400, "q required, max 1000 chars")
                ans, srcs = search(q, j.get("backend", "gemini"))
                code = 200
                return self.send(200, {"answer": ans, "sources": srcs})
            data, fname, ctype, f = self.file_part(raw, ("audio", "file", "image"))
            if path == "/stt":
                code = 200
                return self.send(200, {"text": stt(data, fname, ctype, f.get("lang"))})
            if not ctype.startswith("image/"):
                if data[:4] == b"\x89PNG": ctype = "image/png"
                elif data[:3] == b"\xff\xd8\xff": ctype = "image/jpeg"
                else: raise HttpErr(415, "image/* required")
            engine = f.get("engine", "tesseract")
            if engine not in ("tesseract", "gemini", "auto"):
                raise HttpErr(400, "engine must be tesseract|gemini|auto")
            text, eng, conf = ocr(data, ctype, engine)
            code = 200
            return self.send(200, {"text": text, "engine": eng, "confidence": conf})
        except HttpErr as e:
            code = e.code
            self.send(e.code, {"error": e.msg})
        except Exception as e:
            code = 500
            self.send(500, {"error": "internal error"})
        finally:
            print(f"{method} {path} {code} {int((time.time()-t0)*1000)}ms", flush=True)

    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")


if __name__ == "__main__":
    print(f"listening {BIND}:{PORT} tesseract={LANGS}", flush=True)
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()
