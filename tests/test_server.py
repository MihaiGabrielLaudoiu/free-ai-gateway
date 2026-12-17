#!/usr/bin/env python3
"""Unit tests for the free-ai gateway (stdlib only, no network)."""
import base64
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gateway"))

import server  # noqa: E402

TOKEN = "test-token"


def gemini_audio_response(pcm=b"\x01\x00\x02\x00", rate=24000):
    return json.dumps({
        "candidates": [{
            "content": {
                "parts": [{
                    "inlineData": {
                        "data": base64.b64encode(pcm).decode(),
                        "mimeType": f"audio/L16; rate={rate}",
                    }
                }]
            }
        }]
    }).encode()


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved = {
            name: getattr(server, name)
            for name in ("TOKEN", "GEMINI", "GROQ", "PPLX", "MAX_BODY", "LANGS")
        }
        server.TOKEN = TOKEN
        server.GEMINI = "test-gemini-key"
        server.GROQ = "test-groq-key"
        server.PPLX = "test-pplx-key"
        server.LANGS = "eng"
        server.MAX_BODY = 1024 * 1024
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        for name, value in cls._saved.items():
            setattr(server, name, value)

    def request(self, method, path, body=None, headers=None, auth=True):
        hdrs = dict(headers or {})
        if auth:
            hdrs.setdefault("Authorization", f"Bearer {TOKEN}")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=body,
            headers=hdrs,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read()
            status, resp_headers = exc.code, dict(exc.headers)
            exc.close()
            return status, resp_headers, body

    def post_json(self, path, payload, **kwargs):
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        headers.update(kwargs.pop("headers", {}))
        return self.request("POST", path, body=body, headers=headers, **kwargs)

    def test_health(self):
        code, _, body = self.request("GET", "/health", auth=False)
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["tesseract_langs"], "eng")
        self.assertEqual(data["backends"], {"gemini": True, "groq": True, "perplexity": True})

    def test_auth_required(self):
        code, _, body = self.post_json("/tts", {"text": "hola"}, auth=False)
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(body)["error"], "unauthorized")

    def test_unknown_route(self):
        code, _, body = self.post_json("/nope", {})
        self.assertEqual(code, 404)
        self.assertEqual(json.loads(body)["error"], "not found")

    def test_tts_returns_wav(self):
        with mock.patch.object(server, "call", return_value=gemini_audio_response()) as call:
            code, headers, body = self.post_json("/tts", {"text": "hola", "voice": "Kore"})
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("Content-Type"), "audio/wav")
        self.assertTrue(body.startswith(b"RIFF"))
        self.assertEqual(body[8:12], b"WAVE")
        self.assertEqual(len(body), 44 + 4)
        self.assertIn(":generateContent", call.call_args.args[0])

    def test_tts_validates_text(self):
        code, _, body = self.post_json("/tts", {"text": ""})
        self.assertEqual(code, 400)
        self.assertIn("text required", json.loads(body)["error"])

    def test_stt_multipart(self):
        body, ctype = server.multipart(
            {"lang": "en"}, "clip.wav", b"RIFF....WAVE", "audio/wav"
        )
        with mock.patch.object(server, "call", return_value=b'{"text": " hello world "}') as call:
            code, _, raw = self.request(
                "POST", "/stt", body=body, headers={"Content-Type": ctype}
            )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw), {"text": "hello world"})
        self.assertIn("api.groq.com", call.call_args.args[0])

    def test_stt_missing_groq_key(self):
        body, ctype = server.multipart(
            {"lang": "en"}, "clip.wav", b"RIFF....WAVE", "audio/wav"
        )
        with mock.patch.object(server, "GROQ", ""):
            code, _, raw = self.request(
                "POST", "/stt", body=body, headers={"Content-Type": ctype}
            )
        self.assertEqual(code, 503)
        self.assertIn("GROQ_API_KEY", json.loads(raw)["error"])

    def test_ocr_tesseract(self):
        with mock.patch.object(server, "tesseract", return_value=("Hello OCR", 92.5)) as ocr:
            code, _, raw = self.request(
                "POST", "/ocr", body=b"\x89PNG\r\n\x1a\nfake",
                headers={"Content-Type": "image/png"},
            )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw), {"text": "Hello OCR", "engine": "tesseract", "confidence": 92.5})
        ocr.assert_called_once()

    def test_ocr_gemini_engine(self):
        with mock.patch.object(server, "gemini_ocr", return_value="Gemini OCR") as ocr:
            code, _, raw = self.request(
                "POST", "/ocr?engine=gemini", body=b"\xff\xd8\xff\xe0jpeg",
                headers={"Content-Type": "image/jpeg"},
            )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw), {"text": "Gemini OCR", "engine": "gemini", "confidence": None})
        ocr.assert_called_once()

    def test_ocr_rejects_non_image(self):
        code, _, raw = self.request(
            "POST", "/ocr", body=b"plain text", headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(code, 415)
        self.assertIn("image", json.loads(raw)["error"])

    def test_search_gemini(self):
        upstream = json.dumps({
            "candidates": [{
                "content": {"parts": [{"text": "Answer here"}]},
                "groundingMetadata": {
                    "groundingChunks": [{"web": {"title": "Example", "uri": "https://example.com"}}]
                },
            }]
        }).encode()
        with mock.patch.object(server, "call", return_value=upstream):
            code, _, raw = self.post_json("/search", {"q": "what is a gateway?"})
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertEqual(data["answer"], "Answer here")
        self.assertEqual(data["sources"], [{"title": "Example", "url": "https://example.com"}])

    def test_search_perplexity(self):
        upstream = json.dumps({
            "choices": [{"message": {"content": "PPLX answer"}}],
            "citations": ["https://example.org/source"],
        }).encode()
        with mock.patch.object(server, "call", return_value=upstream):
            code, _, raw = self.post_json("/search", {"q": "hello", "backend": "perplexity"})
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertEqual(data["answer"], "PPLX answer")
        self.assertEqual(data["sources"], [{"title": "https://example.org/source", "url": "https://example.org/source"}])

    def test_search_requires_query(self):
        code, _, raw = self.post_json("/search", {"q": "   "})
        self.assertEqual(code, 400)
        self.assertIn("q required", json.loads(raw)["error"])

    def test_scrub_hides_secrets(self):
        with mock.patch.object(server, "GEMINI", "sekret-123"):
            self.assertEqual(server.scrub("bad sekret-123 key"), "bad *** key")

    def test_wav_header(self):
        out = server.wav(b"\x00\x00", rate=24000)
        self.assertEqual(len(out), 46)
        self.assertTrue(out.startswith(b"RIFF"))
        self.assertEqual(out[8:12], b"WAVE")


if __name__ == "__main__":
    unittest.main()
