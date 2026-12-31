"""Kullanıcının bağladığı yapay zekâ hesabı. Seçim ayar dosyasında, API anahtarı Windows Kimlik Bilgileri Yöneticisi'nde durur."""
import ctypes
import getpass
import json
import os
import re
from ctypes import wintypes
from pathlib import Path

from . import antigravity, claude_code, dil, local_models, local_voice, openrouter, store
from .antigravity import AntigravityModel
from .api_models import ClaudeModel, GeminiModel, OpenAIModel, OpenRouterModel, _post
from .claude_code import ClaudeCodeModel
from .codex import CodexModel
from .codex import catalog as codex_catalog
from .codex import installed as codex_installed
from .codex import login as codex_login
from .local_models import OllamaModel, title_of
from .steps import ModelError

PROVIDERS = {
    "chatgpt": ("ChatGPT", "aboneliğinle, Codex üzerinden", CodexModel, None),
    "ollama": ("Yerel model", "Ollama ile bilgisayarında", OllamaModel, None),
    "claude_code": ("Claude", "Claude Code'daki girişinle", ClaudeCodeModel, None),
    "claude": ("Claude API", "API anahtarıyla, kullandıkça öde", ClaudeModel, "https://platform.claude.com"),
    "antigravity": ("Gemini", "Google hesabınla, Antigravity üzerinden", AntigravityModel, None),
    "openai": ("OpenAI API", "API anahtarıyla, kullandıkça öde", OpenAIModel, "https://platform.openai.com/api-keys"),
    "gemini": ("Gemini API", "API anahtarıyla", GeminiModel, "https://aistudio.google.com/apikey"),
    "openrouter": ("OpenRouter", "tarayıcıdan giriş, ücretsiz modeller de var", OpenRouterModel, openrouter.SITE + "/settings/keys"),
}
CLOSED = ("antigravity",)  # yeni bağlantıya kapalı: Google'ın koşulları bu kullanıma izin verdiğini açıkça söylemiyor. Önceden bağlanmış olan sürdürür
KEYED = ("openai", "claude", "gemini")  # yalnızca API anahtarıyla çalışanlar


def _settings_path() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "ayarlar.json"


def load() -> dict:
    """{'provider': ..., 'model': ...}; hesap seçilmemişse boş."""
    d = _read()
    return {"provider": d["provider"], "model": d.get("model")} if d.get("provider") in PROVIDERS else {}


def _read() -> dict:
    with store.lock:
        try:
            d = json.loads(_settings_path().read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}


def _write(**changes):
    with store.lock:  # aynı anda değişen iki ayar birbirini silmesin
        store.write(_settings_path(), json.dumps({**_read(), **changes}, ensure_ascii=False))


def save(provider: str, model: str | None):
    _write(provider=provider, model=model, known=sorted({*known(), provider}), last={**last(), provider: model})


def last() -> dict:
    """Her hesapta en son kullanılan model; o hesaba dönünce yine o seçilir."""
    d = _read()
    return {**({d["provider"]: d.get("model")} if d.get("provider") else {}), **(d.get("last") or {})}


def known() -> list[str]:
    """Daha önce bağlanmış hesaplar: yeniden giriş istemeden seçilebilir."""
    d = _read()
    return [p for p in PROVIDERS if p in (d.get("known") or []) or p == d.get("provider")]


def load_language():
    """Seçilmiş dili, seçilmemişse Windows'un dilini kullanır."""
    dil.use(_read().get("language") or dil.system_language())


def set_language(language: str):
    if language in dil.LANGUAGES:
        dil.use(language)
        _write(language=language)


THEMES = ("system", "light", "dark")


def theme() -> str:
    """Arayüzün rengi; system ise Windows'un ayarı izlenir."""
    chosen = _read().get("theme")
    return chosen if chosen in THEMES else "system"


def set_theme(chosen: str):
    if chosen in THEMES:
        _write(theme=chosen)


def welcomed() -> bool:
    """Karşılama ekranı tamamlandı mı?"""
    return _read().get("welcomed") is True


def set_welcomed():
    _write(welcomed=True)


def claude_login() -> str:
    """Claude Code'un kullanacağı giriş: "account", "own" ya da henüz seçilmediyse boş."""
    way = _read().get("claude_login")
    return way if way in ("account", "own") else ""


def set_claude_login(way: str):
    if way in ("account", "own") and way != claude_login():
        _write(claude_login=way)
        claude_code._catalog, claude_code.untested = None, True  # modeller girişe göre değişir


def asks() -> bool:
    """Silme, gönderme gibi adımlardan önce sorulsun mu? Kullanıcı açmadıysa sorulmaz."""
    return _read().get("ask") is True


def set_asks(on: bool):
    _write(ask=bool(on))


def web() -> bool:
    """Model kendi internet aramasını kullanabilsin mi? Kullanıcı açmadıysa kullanamaz."""
    return _read().get("web") is True


def set_web(on: bool):
    _write(web=bool(on))


def switches() -> bool:
    """Kullanım hakkı dolunca iş bağlı başka bir modelle sürsün mü? Kullanıcı kapatmadıysa sürer."""
    return _read().get("switch") is not False


def set_switches(on: bool):
    _write(switch=bool(on))


SOUND = {"chime": ("soft", "off", "loud"), "pause": ("normal", "short", "long"), "sense": ("normal", "low", "high")}  # ilk değer varsayılan


def sound() -> dict:
    """Ses ayarları. mic: seçilen mikrofonun adı, None ise Windows'un varsayılanı. only_me: ses tanıtılmışsa yalnızca o dinlensin."""
    d = _read().get("sound")
    d = d if isinstance(d, dict) else {}
    return {"mic": d["mic"] if isinstance(d.get("mic"), str) else None, "wake": d.get("wake") is not False, "only_me": d.get("only_me") is not False, "phrase": d["phrase"] if isinstance(d.get("phrase"), str) else None,
            **{k: d[k] if d.get(k) in allowed else allowed[0] for k, allowed in SOUND.items()}}


def set_sound(name: str, value):
    if name in SOUND and value in SOUND[name] or name in ("wake", "only_me") and isinstance(value, bool) or name in ("mic", "phrase") and (value is None or isinstance(value, str)):
        _write(sound={**sound(), name: value})


def voice() -> dict:
    """Sesli yanıt ayarı. engine: okuyan ("elevenlabs", "local" ya da None); id, local_id: seçilen sesler; key: anahtar kayıtlı mı; local: yerel model inmiş mi."""
    d = _read().get("voice")
    d = d if isinstance(d, dict) else {}
    key, local = bool(load_key("elevenlabs")), local_voice.installed()
    engine = d.get("engine")
    if engine not in ("elevenlabs", "local"):
        engine = "elevenlabs" if key else "local" if local else None
    return {"on": d.get("on") is not False, "engine": engine, "id": d["id"] if isinstance(d.get("id"), str) else None,
            "local_id": d["local_id"] if d.get("local_id") in local_voice.VOICES else local_voice.VOICES[0], "key": key, "local": local}


def set_voice(name: str, value):
    """Seçilen kullanılamaz olursa ötekine kendiliğinden geçilmez: yerel ses seçiliyken metin buluta gitmesin."""
    if name == "on" and isinstance(value, bool) or name == "id" and isinstance(value, str) or name == "engine" and value in ("elevenlabs", "local") or name == "local_id" and value in local_voice.VOICES:
        d = _read().get("voice")
        _write(voice={**(d if isinstance(d, dict) else {}), name: value})


def shortcuts() -> dict:
    """Kullanıcının değiştirdiği kısayollar; değiştirmediyse boş."""
    d = _read().get("shortcuts")
    return {k: v for k, v in d.items() if isinstance(v, str)} if isinstance(d, dict) else {}


def set_shortcuts(chosen: dict):
    _write(shortcuts=chosen)


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("BlobSize", wintypes.DWORD), ("Blob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
_adv.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
_adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_adv.CredFree.argtypes = [ctypes.c_void_p]


def save_key(provider: str, key: str):
    raw = key.encode()
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    cred = _CREDENTIAL(Type=1, TargetName=f"Dexstant/{provider}", BlobSize=len(raw), Blob=buf, Persist=2, UserName=provider)
    if not _adv.CredWriteW(ctypes.byref(cred), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def load_key(provider: str) -> str | None:
    p = ctypes.POINTER(_CREDENTIAL)()
    if not _adv.CredReadW(f"Dexstant/{provider}", 1, 0, ctypes.byref(p)):
        return None
    try:
        return ctypes.string_at(p.contents.Blob, p.contents.BlobSize).decode()
    finally:
        _adv.CredFree(p)


def delete_key(provider: str):
    _adv.CredDeleteW(f"Dexstant/{provider}", 1, 0)


def label() -> str | None:
    """Arayüzde görünen ad; bağlı model yoksa None."""
    s = load()
    if not s:
        return None
    return title_of(s.get("model")) if s["provider"] == "ollama" else PROVIDERS[s["provider"]][0]


def model_id(provider: str, model=None) -> str:
    """Kullanılan modelin kimliği; seçilmemişse o hesabın varsayılanı."""
    return model or PROVIDERS[provider][2].default_model or ""


def model_title(provider: str, model=None) -> str:
    """Kullanılan modelin tam adı."""
    id = model_id(provider, model)
    if provider == "ollama":
        return title_of(id)
    if provider == "openrouter" and id in (known_models := openrouter.catalog()):
        return known_models[id]["title"]
    if provider == "antigravity":
        id = id.replace("gemini-4-", "gemini-")  # Google'ın kullandığı ad: Gemini Hydrogen
    words = re.sub(r"(?<=\d)-(?=\d)", ".", id.split("/")[-1].split(":")[0]).replace("gpt-", "GPT~").split("-")
    return " ".join(w[:1].upper() + w[1:] for w in words).replace("~", "-")


def chatgpt_models(load_now=False) -> list[dict] | None:
    """Bağlı ChatGPT hesabının modelleri; henüz bilinmiyorsa None."""
    found = codex_catalog(load_now) if "chatgpt" in known() else None
    return None if found is None else [{**m, "title": model_title("chatgpt", m["id"])} for m in found]


def gemini_models(load_now=False) -> list[dict] | None:
    """Antigravity'deki Google hesabının modelleri; henüz bilinmiyorsa None."""
    found = antigravity.catalog(load_now) if "antigravity" in known() else None
    return None if found is None else [{**m, "title": model_title("antigravity", m["id"])} for m in found]


def claude_models(load_now=False) -> list[dict] | None:
    """Claude Code'daki hesabın modelleri; henüz bilinmiyorsa None."""
    return claude_code.catalog(load_now) if "claude_code" in known() else None


ACCOUNT_LISTS = {"chatgpt": chatgpt_models, "antigravity": gemini_models, "claude_code": claude_models}  # modelleri hesaptan gelenler
_catalogs = {}  # (hesap, anahtar) → modeller; anahtar değişince yeniden sorulur


def key_models(provider, load_now=False) -> list[dict] | None:
    """API anahtarıyla kullanılabilen modeller; henüz sorulmadıysa None. Varsayılan model hep listededir."""
    key = load_key(provider)
    if not key:
        return None
    if load_now and (provider, key) not in _catalogs:
        cls = PROVIDERS[provider][2]
        try:
            _catalogs[provider, key] = cls.models(key, lambda url, headers: _post(url, headers, None, 15))
        except (KeyError, TypeError, AttributeError) as e:
            raise ModelError("Beklenmeyen bir cevap geldi.") from e
    if (found := _catalogs.get((provider, key))) is None:
        return None
    needed = [i for i in dict.fromkeys((model_id(provider), model_id(provider, last().get(provider)))) if i not in {m["id"] for m in found}]
    return [{**m, "title": m.get("title") or model_title(provider, m["id"])} for m in ([{"id": i} for i in needed] + found)]


def ready() -> list[str]:
    """Yeniden giriş istemeden geçilebilen hesaplar, kullanılan başta."""
    now = load().get("provider")
    return sorted((p for p in known() if p not in (*KEYED, "openrouter") or load_key(p)), key=lambda p: p != now)


def choices(provider: str, load_now=False) -> list[dict] | None:
    """Hesabın seçilebilecek modelleri: {id, title, on}. Liste henüz bilinmiyorsa None; load_now ile sorulur."""
    if provider == "ollama":
        have = local_models.installed() or []
        found = [{"id": id, "title": title} for id, title, _ in local_models.CATALOG if id in have]
    elif provider == "openrouter":
        found = openrouter.listed(load_now)
    else:
        found = ACCOUNT_LISTS[provider](load_now) if provider in ACCOUNT_LISTS else key_models(provider, load_now)
    s = load()
    return None if not found else [{"id": m["id"], "title": m["title"], "on": s.get("provider") == provider and model_id(**s) == m["id"]} for m in found]


def model_now(s=None) -> dict | None:
    """Yazı kutusunun yanında görünen: modelin tam adı, kimliği ve OpenRouter'da bugün kalan ücretsiz istek. İnternete sorabilir. s: seçilenin yerine geçici çalışan."""
    s = s or load()
    if not s:
        return None
    id = model_id(**s)
    left = openrouter.left(load_key("openrouter") or "") if s["provider"] == "openrouter" and id.endswith(":free") else None
    return {"provider": s["provider"], "id": id, "title": model_title(**s), "left": left}


def make(provider: str, model=None, cancel=None, key=None):
    cls, needs_key = PROVIDERS[provider][2:]
    if not needs_key:
        return cls(model, cancel=cancel)
    key = key or load_key(provider)
    if not key:
        raise ModelError(f"{PROVIDERS[provider][0]} için kayıtlı anahtar yok. dexstant --connect ile bağla.")
    return cls(key, model, cancel=cancel)


def current(cancel=None):
    s = load()
    if not s:
        raise ModelError("Seçili bir yapay zekâ modeli yok.")
    return make(s["provider"], s.get("model"), cancel)


def connect(provider=None, model=None, ask=input, ask_key=getpass.getpass, tell=print, key=None, cancel=None) -> bool:
    """Hesabı sorar, küçük bir istekle dener ve yalnızca çalışırsa kaydeder."""
    if not provider:
        if ask("ChatGPT hesabını bağlamak için Enter'a bas (şimdilik atlamak için h): ").strip():
            print("Hesap bağlanmadı; yalnızca anlık komutlar çalışır.")
            return False
        provider = "chatgpt"
    if provider in CLOSED and provider not in known():
        tell("Gemini bu sürümde Google hesabıyla bağlanmıyor. API anahtarı kullan.")
        return False
    title, _, _, key_page = PROVIDERS[provider]
    if provider == "openrouter":
        key = None
        if not load_key(provider):
            try:
                save_key(provider, openrouter.login(cancel))  # model denemesi olmasa da giriş boşa gitmesin
            except ModelError as e:
                tell(str(e))
                return False
    elif key_page:
        if key is None:
            print(f"{title} API anahtarını buradan alabilirsin: {key_page}")
            key = ask_key("Anahtar (yazarken görünmez, boşsa kayıtlı olan kullanılır): ")
        key = key.strip() or None
    elif provider == "chatgpt" and not codex_login():
        tell("Giriş tamamlanmadı." if codex_installed() else "Codex kurulu değil. ChatGPT hesabını bağlamak için önce Codex'i kurmalısın.")
        return False
    elif provider == "claude_code" and claude_code.exe():
        if not claude_code.login():
            if key is not None:  # arayüz ve tepsi: seçim ayarlarda yapılır
                tell(claude_code.CHOOSE)
                return False
            set_claude_login("own" if ask("Bilgisayarda kayıtlı bir API anahtarı ya da bulut hesabı var; kullanılırsa ücret yazılır. Claude hesabın için Enter'a, kayıtlı giriş için k'ye bas: ").strip().lower() == "k" else "account")
        if claude_code.login() == "account" and not claude_code.signed_in():
            claude_code.open_login()
            tell(claude_code.SIGN_IN)
            return False
    if provider in ACCOUNT_LISTS and provider in known() and not (provider == "claude_code" and claude_code.untested):  # giriş az önce denetlendi, geçiş beklemesin
        save(provider, model)
        return True
    print("Deneniyor…")
    m = None
    try:
        m = make(provider, model, cancel, key=key)
        m([{"role": "system", "content": "Yalnızca done adımını seç."}, {"role": "user", "content": "Bağlantı denemesi. text alanına tamam yaz."}])
    except ModelError as e:
        if provider == "openrouter" and e.code == 401:
            delete_key(provider)  # sonraki denemede yeniden giriş yapılsın
        if provider == "antigravity" and e.code == 401:
            antigravity.open_login()
        if provider == "claude_code" and e.code == 401:
            claude_code.open_login()
        tell(f"Bağlanamadı: {e}")
        return False
    finally:
        if m:
            m.close()
    if key:
        save_key(provider, key)
    if provider == "claude_code":
        claude_code.untested = False
    save(provider, model)
    print(f"{title} bağlandı.")
    return True
