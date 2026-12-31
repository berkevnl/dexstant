import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from dexstant import accounts, openrouter
from dexstant.api_models import OpenRouterModel
from dexstant.steps import ModelError, NoPicture

STEP = '{"action":"click","id":3,"text":null}'
MSG = [{"content": "sistem"}, {"content": "hedef"}]
CAT = {"a/x:free": {"schema": True, "reasoning": True}, "b/y:free": {"schema": False, "reasoning": False}}


def visit(url, **query):
    try:
        urllib.request.urlopen(url + "?" + urllib.parse.urlencode(query), timeout=5).read()
    except urllib.error.HTTPError:
        pass


def browser(*visits):
    """Sahte tarayıcı: giriş adresini açar, verilen cevaplarla geri döner."""
    def open_page(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        open_page.asked = q
        threading.Thread(target=lambda: [visit(q["callback_url"], **{k: q["state"] if v == "STATE" else v for k, v in x.items()}) for x in visits], daemon=True).start()
    return open_page


def test_login_exchanges_code_with_secret_verifier():
    sent = []
    page = browser({"code": "sahte", "state": "yanlis"}, {"code": "kod", "state": "STATE"})
    key = openrouter.login(open_page=page, exchange=lambda path, body: sent.append(body) or {"key": "gizli"}, wait=5)
    assert key == "gizli" and [b["code"] for b in sent] == ["kod"]  # başkasının yolladığı kod kabul edilmez
    assert sent[0]["code_verifier"] not in json.dumps(page.asked)


@pytest.mark.parametrize("visits", [[{"error": "access_denied"}], []])
def test_login_that_is_not_finished_is_an_error(visits):
    with pytest.raises(ModelError):
        openrouter.login(open_page=browser(*visits), exchange=None, wait=1)


def test_login_can_be_cancelled():
    c = threading.Event()
    c.set()
    with pytest.raises(ModelError):
        openrouter.login(c, open_page=lambda url: None)


@pytest.mark.parametrize("model, content, schema", [("a/x:free", STEP, True), ("b/y:free", f"Tabii:\n```json\n{STEP}\n```", False)])
def test_every_model_gives_one_step(monkeypatch, model, content, schema):
    monkeypatch.setattr(openrouter, "catalog", lambda: CAT)
    seen = []
    m = OpenRouterModel("gizli", model, post=lambda *a: seen.append(a) or {"choices": [{"message": {"content": content}}]})
    assert m([MSG[0], {"content": "hedef", "image": b"png"}]) == ("click", {"id": 3})
    url, headers, body, _ = seen[0]
    assert ("response_format" in body) == schema and "gizli" not in url + json.dumps(body)
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("code, text", [(401, "Yeniden giriş"), (402, "bakiye"), (429, "Ücretsiz istek")])
def test_errors_tell_what_to_do(monkeypatch, code, text):
    monkeypatch.setattr(openrouter, "catalog", lambda: CAT)
    with pytest.raises(ModelError, match=text):
        OpenRouterModel("k", "a/x:free", post=lambda *a: {"error": {"code": code, "message": "x"}})(MSG)


@pytest.mark.parametrize("code, kept", [(401, False), (429, True)])
def test_sign_in_is_kept_unless_rejected(monkeypatch, tmp_path, code, kept):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    keys, why = {}, []
    monkeypatch.setattr(accounts, "save_key", keys.__setitem__)
    monkeypatch.setattr(accounts, "load_key", keys.get)
    monkeypatch.setattr(accounts, "delete_key", lambda p: keys.pop(p))
    monkeypatch.setattr(openrouter, "login", lambda cancel: "gizli")

    def fail(self, messages):
        raise ModelError("olmadı", code)
    monkeypatch.setattr(OpenRouterModel, "__call__", fail)
    assert not accounts.connect("openrouter", tell=why.append)
    assert ("openrouter" in keys) == kept and why == ["Bağlanamadı: olmadı"] and accounts.load() == {}


def test_busy_provider_is_tried_again(monkeypatch):
    monkeypatch.setattr(openrouter, "catalog", lambda: CAT)
    monkeypatch.setattr(OpenRouterModel, "pauses", (0.01, 0.01))
    answers = [{"error": {"code": 503, "message": "Provider returned error"}}, {"choices": [{"message": {"content": STEP}}]}]
    assert OpenRouterModel("k", "a/x:free", post=lambda *a: answers.pop(0))(MSG) == ("click", {"id": 3})
    tries = []
    with pytest.raises(ModelError, match="sağlayıcısı şu an"):
        OpenRouterModel("k", "a/x:free", post=lambda *a: tries.append(1) or {"error": {"code": 503, "message": "x"}})(MSG)
    assert len(tries) == 3


def test_used_up_quota_is_not_retried(monkeypatch):
    monkeypatch.setattr(openrouter, "catalog", lambda: CAT)
    tries = []
    with pytest.raises(ModelError):
        OpenRouterModel("k", "a/x:free", post=lambda *a: tries.append(1) or {"error": {"code": 429, "message": "x"}})(MSG)
    assert len(tries) == 1


def test_model_name_and_remaining_requests(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(openrouter, "catalog", lambda: {openrouter.DEFAULT: {"title": "Nemotron 3.5 Super VL"}})
    monkeypatch.setattr(openrouter, "left", lambda key: 7)
    monkeypatch.setattr(accounts, "load_key", lambda p: "k")
    assert accounts.model_now() is None
    accounts.save("openrouter", None)
    assert accounts.model_now() == {"provider": "openrouter", "id": openrouter.DEFAULT, "title": "Nemotron 3.5 Super VL", "left": 7}
    accounts.save("openrouter", "openai/gpt-6-luna")
    assert accounts.model_now()["title"] == "GPT-6 Luna" and accounts.model_now()["left"] is None
    assert [accounts.model_title(p) for p in ("chatgpt", "claude", "gemini")] == ["GPT-6.1 Terra", "Claude Haiku 5.5", "Gemini 3.8 Flash"]


def test_refused_picture_is_reported_and_not_sent_again(monkeypatch):
    monkeypatch.setattr(openrouter, "catalog", lambda: CAT)
    monkeypatch.setattr(OpenRouterModel, "pauses", (0.01, 0.01))
    tries = []

    def post(url, headers, body, timeout):
        tries.append(1)
        picture = isinstance(body["messages"][1]["content"], list)
        return {"error": {"code": 503, "message": "x"}} if picture else {"choices": [{"message": {"content": STEP}}]}
    m = OpenRouterModel("k", "a/x:free", post=post)
    shot = [MSG[0], {"content": "hedef", "image": b"png"}]
    for _ in range(2):
        with pytest.raises(NoPicture):
            m(shot)
    assert len(tries) == 2 and not m.watches and m(MSG) == ("click", {"id": 3})
