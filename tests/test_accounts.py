import pytest
from dexstant.steps import to_call


@pytest.mark.parametrize("reply,call", [
    ('{"action":"click","id":3,"text":null}', ("click", {"id": 3})),
    ('{"action":"type_text","id":2,"text":"selam"}', ("type_text", {"id": 2, "text": "selam"})),
    ('{"action":"open_app","id":null,"text":"spotify"}', ("open_app", {"name": "spotify"})),
    ('{"action":"done","id":null,"text":"Bitti"}', ("done", {"message": "Bitti"})),
    ('{"action":{"type":"done"},"text":"tamam"}', ("done", {"message": "tamam"})), ('{"action":{"type":"click","id":3}}', ("click", {"id": 3})), ('{"action":{"x":1}}', ("geçersiz", {})),
    ('bozuk', ("geçersiz", {})), ('[]', ("geçersiz", {})), ('', ("geçersiz", {})),
])
def test_reply_becomes_one_step(reply, call):
    assert to_call(reply) == call


import json
import threading
import time

from dexstant import accounts
from dexstant.api_models import ClaudeModel, GeminiModel
from dexstant.steps import ModelError

STEP = '{"action":"click","id":3,"text":null}'
MSG = [{"content": "sistem"}, {"content": "hedef"}]


@pytest.mark.parametrize("cls,data", [
    (ClaudeModel, {"content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": STEP}]}),
    (GeminiModel, {"steps": [{"type": "thought", "signature": "x"}, {"type": "model_output", "content": [{"type": "text", "text": STEP}]}]}),
])
def test_api_models_read_one_step_and_keep_key_out_of_url(cls, data):
    seen = []
    m = cls("gizli", post=lambda *a: seen.append(a) or data)
    assert m(MSG) == ("click", {"id": 3})
    url, headers, body, _ = seen[0]
    assert "gizli" not in url + json.dumps(body) and "gizli" in headers.values()


def test_unexpected_answer_is_a_readable_error():
    with pytest.raises(ModelError):
        ClaudeModel("k", post=lambda *a: {"garip": 1})(MSG)


def test_cancel_does_not_wait_for_network():
    c = threading.Event()
    threading.Timer(0.1, c.set).start()
    t = time.perf_counter()
    ClaudeModel("k", cancel=c, post=lambda *a: time.sleep(3))(MSG)
    assert time.perf_counter() - t < 1


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


def test_choice_is_remembered_and_can_change(home):
    assert accounts.load() == {}
    accounts.save("claude", None)
    accounts.save("gemini", "x")
    assert accounts.load() == {"provider": "gemini", "model": "x"}


def test_broken_or_unknown_settings_mean_not_connected(home):
    accounts.save("chatgpt", None)
    for bad in ("{", "[]", '{"provider":"baska"}'):
        accounts._settings_path().write_text(bad, encoding="utf-8")
        assert accounts.load() == {}


def test_failed_connection_is_not_saved(home, monkeypatch):
    class Bad:
        def __call__(self, m): raise ModelError("olmadı")
        def close(self): ...
    saved = []
    monkeypatch.setattr(accounts, "make", lambda *a, **k: Bad())
    monkeypatch.setattr(accounts, "save_key", lambda *a: saved.append(a))
    assert accounts.connect("claude", ask_key=lambda q: "k") is False
    assert accounts.load() == {} and not saved


def test_key_roundtrip_in_windows_store():
    try:
        accounts.save_key("deneme-testi", "gizli-ğ")
        assert accounts.load_key("deneme-testi") == "gizli-ğ"
    finally:
        accounts.delete_key("deneme-testi")
    assert accounts.load_key("deneme-testi") is None


def test_default_connection_never_asks_for_a_key(home, monkeypatch):
    class Good:
        def __call__(self, m): return "done", {}
        def close(self): ...
    monkeypatch.setattr(accounts, "codex_login", lambda: True)
    monkeypatch.setattr(accounts, "make", lambda *a, **k: Good())
    assert accounts.connect(ask=lambda q: "", ask_key=lambda q: pytest.fail("anahtar soruldu"))
    assert accounts.load()["provider"] == "chatgpt"


def test_skipping_or_failed_login_connects_nothing(home, monkeypatch):
    monkeypatch.setattr(accounts, "codex_login", lambda: False)
    assert not accounts.connect(ask=lambda q: "h")
    assert not accounts.connect(ask=lambda q: "")
    assert accounts.load() == {}


def test_every_model_sends_the_same_rules_steps_and_picture():
    from dexstant.local_models import OllamaModel
    from dexstant.steps import SCHEMA
    for cls, args in ((ClaudeModel, ("k",)), (GeminiModel, ("k",)), (OllamaModel, ())):
        seen = []
        m = cls(*args, post=lambda *a: seen.append(a) or {})
        with pytest.raises(ModelError):
            m([{"content": "KURALLAR"}, {"content": "HEDEF", "image": b"resim"}])
        body = json.dumps(seen[0][2], ensure_ascii=False)
        assert "KURALLAR" in body and "HEDEF" in body and "cmVzaW0=" in body and json.dumps(SCHEMA, ensure_ascii=False) in body, cls.__name__


def test_asking_is_off_until_turned_on_and_survives_model_change(home):
    assert not accounts.asks()
    accounts.set_asks(True)
    accounts.save("claude", None)
    assert accounts.asks() and accounts.load() == {"provider": "claude", "model": None}
    accounts.set_asks(False)
    assert not accounts.asks() and accounts.load()["provider"] == "claude"


def test_connected_accounts_are_remembered_when_switching(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert accounts.known() == [] and not accounts.welcomed()
    accounts.save("chatgpt", None)
    accounts.save("ollama", "x")
    accounts.set_welcomed()
    assert set(accounts.known()) == {"chatgpt", "ollama"} and accounts.welcomed() and accounts.load()["provider"] == "ollama"


def test_returning_to_chatgpt_skips_trial_and_keeps_last_models(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    accounts.save("chatgpt", None)
    accounts.save("openrouter", "a/b")
    monkeypatch.setattr(accounts, "codex_login", lambda: True)
    monkeypatch.setattr(accounts, "make", lambda *a, **k: 1 / 0)
    assert accounts.connect("chatgpt") and accounts.load()["provider"] == "chatgpt"
    assert accounts.last() == {"chatgpt": None, "openrouter": "a/b"}


def test_sound_settings_are_kept_and_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert accounts.sound() == {"mic": None, "wake": True, "only_me": True, "phrase": None, "chime": "soft", "pause": "normal", "sense": "normal"}
    for name, value in (("mic", "Mikrofon (X)"), ("wake", False), ("pause", "long"), ("pause", "sonsuz"), ("sense", None), ("only_me", False), ("only_me", "evet"), ("başka", 1)):
        accounts.set_sound(name, value)
    assert accounts.sound() == {"mic": "Mikrofon (X)", "wake": False, "only_me": False, "phrase": None, "chime": "soft", "pause": "long", "sense": "normal"}
    accounts.set_sound("mic", None)
    assert accounts.sound()["mic"] is None


from dexstant.api_models import OpenAIModel


def test_openai_key_model_sends_picture_and_reads_step():
    seen = []
    m = OpenAIModel("gizli", post=lambda *a: seen.append(a) or {"output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": [{"type": "output_text", "text": STEP}]}]})
    assert m([{"content": "KURALLAR"}, {"content": "HEDEF", "image": b"resim"}]) == ("click", {"id": 3})
    url, headers, body, _ = seen[0]
    assert "gizli" not in url + json.dumps(body) and headers["Authorization"] == "Bearer gizli" and body["store"] is False
    assert body["instructions"] == "KURALLAR" and body["input"][0]["content"][1]["image_url"].endswith("cmVzaW0=")


LISTS = {
    "openai": {"data": [{"id": i} for i in ("gpt-6.3-astra", "gpt-6.1-terra", "gpt-5.6-luna", "gpt-5.1", "gpt-4o", "gpt-6.1-terra-audio", "gpt-image-2", "text-embedding-3")]},
    "claude": {"data": [{"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5", "capabilities": {k: {"supported": True} for k in ("image_input", "structured_outputs", "effort")}},
                        {"id": "claude-eski", "display_name": "Claude Eski", "capabilities": {"image_input": {"supported": True}, "structured_outputs": {"supported": False}, "effort": {"supported": False}}}]},
    "gemini": {"models": [{"name": f"models/{i}", "supportedGenerationMethods": ["generateContent"]} for i in ("gemini-3.8-flash", "gemini-4-carbon", "gemini-3-flash-image", "gemini-2.5-flash", "gemini-3.8-flash-tts")]
               + [{"name": "models/gemini-embedding-3", "supportedGenerationMethods": ["embedContent"]}]},
}


@pytest.mark.parametrize("provider,want", [("openai", ["gpt-6.3-astra", "gpt-6.1-terra", "gpt-5.6-luna"]), ("claude", ["claude-haiku-5-5"]), ("gemini", ["gemini-4-carbon", "gemini-3.8-flash"])])
def test_key_lists_only_models_that_can_do_the_job(home, monkeypatch, provider, want):
    asked = []
    monkeypatch.setattr(accounts, "_catalogs", {})
    monkeypatch.setattr(accounts, "load_key", lambda p: "gizli")
    monkeypatch.setattr(accounts, "_post", lambda url, headers, body, timeout: asked.append((url, body)) or LISTS[provider])
    assert accounts.key_models(provider) is None and not asked  # kendiliğinden internete sorulmaz
    assert [m["id"] for m in accounts.key_models(provider, load_now=True)] == want and all(m["title"] for m in accounts.key_models(provider))
    accounts.key_models(provider, load_now=True)
    assert len(asked) == 1 and asked[0][1] is None and "gizli" not in asked[0][0]


def test_account_and_key_live_side_by_side(home, monkeypatch):
    class Good:
        def __call__(self, m): return "done", {}
        def close(self): ...
    kept = {}
    monkeypatch.setattr(accounts, "make", lambda *a, **k: Good())
    monkeypatch.setattr(accounts, "save_key", kept.__setitem__)
    monkeypatch.setattr(accounts, "codex_login", lambda: True)
    assert accounts.connect("chatgpt") and accounts.connect("openai", key=" sk ")
    assert kept == {"openai": "sk"} and set(accounts.known()) == {"chatgpt", "openai"}
    assert accounts.connect("chatgpt") and accounts.load()["provider"] == "chatgpt"


def test_theme_is_remembered_and_unknown_values_are_ignored():
    assert accounts.theme() == "system"
    accounts.set_theme("light")
    accounts.set_theme("mor")
    assert accounts.theme() == "light"


@pytest.mark.parametrize("there,said", [(False, "Codex kurulu değil. ChatGPT hesabını bağlamak için önce Codex'i kurmalısın."), (True, "Giriş tamamlanmadı.")])
def test_failed_chatgpt_login_says_why(home, monkeypatch, there, said):
    why = []
    monkeypatch.setattr(accounts, "codex_login", lambda: False)
    monkeypatch.setattr(accounts, "codex_installed", lambda: there)
    assert not accounts.connect("chatgpt", tell=why.append) and why == [said]
