"""Masaüstü penceresi. Bütün iş Assistant'tadır; burası yalnızca haber taşır."""
import ctypes
import json
import os
import queue
import threading
import time
import webbrowser
from pathlib import Path

import webview

from . import __version__, accounts, claude_code, codex, dil, history, hotkey, local_models, local_voice, memory, openrouter, saved, schedule, speech, store, system, textfilter, update, voiceprint, windows
from .commands import parse
from .steps import ModelError
from .app import Assistant
from .overlay import Overlay
from .notify import APP_ID
from .tray import LOGO, Tray, already_running, wait_closed
from .tray_menu import TrayMenu

PAGE = Path(__file__).parent / "arayuz" / "index.html"


CHAT, WELCOME = (560, 680), (780, 704)  # karşılama: ilk sayfadaki dil listesi aşağı açılınca sığacak yükseklikte


def _corner() -> tuple[int, int]:
    s = webview.screens[0]
    return s.x + s.width - CHAT[0] - 24, s.y + s.height - CHAT[1] - 72


def _fade(window, start, end, seconds):
    """Pencerenin tamamını yavaşça soldurur ya da belirtir."""
    u = windows.user32
    on = ctypes.c_int(1)
    u.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    hwnd = ctypes.c_void_p(window.native.Handle.ToInt64())
    u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x80000)
    began = time.monotonic()
    while True:
        t = min(1.0, (time.monotonic() - began) / seconds) if on.value else 1.0
        u.SetLayeredWindowAttributes(hwnd, 0, round(start + (end - start) * t), 2)
        if t == 1:
            break
        time.sleep(0.012)
    if end == 255:
        u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) & ~0x80000)


class Api:
    """Sayfanın çağırabildiği işlevler. Altçizgili alanlar sayfaya açılmaz."""

    def __init__(self, assistant: Assistant, events: queue.Queue):
        self._assistant, self._events, self._window, self._ready = assistant, events, None, threading.Event()
        self._light, self._picked = False, None  # sayfanın rengi; tepsiden seçilen model
        self._keys = self._layer = self._updater = None  # kısayollar, ekran katmanı, güncelleme

    def ready(self):
        self._ready.set()

    def version(self):
        return __version__

    def update(self):
        """Üstteki Güncelle düğmesi."""
        self._updater.start()

    def awake(self):
        """Kullanıcı yazmaya başladı."""
        self._assistant.awake()

    def first_time(self):
        return self._assistant.teaching

    def start(self):
        """Karşılama bitti: pencere sohbet boyutunda sağ alta geçer."""
        accounts.set_language(dil.current)
        accounts.set_welcomed()
        self._assistant.graduate()
        _fade(self._window, 255, 0, 0.17)
        self._window.hide()
        self._window.resize(*CHAT)
        self._window.move(*_corner())

    def practise(self, on):
        """Karşılamada deneme sayfasına girildi ya da çıkıldı."""
        self._assistant.practise(on is True)

    def language(self):
        return dil.current

    def set_language(self, language):
        accounts.set_language(str(language))

    def theme(self):
        return accounts.theme()

    def set_theme(self, chosen):
        accounts.set_theme(str(chosen))

    def show_theme(self, light):
        """Sayfanın şu anki rengi; üstteki gösterge ona uyar."""
        self._light = light is True
        if self._layer:
            self._layer.send("light", light is True)

    def appear(self):
        self._window.show()
        _fade(self._window, 0, 255, 0.24)

    def submit(self, text):
        return self._assistant.submit(str(text)[:2000])

    def answer(self, yes):
        self._assistant.answer(yes is True)

    def stop(self):
        self._assistant.stop()

    def clear_marks(self):
        """Ekrandaki çizim ve yazıları modele sormadan hemen siler."""
        self._assistant.clear_marks()

    def talk(self):
        self._assistant.talk()

    def set_mic(self, on):
        if on is True and not textfilter.wake_phrase:
            return self._assistant.emit("notice", "Önce Ayarlar'dan seslenme sözünü yaz.")
        accounts.set_sound("wake", on is True)
        self._assistant.set_mic(on is True)

    def sound(self):
        """Ayarlar > Ses."""
        person = self._assistant.person
        return {**accounts.sound(), "mics": self._assistant.microphones(), "person": bool(person), "person_mic": person["mic"] if person else None, "gpu": self._assistant.gpu_state()}

    def gpu_download(self):
        self._assistant.download_gpu()

    def gpu_cancel(self):
        self._assistant.stop_gpu.set()

    def enrol(self, on):
        """Sesini tanıtmayı başlatır ya da bırakır."""
        self._assistant.enrol(on is True)

    def forget_person(self):
        """Kayıtlı ses izini siler; herkesin sesi yeniden dinlenir."""
        self._assistant.enrol(False)
        voiceprint.forget()
        self._assistant.person_changed()

    def set_sound(self, name, value):
        self._assistant.set_sound(str(name), value)

    def shortcuts(self):
        keys = self._keys
        return {"names": keys.names, "custom": list(keys.custom)} if keys else None

    def wake_phrase(self):
        return textfilter.wake_phrase

    def set_wake_phrase(self, text):
        """Kullanıcının seçtiği seslenme sözü; boşsa seslenerek açılmaz. Olmuyorsa nedenini döndürür."""
        text = " ".join(str(text or "").split())
        problem = text and (textfilter.wake_problem(text) or (parse(text) or parse(textfilter._name(text)[1])) and "command")
        if problem:
            return problem
        textfilter.set_wake(text)
        accounts.set_sound("phrase", textfilter.wake_phrase or None)
        self._assistant.set_mic(bool(text) and accounts.sound()["wake"])
        return ""

    def read_shortcut(self, on):
        """Ayarlarda yeni tuşlar okunurken eski kısayollar çalışmaz."""
        if self._keys:
            self._keys.pause(on is True)

    def set_shortcut(self, which, name=None):
        out = self._keys.set(str(which), None if name is None else str(name)) if self._keys else "bad"
        if not out:
            accounts.set_shortcuts(self._keys.custom)
        return out

    def jobs(self):
        return saved.jobs()

    def save_job(self, job_id, phrase, goal, steps):
        """Kayıtlı işin düzenlenmişini yazar; olmuyorsa nedenini döndürür."""
        return saved.update(str(job_id), phrase, goal, str(steps or ""))

    def delete_job(self, job_id):
        saved.delete(str(job_id))

    def memory(self):
        return memory.read()

    def set_memory(self, text):
        memory.write(text)

    def timed(self):
        """Zamanlanmış işler ve Windows'la birlikte açılma seçeneği (kaynaktan çalışırken None)."""
        return {"jobs": [{**j, "result": dil.say(j.get("result") or "")} for j in schedule.jobs()], "autostart": system.autostart()}

    def save_timed(self, job):
        """Ekler ya da değiştirir; olmuyorsa nedenini döndürür."""
        problem = schedule.save(job if isinstance(job, dict) else {})[0]
        self._assistant.clock.set()
        return problem

    def switch_timed(self, job_id, on):
        problem = schedule.switch(str(job_id), on is True)
        self._assistant.clock.set()
        return problem

    def delete_timed(self, job_id):
        schedule.delete(str(job_id))

    def run_timed(self, job_id):
        return self._assistant.run_now(str(job_id))

    def set_autostart(self, on):
        system.set_autostart(on is True)
        return system.autostart()

    def test_mic(self, on):
        self._assistant.test_mic(on is True)

    def sound_settings(self):
        os.startfile("ms-settings:sound")

    def resume(self):
        self._assistant.resume_job()

    def history(self):
        """İş geçmişi. Uygulamanın kendi cevapları seçili dilde okunur."""
        return [{**j, "reply": dil.say(j.get("reply") or "")} for j in history.items()]

    def delete_history(self, item_id):
        history.delete(str(item_id))

    def clear_history(self):
        history.clear()

    def keep_history(self, item_id):
        """Geçmişteki işi kayıtlı işlere ekler; olmuyorsa nedenini döndürür."""
        job = history.get(str(item_id))
        return saved.add(" ".join(job["goal"].split())[:saved.LONGEST["phrase"]], job["goal"], job.get("steps") or ()) if job else "gone"

    def repeat_history(self, item_id):
        return self._assistant.repeat(str(item_id))

    def set_web(self, on):
        accounts.set_web(on is True)

    def set_switches(self, on):
        accounts.set_switches(on is True)

    def set_asks(self, on):
        accounts.set_asks(on is True)

    def models(self):
        """Seçim ekranı: donanım, yerel modeller, seçili olan ve süren indirme."""
        return {**local_models.options(), "current": accounts.load(), "downloading": self._assistant.downloading, "router_default": openrouter.DEFAULT, "ask": accounts.asks(), "web": accounts.web(), "switch": accounts.switches(), "lists": {**{p: models() for p, models in accounts.ACCOUNT_LISTS.items()}, **{p: accounts.key_models(p) for p in accounts.KEYED}}, "codex": codex.installed(), "claude_code": bool(claude_code.exe()), "claude_found": claude_code.found(), "claude_login": accounts.claude_login(), "known": accounts.known(), "last": accounts.last(), "ids": {p: accounts.model_id(p, m) for p, m in {**dict.fromkeys(accounts.PROVIDERS), **accounts.last()}.items()},
                "speech": {**accounts.voice(), "title": local_voice.TITLE, "size": round(local_voice.TOTAL / 1e9, 1), "voices": local_voice.VOICES, "percent": self._assistant.voice_percent}, "keys": {p: bool(accounts.load_key(p)) for p in (*accounts.KEYED, "openrouter")}}

    def account_models(self, provider):
        """Hesabın ya da API anahtarının modelleri; bilinmiyorsa sorulur."""
        try:
            if provider in accounts.KEYED:
                return accounts.key_models(provider, load_now=True) or []
            return accounts.ACCOUNT_LISTS[provider](load_now=True) or [] if provider in accounts.ACCOUNT_LISTS else []
        except (ModelError, OSError):
            return []

    def router(self):
        """OpenRouter modelleri ve bugün kalan ücretsiz istek; internetten geldiği için ayrı istenir."""
        key = accounts.load_key("openrouter")
        return openrouter.options(key) if key else None

    def router_privacy(self):
        webbrowser.open(openrouter.PRIVACY_PAGE)

    def use(self, provider, model=None, key=None):
        """key: API anahtarı girildiyse; Windows Kimlik Bilgileri'nde saklanır, hiçbir yere yazdırılmaz."""
        if provider in accounts.PROVIDERS:
            return self._assistant.connect(provider, model, str(key)[:400] if key else None)

    def claude_login(self, way, model=None):
        """Claude Code'un hesabı mı, bilgisayarda kayıtlı girişi mi kullanacağı; seçilince bağlanır."""
        if way in ("account", "own"):
            accounts.set_claude_login(way)
            return self._assistant.connect("claude_code", model)

    def voice_connect(self, key):
        """ElevenLabs anahtarını dener, çalışıyorsa saklar; olmuyorsa nedenini döndürür."""
        key = str(key or "").strip()[:400]
        try:
            found = speech.voices(key)
            if not found:
                raise ModelError("Seçtiğin ses ElevenLabs hesabında kullanılamıyor. Başka bir ses seç.")
            accounts.save_key("elevenlabs", key)
        except (ModelError, OSError, ValueError) as e:
            return dil.say(str(e) if isinstance(e, ModelError) else "API anahtarı geçersiz. Anahtarı denetleyip yeniden gir.")
        if accounts.voice()["id"] not in {v["id"] for v in found}:
            accounts.set_voice("id", found[0]["id"])
        accounts.set_voice("engine", "elevenlabs")
        accounts.set_voice("on", True)
        self._assistant.voice_trouble = ""
        return ""

    def voice_download(self):
        self._assistant.download_voice()

    def voice_cancel(self):
        self._assistant.stop_voice_download.set()

    def voice_remove(self):
        """Yerel ses modelini bilgisayardan siler."""
        self._assistant.hush.set()
        local_voice.remove()

    def voice_terms(self):
        webbrowser.open(local_voice.TERMS)

    def voice_options(self):
        """Hesaptaki sesler ve kalan karakter; internetten geldiği için ayrı istenir."""
        key = accounts.load_key("elevenlabs")
        if not key:
            return None
        try:
            return {"voices": speech.voices(key), "left": speech.left(key), "problem": ""}
        except ModelError as e:
            return {"voices": [], "left": None, "problem": dil.say(str(e))}

    def set_voice(self, name, value):
        accounts.set_voice(str(name), value)
        self._assistant.voice_trouble = ""

    def voice_test(self):
        return dil.say(self._assistant.try_voice())

    def voice_forget(self):
        self._assistant.hush.set()
        accounts.delete_key("elevenlabs")

    def get_key(self, provider):
        if provider == "elevenlabs":
            webbrowser.open(speech.KEY_PAGE)
        elif provider in accounts.KEYED:
            webbrowser.open(accounts.PROVIDERS[provider][3])

    def download(self, model):
        self._assistant.download(str(model))

    def cancel_download(self):
        self._assistant.stop_download.set()

    def get_codex(self):
        webbrowser.open(codex.INSTALL_PAGE)

    def get_claude_code(self):
        webbrowser.open("https://claude.com/claude-code")

    def get_ollama(self):
        webbrowser.open(local_models.DOWNLOAD_PAGE)

    def minimize(self):
        self._window.minimize()

    def close(self):
        """Arayüz kapanır, Dexstant tepside çalışmayı sürdürür. Çıkış tepsi menüsündedir."""
        self._assistant.enrol(False)
        self._window.hide()


def _pump(api: Api, layer: Overlay):
    """Olayları sırayla sayfaya iletir."""
    api._ready.wait(20)
    while True:
        kind, data = api._events.get()
        try:
            layer.send(kind, data)
            if api._picked and (kind == "notice" or kind == "model" and data and data["id"] == api._picked):  # arayüz kapalı: sonuç göstergede görünsün
                layer.send("picked", data if kind == "notice" else f"{dil.say('Model:')} {data['title']}")
                api._picked = None
        except Exception as e:  # gösterge çizilemedi; sohbet yine de sürsün
            store.log(f"Gösterge: {type(e).__name__}: {e}")
        if kind == "paint":
            kind, data = "marks", data["kind"] != "erase"
        try:
            api._window.evaluate_js(f"dexstant({json.dumps(kind)}, {json.dumps(data, ensure_ascii=True)})")
        except Exception as e:
            if api._window.events.closed.is_set():
                return
            store.log(f"Sayfa: {type(e).__name__}: {e}")  # tek bir olay yüzünden pencere donup kalmasın


def run(mic=None, log=store.log, after=None, quiet=False, updated=False):
    """quiet: Windows başlattı, kullanıcı açmadı. updated: güncelleme yeni açtı, eskisi kapanıyor."""
    if updated:
        wait_closed()
    if already_running():
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # görev çubuğunda Python değil Dexstant görünsün
    events: queue.Queue = queue.Queue()
    assistant = Assistant(mic, log=log, emit=lambda kind, data=None: events.put((kind, data)))
    assistant.can_paint = True
    api = Api(assistant, events)
    textfilter.set_wake(accounts.sound()["phrase"])
    assistant.mic_on = bool(textfilter.wake_phrase)
    light = accounts.theme() == "light" or accounts.theme() == "system" and windows.light_apps()
    first = assistant.teaching = not accounts.welcomed()
    s, (w, h) = webview.screens[0], WELCOME if first else CHAT
    x, y = (s.x + (s.width - w) // 2, s.y + (s.height - h) // 2) if first else _corner()
    api._window = webview.create_window(
        "Dexstant", str(PAGE), js_api=api, width=w, height=h, x=x, y=y,
        min_size=(340, 420), frameless=True, easy_drag=False, background_color="#E8EDEE" if light else "#1E2529",
        hidden=quiet and not first and bool(accounts.load()))  # kullanıcı açtıysa pencere sağ altta görünür, Windows başlattıysa yalnızca üstteki gösterge

    def show():
        assistant.awake()
        api._window.show()
        api._window.restore()

    def open_chat():
        """Bildirime tıklanınca: cevap sohbette, ayarlar açıksa kapanır."""
        show()
        assistant.emit("chat")

    def flip():
        """Arayüz kısayolu: pencere öndeyse kapatır, değilse açıp yazı kutusuna geçer."""
        if windows.own_in_front() and not assistant.teaching and not assistant.practising:
            assistant.enrol(False)
            return api._window.hide()
        show()
        assistant.emit("write")

    def mic():
        """Mikrofon kısayolu: iş ya da dinleme sürerken susturur; beklerken "Hey Dexstant" dinlemesini kapatır, açar."""
        if assistant.session or assistant.listener.busy:
            assistant.mute()
        elif assistant.ears and not assistant.teaching:
            api.set_mic(not assistant.mic_on)

    def changed(names):
        rows.keys = names
        assistant.emit("keys", names)

    layer = api._layer = Overlay(assistant.toggle, assistant.mute, assistant.resume_job)
    layer.send("light", light)
    api._light = light
    layer.send("quiet", first)

    def settings(models=False):
        show()
        assistant.emit("settings", models)  # True: modeller; ya da bölümün adı

    assistant.show_part = settings

    def pick(provider, model):
        api._picked = accounts.model_id(provider, model)
        if not assistant.connect(provider, model):
            api._picked = None
    rows = TrayMenu(assistant, show, settings, pick, api.set_mic, lambda: api._window.destroy())
    tray = Tray(show, rows.main, lambda: api._light, open_chat)
    rows.changed = lambda: tray.popup and tray.popup.refresh()

    def busy():
        return assistant.listener.busy or assistant.listener.recording or assistant.speaking or bool(assistant.downloading) or assistant.voice_percent is not None or bool(assistant.enrolling)

    api._updater = update.Updater(lambda kind, data: assistant.emit(kind, {**data, "why": dil.say(data["why"])} if "why" in data else data), busy, lambda: api._window.destroy())

    def start():
        system.refresh_autostart()
        threading.Thread(target=_pump, args=(api, layer), daemon=True).start()
        api._keys = hotkey.Hotkeys({"talk": assistant.hotkey, "window": flip, "mute": mic}, accounts.shortcuts(), changed)
        threading.Thread(target=assistant.run, daemon=True).start()
        threading.Thread(target=assistant.watch_clock, daemon=True).start()
        threading.Thread(target=api._updater.look, daemon=True).start()
        threading.Thread(target=local_models.hardware, daemon=True).start()  # seçim ekranı beklemesin
        if after:
            after(api)
    webview.start(start, icon=str(LOGO))
    tray.remove()
    assistant.stop()
