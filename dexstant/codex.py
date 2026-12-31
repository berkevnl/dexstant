"""ChatGPT hesabıyla çalışan model: resmî Codex programının app-server arayüzünü kullanır.

Giriş bilgilerini Dexstant görmez; `codex login` ile Codex saklar. Codex'in kendi araçları kapatılır,
yalnızca bir sonraki adımı seçmesi istenir. Adımı Dexstant, kendi onay denetiminden geçirerek uygular.
"""
import base64
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path

from . import __version__
from .steps import SCHEMA, SEARCHING, ModelError, OwnTool, remind as reminder, to_call

# Katı şema (outputSchema) kullanılmaz: model metin alanını kapatamayıp anlamsız söz ekliyor ya da sonsuza dek yazıyordu (26 Aralık 2026'da ölçüldü).
FORMAT = """

Cevabın yalnızca tek bir JSON nesnesidir; öncesinde ve sonrasında hiçbir şey yazma. Yalnızca gereken alanları yaz, null ve boş olanları atla.
text alanına yalnızca metnin kendisini yaz; enter gibi tuşları ve özel işaretleri text'e koyma, gerekiyorsa then içinde press_key kullan. Alanlar:
""" + json.dumps(SCHEMA["properties"], ensure_ascii=False)
_ENDLESS = re.compile(r"(.{1,40}?)\1{9,}$", re.S)

OFF = ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "browser_use_external", "computer_use", "in_app_browser",
       "hooks", "multi_agent", "image_generation", "goals", "memories")
PAUSES = (10, 20, 35)  # sn; ölçüldü (26 Aralık 2026): sınır kimi zaman 5, kimi zaman 32 istekten sonra geliyor, en geç bir dakikada kalkıyor
WAITING = "ChatGPT istekleri kısa süre sınırladı, bekleniyor"
TURNS_PER_THREAD = 12  # yeni oturum yaklaşık 2 sn sürüyor; aynı oturum kullanılır ama sonsuza dek büyümez
_BUSY = re.compile(r"\b429\b|too many requests", re.I)  # kısa sürede çok istek; kullanım hakkının dolması değil
_SPENT = re.compile(r"usage limit|quota", re.I)
_ALLOWED_ITEMS = {"userMessage", "agentMessage", "reasoning"}


_catalog: list[dict] | None = None  # hesabın sunduğu modeller; her bağlantıda yenilenir
_loading = threading.Lock()


def usable(models: list) -> list[dict]:
    """Hesabın listesinden Dexstant'ın kullanabildikleri: gizli olmayan, görüntü alan ve gereken düşünme düzeylerini destekleyenler."""
    out = []
    for m in models:
        efforts = {e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts") or []}
        if m.get("model") and not m.get("hidden") and "image" in (m.get("inputModalities") or ["text", "image"]) and {"low", "medium"} <= efforts:
            out.append({"id": m["model"], "about": m.get("description") or "", "fast": any(t.get("id") == "priority" for t in m.get("serviceTiers") or [])})
    return out


def catalog(load=False) -> list[dict] | None:
    """Bağlı hesabın modelleri; henüz bilinmiyorsa None. load: gerekirse Codex'i açıp sorar."""
    if _catalog is None and load:
        with _loading:
            if _catalog is None:
                asker = CodexModel()
                try:
                    asker.warm_up()
                finally:
                    asker.close()
    return _catalog


def _mcp_servers() -> list[str]:
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    try:
        return list(tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {}))
    except (OSError, ValueError):
        return []


INSTALL_PAGE = "https://learn.chatgpt.com/docs/codex/cli#getting-started"


def _exe() -> str | None:
    """OpenAI'ın kurucusu PATH'i değiştirir ama açık duran Dexstant bunu görmez; bu yüzden kurduğu klasöre de bakılır."""
    usual = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
    return shutil.which("codex.cmd") or shutil.which("codex") or (str(usual) if usual.exists() else None)


def installed() -> bool:
    return _exe() is not None


def login() -> bool:
    """Gerekirse ChatGPT giriş sayfasını tarayıcıda açar. Giriş bilgileri Dexstant'tan geçmez."""
    exe = _exe()
    if not exe:
        print(f"Önce Codex gerekiyor: {INSTALL_PAGE}")
        return False
    if subprocess.run([exe, "login", "status"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0:
        return True
    print("Tarayıcıda ChatGPT hesabınla giriş yap…")
    return subprocess.run([exe, "login"], **({} if sys.__stdout__ else {"stdin": subprocess.DEVNULL, "creationflags": subprocess.CREATE_NO_WINDOW})).returncode == 0


class CodexModel:
    web = True  # kendi internet araması var
    watches = True  # her kararda ekran görüntüsü alır
    default_model = "gpt-6.1-terra"

    def __init__(self, model=None, effort="low", cancel: threading.Event | None = None):
        self.model, self.effort, self.cancel = model or self.default_model, effort, cancel or threading.Event()
        self.proc = None
        self._thread, self._turns = None, 0
        self.notify = lambda text: None  # beklerken kullanıcıya nedeni gösterilir
        self.calm = 0.0  # istekler geri çevrildiyse bu ana kadar öncelikli hız istenmez
        self._id = 0
        self.lock = threading.RLock()  # oturum boştayken arka planda hazırlanır

    def _start(self):
        exe = _exe()
        if not exe:
            raise ModelError("Codex kurulu değil. ChatGPT hesabını bağlamak için önce Codex'i kurmalısın.")
        cmd = [exe, "app-server"]
        for f in OFF:
            cmd += ["--disable", f]
        cmd += ["-c", 'web_search="disabled"', "-c", "project_doc_max_bytes=0"]
        for name in _mcp_servers():
            cmd += ["-c", f"mcp_servers.{name}.enabled=false"]
        self.dir = tempfile.mkdtemp(prefix="dexstant-")  # boş klasör: Codex'in okuyacağı proje yok
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.dir,
                                     text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        self.inbox: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.inbox), daemon=True).start()
        self._request("initialize", {"clientInfo": {"name": "dexstant", "title": "Dexstant", "version": __version__}, "capabilities": None})
        self._send({"method": "initialized"})
        account = self._request("account/read", {}).get("account")
        if not account:
            raise ModelError("ChatGPT hesabı bağlı değil. dexstant --connect ile bağla.")
        if any(s.get("tools") for s in self._request("mcpServerStatus/list", {})["data"]):
            raise ModelError("Codex'in ek araçları kapatılamadı, güvenlik için bağlanmadım.")
        global _catalog
        try:
            _catalog = usable(self._request("model/list", {}, timeout=5)["data"])
        except (ModelError, KeyError, TypeError, AttributeError):
            pass  # liste gelmese de seçili model çalışır

    @staticmethod
    def _read(proc, inbox):
        for line in proc.stdout:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                pass
        inbox.put(None)

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise ModelError("Codex bağlantısı koptu.") from e

    def _next(self, deadline):
        while time.monotonic() < deadline:
            try:
                msg = self.inbox.get(timeout=0.05)
            except queue.Empty:
                if self.cancel.is_set():
                    return "cancel"
                continue
            if msg is None:
                raise ModelError("Codex beklenmedik şekilde kapandı.")
            if "id" in msg and "method" in msg:  # Codex bir izin istiyor: hiçbirine izin yok
                self._send({"id": msg["id"], "error": {"code": -32601, "message": "not allowed"}})
                continue
            return msg
        raise ModelError("ChatGPT zamanında cevap vermedi.")

    def _request(self, method, params, timeout=20):
        self._id += 1
        rid = self._id
        self._send({"id": rid, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            msg = self._next(deadline)
            if msg == "cancel":
                time.sleep(0.02)
                continue
            if msg.get("id") == rid:
                if "error" in msg:
                    raise ModelError(f"Codex hatası: {msg['error'].get('message', '')[:200]}")
                return msg["result"]

    def _ensure(self):
        if self.proc is None or self.proc.poll() is not None:
            self.close()
            try:
                self._start()
            except Exception:
                self.close()
                raise

    def warm_up(self):
        with self.lock:
            self._ensure()
        self.end()

    def end(self):
        """İş bitti: sıradaki komut beklemesin diye gerekiyorsa yeni oturum şimdiden açılır (ilk istek yaklaşık 2 sn fazla sürüyor)."""
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self):
        from .agent import system_prompt
        with self.lock:
            system = system_prompt(self)
            if self.proc is None or self.cancel.is_set() or self._thread and self._thread[1] == system and self._turns < TURNS_PER_THREAD - 3:
                return
            self._thread = None
            if time.monotonic() < self.calm:  # istek sayısı sınırlı: hazırlığa harcanmaz
                return
            try:
                self._turn(system, "Hazırlık: hiçbir şey yapma, done seç.")
            except (ModelError, OSError, ValueError, KeyError, AttributeError) as e:  # AttributeError: hazırlanırken kapatıldı
                if _BUSY.search(str(e)):  # bağlantı sağlam, yalnızca yavaşlamak gerekiyor
                    self.calm, self._thread = time.monotonic() + 600, None
                    return
                self.close()  # sonraki komut baştan bağlanır ve nedenini söyler

    def close(self):
        if self.proc:
            if self.proc.poll() is None:  # codex.cmd altındaki asıl süreç de kapansın
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc = None
            self._thread = None
            shutil.rmtree(self.dir, ignore_errors=True)

    def __call__(self, messages):
        with self.lock:
            return self._ask(messages)

    def _ask(self, messages):
        remind, tools, waits = "", 0, 0
        while True:
            self._ensure()
            try:
                return to_call(self._turn(messages[0]["content"], messages[1]["content"] + remind, messages[1].get("image"), messages[1].get("glance")))
            except OwnTool:  # araç çalışmasın diye süreç kapatılır, aynı adım hatırlatmayla yeniden sorulur
                self.close()
                tools, remind = tools + 1, reminder(self._may_search())
                if tools > 2:
                    raise
            except ModelError as e:
                if waits >= len(PAUSES) or not _BUSY.search(str(e)) or self._spent():
                    self._give_up(e)
                self.calm, self._thread = time.monotonic() + 600, None
                self.notify(WAITING)
                if self.cancel.wait(PAUSES[waits]):
                    return "geçersiz", {}
                waits += 1
                self.notify("Düşünüyor")

    def _give_up(self, e):
        """Aşılamayan hata: kullanıcının anlayacağı nedenle bitirir."""
        try:
            raise e
        except ModelError:
            if _SPENT.search(str(e)) or _BUSY.search(str(e)):
                self._thread = None
                spent = bool(_SPENT.search(str(e))) or self._spent()
                raise ModelError("ChatGPT kullanım hakkın şimdilik doldu. Başka model seç ya da sonra dene." if spent
                                 else "ChatGPT çok sık istek geldiği için kısa süre bekletiyor. Bir dakika sonra yeniden dene ya da başka model seç.", 429, not spent) from e
            self.close()  # yarım kalan bağlantıyı sonraki komuta taşıma
            if re.search(r"model.{0,80}(?:not supported|not available|not found|does not exist|do not have access)", str(e), re.I | re.S):
                raise ModelError("Bu model ChatGPT hesabında kullanılamıyor. Yazı kutusunun yanından başka model seç.") from e
            raise

    def _may_search(self) -> bool:
        from .agent import web_on
        return web_on(self)

    def _spent(self) -> bool:
        """Hesabın kullanım hakkı gerçekten doldu mu? Bilinmiyorsa dolmadı sayılır."""
        try:
            limits = self._request("account/rateLimits/read", {}, timeout=5)["rateLimits"]
            return bool(limits.get("rateLimitReachedType")) or any((limits.get(k) or {}).get("usedPercent", 0) >= 100 for k in ("primary", "secondary"))
        except (ModelError, KeyError, TypeError, AttributeError):
            return False

    def _turn(self, system, user, image=None, glance=False):
        if self._thread is None or self._thread[1] != system or self._turns >= TURNS_PER_THREAD:
            started = self._request("thread/start", {
                **({"config": {"web_search": "live"}} if self._may_search() else {}),
                "model": self.model, "cwd": self.dir, "sandbox": "read-only", "approvalPolicy": "never", "ephemeral": True,
                "baseInstructions": system + FORMAT, **({"serviceTier": "priority"} if time.monotonic() > self.calm and any(m["id"] == self.model and m["fast"] for m in _catalog or []) else {})})
            self._thread, self._turns = (started["thread"]["id"], system), 0
        self._turns += 1
        thread = self._thread[0]
        content = [{"type": "text", "text": user, "text_elements": []}]
        if image:
            content.append({"type": "image", "url": "data:image/jpeg;base64," + base64.b64encode(image).decode()})
        turn = self._request("turn/start", {
            "threadId": thread, "input": content,
            "effort": "medium" if image and not glance else self.effort})["turn"]["id"]
        written = checked = ""
        reply, deadline = "", time.monotonic() + (180 if image or self._may_search() else 60)
        while True:
            msg = self._next(deadline)
            if msg == "cancel":
                self._request("turn/interrupt", {"threadId": thread, "turnId": turn})
                return ""
            p = msg.get("params", {})
            if p.get("threadId") != thread or (p.get("turnId") or p.get("turn", {}).get("id")) != turn:
                continue  # iptal edilmiş önceki isteğin kalıntısı
            method, item = msg.get("method"), p.get("item", {})
            if method == "item/agentMessage/delta":
                written += p.get("delta") or ""
                if len(written) - len(checked) > 200:
                    checked = written
                    if (loop := _ENDLESS.search(written[-800:])) and len(loop[0]) >= 300:  # aynı şeyi yazıp duruyor
                        self._request("turn/interrupt", {"threadId": thread, "turnId": turn})
                        self._thread = None  # bozuk cevap sonrakileri etkilemesin
                        return ""
            if method == "item/started" and item.get("type") == "webSearch" and self._may_search():
                self.notify(SEARCHING)
            elif method == "item/started" and item.get("type") not in _ALLOWED_ITEMS:
                raise OwnTool("Codex kendi aracını kullanmaya kalktı, durdurdum.")
            if method == "item/completed" and item.get("type") == "agentMessage":
                reply = item["text"]
            elif method == "turn/completed":
                if p["turn"]["status"] != "completed":
                    raise ModelError(((p["turn"].get("error") or {}).get("message") or "ChatGPT cevap veremedi.")[:200])
                return reply
