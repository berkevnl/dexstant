"""OpenRouter: tarayıcıdan giriş (PKCE), model listesi ve kalan ücretsiz istek. Kullanıcı anahtar görmez."""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import dil, store
from .steps import ModelError

SITE = "https://openrouter.ai"
PRIVACY_PAGE = SITE + "/settings/privacy"
DEFAULT = "nvidia/nemotron-3.5-super-vl:free"
PAID = ("anthropic/claude-haiku-5.5", "google/gemini-3.8-flash", "openai/gpt-6-luna", "qwen/qwen3.8-flash")
_PAGE = """<!doctype html><html lang="tr"><meta charset="utf-8"><title>Dexstant</title>
<body style="font:18px system-ui;display:grid;place-items:center;height:90vh;color-scheme:light dark"><p>%s</p></body></html>"""


def _json(path, body=None, key=None, timeout=15):
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    with urllib.request.urlopen(urllib.request.Request(SITE + path, body and store.body(body), headers), timeout=timeout) as r:
        return json.load(r)


def login(cancel: threading.Event | None = None, open_page=webbrowser.open, exchange=_json, wait=300) -> str:
    """Tarayıcıda giriş yaptırır, bu uygulamaya özel anahtarı döndürür. Dönüş adresi yalnızca bu bilgisayardır."""
    verifier, state, got = secrets.token_urlsafe(48), secrets.token_urlsafe(16), []
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    class Back(BaseHTTPRequestHandler):
        timeout = 5  # yarım kalan bağlantı girişi kilitlemesin

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            ours = url.path == "/callback" and secrets.compare_digest(q.get("state", "").encode(), state.encode()) and q.get("code")
            denied = url.path == "/callback" and "error" in q
            if ours or denied:
                got.append(q.get("code") if ours else None)
            page = (_PAGE % dil.say(("Giriş tamamlandı. Bu sekmeyi kapatabilirsin." if ours else "Giriş tamamlanmadı."))).encode()
            self.send_response(200 if ours else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a): ...  # kod günlüğe düşmesin

    with HTTPServer(("127.0.0.1", 0), Back) as server:
        server.timeout = 0.2
        open_page(SITE + "/auth?" + urllib.parse.urlencode({
            "callback_url": f"http://localhost:{server.server_port}/callback", "code_challenge": challenge,
            "code_challenge_method": "S256", "state": state, "key_label": "Dexstant"}))
        end = time.monotonic() + wait
        while not got and time.monotonic() < end and not (cancel and cancel.is_set()):
            server.handle_request()
    if not got or not got[0]:
        raise ModelError("OpenRouter girişi tamamlanmadı.")
    try:
        return exchange("/api/v1/auth/keys", {"code": got[0], "code_verifier": verifier, "code_challenge_method": "S256"})["key"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ModelError("OpenRouter girişi onaylanmadı. Yeniden dene.") from e


_cache = (0.0, {})


def catalog() -> dict:
    """Pencere görüntüsünü anlayabilen modeller: {kimlik: bilgi}. Liste herkese açıktır, saatte bir yenilenir."""
    global _cache
    if _cache[1] and time.monotonic() - _cache[0] < 3600:
        return _cache[1]
    try:
        out = {}
        for m in _json("/api/v1/models", timeout=8)["data"]:
            free, can = m["id"].endswith(":free"), m.get("supported_parameters") or []
            if (free or m["id"] in PAID) and not m["id"].startswith("~") and "image" in m["architecture"]["input_modalities"]:
                price = m["pricing"]
                out[m["id"]] = {"id": m["id"], "title": m["name"].split(": ", 1)[-1].replace("(free)", "").strip(), "free": free,
                                "schema": "structured_outputs" in can, "reasoning": "reasoning" in can,
                                "price": [round(float(price[k]) * 1e6, 2) for k in ("prompt", "completion")]}
        _cache = (time.monotonic(), out)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # eldeki eski liste, yoksa boş
    return _cache[1]


def left(key: str) -> int | None:
    """Bugün kalan ücretsiz istek; öğrenilemezse None. Sormak haktan düşmez."""
    try:
        return _json("/api/v1/key", key=key, timeout=8)["data"]["free_model_daily_requests"]["remaining"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def listed(load_now=True) -> list[dict]:
    """Modeller, ücretsizler başta. load_now değilse yalnızca eldeki liste: internet beklenmez."""
    return sorted((catalog() if load_now else _cache[1]).values(), key=lambda m: (not m["free"], m["id"] != DEFAULT, m["title"]))


def options(key: str) -> dict:
    """Seçim ekranı için modeller ve bugün kalan ücretsiz istek (bilinmiyorsa None)."""
    return {"models": listed(), "left": left(key)}
