"""İnternet üzerinden, API anahtarıyla bağlanan modeller: OpenAI, Claude, Gemini ve OpenRouter."""
import base64
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from . import openrouter, store
from .steps import SCHEMA, ModelError, NoPicture, to_call


def _post(url, headers, body, timeout):
    """body None ise yalnızca okur (GET)."""
    req = urllib.request.Request(url, None if body is None else store.body(body), {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        why = {400: "istek kabul edilmedi", 403: "bu anahtarın izni yok", 404: "model bulunamadı",
               429: "kullanım sınırı doldu"}.get(e.code, "sunucu hatası")
        busy = False
        try:
            data = json.load(e)
            error = (data[0] if isinstance(data, list) else data)["error"]  # Google hatayı liste içinde yollayabiliyor
            if isinstance(error, str):  # Ollama yalnızca metin yollar
                detail = error[:200]
            else:
                busy = "upstream" in str((error.get("metadata") or {}).get("limit_source", ""))  # kullanıcının hakkı değil, sağlayıcının ortak havuzu dolu
                detail = error["message"][:200]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError):
            detail = ""
        if e.code == 401 or "API key not valid" in detail:  # Google geçersiz anahtara 400 döndürür
            raise ModelError("API anahtarı geçersiz. Anahtarı denetleyip yeniden gir.", e.code) from e
        err = ModelError(f"{why} ({e.code}). {detail}".strip(), e.code)
        err.wait = e.headers.get("Retry-After") if e.headers else None
        err.busy = busy
        raise err from e
    except (OSError, ValueError) as e:
        raise ModelError("Modele ulaşılamadı. Bağlantını denetle.") from e


class ApiModel:
    default_model = ""
    timeout = 45
    watches = True  # her kararda ekran görüntüsü alır
    web = False  # kendi internet araması var mı
    searches = False  # bu istekte arama açık
    scale = None  # noktaları hangi ölçekte verir: None piksel, 1000 ise 0-1000

    def __init__(self, key: str, model: str | None = None, cancel: threading.Event | None = None, post=_post):
        self.key, self.model, self.cancel, self.post = key, model or self.default_model, cancel or threading.Event(), post

    def warm_up(self): ...
    def close(self): ...

    def request(self, system, user) -> tuple[str, dict, dict]:
        raise NotImplementedError

    @staticmethod
    def models(key, fetch) -> list[dict]:
        """Bu anahtarla kullanılabilen, ekranı görebilen modeller: [{id}], yeniden eskiye."""
        return []

    def add_web(self, body):
        """Sunucunun kendi aramasını açar; ne zaman arayacağına model karar verir."""
        body["tools"] = [{"type": "web_search"}]

    def add_image(self, body, b64, careful=True):
        """Görüntüyü ekler; careful ise modeli daha dikkatli düşünmeye ayarlar."""
        raise NotImplementedError

    def read(self, data) -> str:
        raise NotImplementedError

    def __call__(self, messages):
        url, headers, body = self.request(messages[0]["content"], messages[1]["content"])
        if messages[1].get("image"):
            self.add_image(body, base64.b64encode(messages[1]["image"]).decode(), not messages[1].get("glance"))
        from .agent import system_prompt, web_on
        self.searches = web_on(self)
        if self.searches:
            self.add_web(body)
        try:
            data = self._wait(url, headers, body, 180 if messages[1].get("image") or self.searches else self.timeout)
        except ModelError as e:
            if not self.searches or e.code != 400:
                raise
            self.web = False  # bu model ya da hesap aramayı kabul etmiyor: arama olmadan sürer
            return self([{**messages[0], "content": system_prompt(self)}, *messages[1:]])
        if data is None:
            return "geçersiz", {}
        try:
            return to_call(self.read(data))
        except (KeyError, TypeError, AttributeError) as e:
            raise ModelError("Beklenmeyen bir cevap geldi.") from e

    def _wait(self, url, headers, body, timeout):
        """Cevap; durdurulursa None."""
        box: queue.Queue = queue.Queue()

        def work():
            try:
                box.put(self.post(url, headers, body, timeout))
            except Exception as e:
                box.put(e)
        threading.Thread(target=work, daemon=True).start()
        while True:  # beklerken Esc işlesin
            try:
                data = box.get(timeout=0.05)
                break
            except queue.Empty:
                if self.cancel.is_set():
                    return None
        if isinstance(data, Exception):
            raise data
        return data


class OpenAIModel(ApiModel):
    web = True
    default_model = "gpt-6.1-terra"

    def request(self, system, user):
        return "https://api.openai.com/v1/responses", {"Authorization": f"Bearer {self.key}"}, {
            "model": self.model, "instructions": system, "input": [{"role": "user", "content": [{"type": "input_text", "text": user}]}],
            "store": False, "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_schema", "name": "adim", "strict": True, "schema": SCHEMA}}}

    def add_image(self, body, b64, careful=True):
        if careful:
            body["reasoning"]["effort"] = "medium"
        body["input"][0]["content"].append({"type": "input_image", "image_url": f"data:image/jpeg;base64,{b64}", "detail": "original"})  # noktalar için küçültülmesin

    def read(self, data):
        return "".join(c["text"] for item in data["output"] if item["type"] == "message" for c in item["content"] if c["type"] == "output_text")

    @staticmethod
    def models(key, fetch):
        # Listede yetenek yazmıyor: adı düz sürüm ya da sürüm-tür olan, ayrıntılı görüntü alan (5.4 ve sonrası) modeller
        found = fetch("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"})["data"]
        return [{"id": m["id"]} for m in found if (v := re.fullmatch(r"gpt-(\d+)(?:\.(\d+))?(?:-(?:astra|sol|terra|luna))?", m["id"])) and (int(v[1]), int(v[2] or 0)) >= (5, 4)]


class ClaudeModel(ApiModel):
    web = True
    default_model = "claude-haiku-5-5"

    @staticmethod
    def models(key, fetch):
        found = fetch("https://api.anthropic.com/v1/models?limit=100", {"x-api-key": key, "anthropic-version": "2026-10-21"})["data"]
        can = lambda m, *names: all(((m.get("capabilities") or {}).get(n) or {}).get("supported") for n in names)
        return [{"id": m["id"], "title": m["display_name"].removeprefix("Claude ")} for m in found if can(m, "image_input", "structured_outputs", "effort")]

    def request(self, system, user):
        return "https://api.anthropic.com/v1/messages", {"x-api-key": self.key, "anthropic-version": "2026-10-21"}, {
            "model": self.model, "max_tokens": 2048, "system": system, "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}}

    def add_image(self, body, b64, careful=True):
        if careful:
            body["max_tokens"], body["output_config"]["effort"] = 16000, "medium"
        text = body["messages"][0]["content"]
        body["messages"][0]["content"] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}}, {"type": "text", "text": text}]

    def add_web(self, body):
        # Arama cevabı kaynak gösterir ve metni parçalara böler: katı şema yerine yazılı biçim kullanılır
        from .codex import FORMAT
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
        body["max_tokens"] = max(8000, body["max_tokens"])
        body["output_config"].pop("format")
        body["system"] += FORMAT

    def read(self, data):
        return "".join(b["text"] for b in data["content"] if b["type"] == "text")


class GeminiModel(ApiModel):
    web = True
    default_model = "gemini-3.8-flash"
    scale = 1000

    @staticmethod
    def models(key, fetch):
        found = fetch("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", {"x-goog-api-key": key})["models"]
        ids = [m["name"].removeprefix("models/") for m in found if "generateContent" in m.get("supportedGenerationMethods", [])]
        ids = [i for i in ids if (v := re.match(r"gemini-(\d+)", i)) and int(v[1]) >= 3 and not re.search(r"image|tts|audio|live|embed|robot|computer|latest|-\d{2,}", i)]
        return [{"id": i} for i in sorted(ids, key=lambda i: [float(n) for n in re.findall(r"\d+(?:\.\d+)?", i)[:1]], reverse=True)]

    def request(self, system, user):
        return "https://generativelanguage.googleapis.com/v1beta/interactions", {"x-goog-api-key": self.key}, {
            "model": self.model, "system_instruction": system, "input": user, "store": False,
            "generation_config": {"thinking_level": "low"},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": SCHEMA}}

    def add_image(self, body, b64, careful=True):
        if careful:
            body["generation_config"]["thinking_level"] = "medium"
        body["input"] = [{"type": "image", "mime_type": "image/jpeg", "data": b64}, {"type": "text", "text": body["input"]}]

    def add_web(self, body):
        body["tools"] = [{"type": "google_search"}]

    def read(self, data):
        return "".join(c.get("text", "") for s in data["steps"] if s["type"] == "model_output" for c in s["content"])


class OpenRouterModel(ApiModel):
    default_model = openrouter.DEFAULT
    pauses = (1.5, 4)  # sağlayıcı o an yoğunsa yeniden denemeden önce beklenen süreler, sn
    blind = 0.0  # sağlayıcı görüntü almıyorsa bu ana kadar görüntüsüz çalışılır

    @property
    def watches(self):
        return time.monotonic() >= self.blind

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.scale = None if self.model.startswith(("anthropic/", "openai/")) else 1000

    def request(self, system, user):
        can = openrouter.catalog().get(self.model, {})
        body = {"model": self.model, "max_tokens": 4000}
        if can.get("schema"):
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "adim", "strict": True, "schema": SCHEMA}}
        else:
            system += "\n\nCevabın yalnızca şu şemaya uyan tek bir JSON nesnesi olsun, başka hiçbir şey yazma:\n" + json.dumps(SCHEMA, ensure_ascii=False)
        if can.get("reasoning"):
            body["reasoning"] = {"effort": "low"}
        body["messages"] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return openrouter.SITE + "/api/v1/chat/completions", {"Authorization": f"Bearer {self.key}"}, body

    def add_image(self, body, b64, careful=True):
        body["max_tokens"] = 16000
        if careful and "reasoning" in body:
            body["reasoning"]["effort"] = "medium"
        text = body["messages"][1]["content"]
        body["messages"][1]["content"] = [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]

    def read(self, data):
        if "error" in data:  # sağlayıcı hatası 200 ile de gelebiliyor
            raise ModelError(str(data["error"].get("message", ""))[:200], data["error"].get("code"))
        text = data["choices"][0]["message"]["content"] or ""
        return text[text.find("{"):text.rfind("}") + 1]  # şemasız modeller JSON'un çevresine yazı ekleyebiliyor

    def __call__(self, messages):
        picture = bool(messages[1].get("image"))
        if picture and not self.watches:
            raise NoPicture("Bu modelin sağlayıcısı şu an ekran görüntüsü almıyor.", 503)
        for pause in (*self.pauses[:1 if picture else None], None):
            try:
                return super().__call__(messages)
            except ModelError as e:
                told = getattr(e, "wait", None) or ""
                told = float(told) if told.replace(".", "", 1).isdigit() else None
                again = pause is not None and (e.code in (502, 503) and (told or 0) <= 10 or e.code == 429 and (told is not None and told <= 10 or told is None and getattr(e, "busy", False)))
                if not again and picture and e.code in (502, 503):
                    self.blind = time.monotonic() + 300
                    raise NoPicture("Bu modelin sağlayıcısı şu an ekran görüntüsü almıyor.", e.code) from e
                if not again:
                    raise self._explain(e) from e
                if self.cancel.wait(max(pause, told or 0)):
                    return "geçersiz", {}

    def _explain(self, e):
        busy = "Bu modelin sağlayıcısı şu an cevap vermiyor. Biraz sonra yeniden dene ya da başka model seç."
        why = {502: busy, 503: busy, 401: "OpenRouter girişi geçersiz. Yeniden giriş yap.", 402: "OpenRouter bakiyen bu model için yetersiz. Ücretsiz bir model seç ya da bakiye yükle.",
               404: "Bu model şu an kullanılamıyor. Başka model seç ya da OpenRouter gizlilik ayarını denetle.",
               429: "Ücretsiz istek hakkın doldu ya da model çok yoğun. Biraz bekle ya da başka model seç." if self.model.endswith(":free") and not getattr(e, "busy", False)
               else "Model çok yoğun. Biraz bekle ya da başka model seç."}.get(e.code)
        return ModelError(why, e.code, getattr(e, "busy", False)) if why else e
