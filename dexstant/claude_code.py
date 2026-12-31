"""Claude, bilgisayarda kurulu resmî Claude Code programı üzerinden: kullanıcının orada kendi yaptığı girişle.

Program değiştirilmeden, yazdırma kipinde (`claude -p`) açık tutulur; ekran ve hedef gider, tek bir adım JSON olarak gelir. Hiçbir araç,
eklenti ve ayar dosyası yüklenmez, konuşma diske yazılmaz. Giriş bilgilerini Dexstant görmez; Claude Code kendisi saklar.
Kullanıcı kendi hesabıyla, Claude Code'un kendi giriş ekranından girer; Dexstant giriş sunmaz, oturuma aracılık etmez. Hesap yerine API anahtarı da seçilebilir.
"""
import base64
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .agent import system_prompt, web_on
from .codex import _ENDLESS, FORMAT
from .steps import SEARCHING, ModelError, OwnTool, remind as reminder, to_call

TURNS = 12  # konuşma uzadıkça kullanım hakkı daha çabuk gider; bu kadar adımdan sonra yenisi açılır
WAIT = 90  # bir karar için en uzun bekleme, sn
SIGN_IN = "Claude Code'da giriş yapman gerekiyor. Açılan pencerede giriş yap, sonra yeniden bağla."
CHOOSE = "Bilgisayarında kayıtlı başka bir giriş var. Claude Code'un hangisini kullanacağını Ayarlar > Modeller bölümünden seç."
REFUSED = "Claude Code, bilgisayarında kayıtlı girişi kabul etmedi. Ayarlar > Modeller bölümünden Claude hesabını seçebilirsin."
_ORDER = ("haiku", "sonnet", "opus", "fable")  # hızlıdan yavaşa
_catalog: list[dict] | None = None
untested = False  # giriş yolu az önce değişti: sonraki bağlantı denenmeden kabul edilmez
_CLOUD = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")
_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_KEPT = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_", "CLAUDE_CODE_SKIP_")  # girişle ilgili olanlar; ötekiler açık bir Claude Code oturumunun izleri


def exe() -> str | None:
    found = shutil.which("claude")
    npm = Path(found or Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd").parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    native = Path.home() / ".local" / "bin" / "claude.exe"
    return next((str(p) for p in (npm, native) if p.exists()), found)


def found() -> str:
    """Bilgisayarda Claude hesabının önüne geçen kayıtlı giriş: "cloud", "key" ya da boş. Değeri okunup saklanmaz."""
    return "cloud" if any(os.environ.get(k, "").lower() not in ("", "0", "false") for k in _CLOUD) else "key" if any(os.environ.get(k) for k in _KEYS) else ""


def login() -> str:
    """Kullanılacak giriş: "account" (Claude hesabı), "own" (kayıtlı anahtar ya da bulut); kullanıcı henüz seçmediyse boş."""
    from .accounts import claude_login
    return claude_login() if found() else "account"


def _env() -> dict:
    """Hangi girişin kullanılacağını kullanıcı seçer. Hesabını seçtiyse kayıtlı anahtar sessizce ücret yazmasın diye verilmez."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("CLAUDE") or k.upper().startswith(_KEPT)}
    if found() and login() != "own":
        env = {k: v for k, v in env.items() if not k.upper().startswith(("ANTHROPIC", "CLAUDE_CODE_USE_"))}
    return env


def signed_in() -> bool:
    try:
        out = subprocess.run([exe(), "auth", "status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=20, env=_env(), creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return json.loads(out).get("loggedIn") is True
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError, TypeError):
        return False


def open_login():
    """Girişi Claude Code kendi penceresinde alır."""
    subprocess.Popen([exe(), "auth", "login"], env=_env(), creationflags=subprocess.CREATE_NEW_CONSOLE)


def usable(rows, plan="") -> list[dict]:
    """Güncel modeller; "overflow" işaretli eskiler ve yinelenen "default" gösterilmez."""
    found = {r["resolvedModel"]: {"id": r["resolvedModel"], "title": r["displayName"], "about": "",
                                   "extra": "fable" in r["resolvedModel"] and plan.lower().endswith("pro")}  # claude.com/pricing (26 Aralık 2026): Max ve Ultra'da dahil, Pro'da ek krediyle
             for r in rows if r.get("value") != "default" and not r.get("overflow") and r.get("resolvedModel") and r.get("displayName")}
    return sorted(found.values(), key=lambda m: next((i for i, n in enumerate(_ORDER) if n in m["id"]), 9))


def catalog(load=False) -> list[dict] | None:
    """Hesabın sunduğu Claude modelleri; henüz bağlanılmadıysa None."""
    if _catalog is None and load and exe():
        m = ClaudeCodeModel()
        try:
            m.warm_up()
        except ModelError:
            pass
        finally:
            m.close()
    return _catalog


class ClaudeCodeModel:
    default_model = "claude-haiku-5-5"
    endless = True  # uzun işlerde adım sayısı sınırı yok; Esc ve dönüp durma denetimi durdurur
    web = True  # kendi internet araması var
    watches = True  # her kararda ekran görüntüsü alır

    def __init__(self, model=None, cancel: threading.Event | None = None):
        self.model, self.cancel = model or self.default_model, cancel or threading.Event()
        self.notify = lambda text: None  # beklerken kullanıcıya nedeni gösterilir
        self.proc, self.system, self.turns = None, "", 0
        self.lock = threading.RLock()  # boştayken arka planda hazırlanır

    def _start(self):
        global _catalog
        program = exe()
        if not program:
            raise ModelError("Claude Code kurulu değil. Hesabınla bağlanmak için önce onu kur: claude.com/claude-code")
        if not login():
            raise ModelError(CHOOSE)
        self.system, self.turns, self.trouble = system_prompt(self), 0, ""
        self.dir = tempfile.mkdtemp(prefix="dexstant-")  # boş klasör: okunacak proje yok
        self.may_search = web_on(self)
        prompt = Path(self.dir) / "yonerge.md"
        prompt.write_text(self.system + FORMAT, encoding="utf-8")
        self.inbox: queue.Queue = queue.Queue()
        try:
            self.proc = subprocess.Popen(
                [program, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", self.model, "--effort", "low",
                 "--tools", *(["WebSearch", "--allowedTools", "WebSearch"] if self.may_search else [""]), "--strict-mcp-config", "--safe-mode", "--setting-sources", "", "--disable-slash-commands", "--permission-mode", "dontAsk",
                 "--no-session-persistence", "--system-prompt-file", str(prompt)],
                cwd=self.dir, env=_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as e:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise ModelError("Claude Code başlatılamadı.") from e
        threading.Thread(target=self._read, args=(self.proc, self.inbox), daemon=True).start()
        threading.Thread(target=self._complaints, args=(self.proc,), daemon=True).start()
        self._send({"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}})
        ready = self._wait("control_response", 30, stoppable=False)
        try:
            _catalog = usable(ready["response"]["response"]["models"], str((ready["response"]["response"].get("account") or {}).get("subscriptionType"))) or _catalog
        except (KeyError, TypeError, AttributeError):
            pass  # liste gelmese de seçili model çalışır

    @staticmethod
    def _read(proc, inbox):
        for line in proc.stdout:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                pass
        inbox.put(None)

    def _complaints(self, proc):
        for line in proc.stderr:
            if proc is self.proc:
                self.trouble = (self.trouble + line)[-2000:]

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError:
            pass  # nedeni cevap beklenirken anlaşılır

    def _wait(self, kind, timeout, stoppable=True) -> dict | None:
        """Beklenen türdeki ileti; durdurulursa None."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if stoppable and self.cancel.is_set():
                self.close()  # yarım kalan cevap sonrakine karışmasın
                return None
            try:
                msg = self.inbox.get(timeout=0.05)
            except queue.Empty:
                continue
            if msg is None:
                time.sleep(0.2)  # ayrıntı ayrı kanaldan geliyor
                raise self._explain(self.trouble)
            if msg.get("subtype") == "api_retry":
                self.notify("Claude'a ulaşılamadı, yeniden deneniyor")
            if msg.get("type") == "control_request":  # izin istiyor: hiçbirine izin yok
                self._send({"type": "control_response", "response": {"subtype": "error", "request_id": msg.get("request_id"), "error": "not allowed"}})
            used = [b.get("name") for b in (msg.get("message") or {}).get("content") or [] if b.get("type") == "tool_use"] if msg.get("type") == "assistant" else []
            if used and self.may_search and set(used) == {"WebSearch"}:
                self.notify(SEARCHING)
            elif used:
                self.close()
                raise OwnTool("Claude kendi aracını kullanmaya kalktı, durdurdum.")
            if msg.get("type") == kind:
                return msg
        self.close()
        raise ModelError("Claude zamanında cevap vermedi.")

    def warm_up(self):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None or self.system != system_prompt(self) or self.turns >= TURNS:
                self.close()
                try:
                    self._start()
                except Exception:
                    self.close()
                    raise

    def __call__(self, messages):
        with self.lock:
            for remind in ("", reminder(web_on(self))):
                try:
                    return self._decide(messages[1], remind)
                except OwnTool:
                    pass
            return self._decide(messages[1], reminder(web_on(self)))

    def _decide(self, m, remind):
        self.warm_up()
        content = [{"type": "text", "text": m["content"] + remind}]
        if m.get("image"):
            content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(m["image"]).decode()}})
        self.turns += 1
        self._send({"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None, "session_id": ""})
        result = self._wait("result", WAIT * 2 if self.may_search else WAIT)
        if result is None:
            return "geçersiz", {}
        text = str(result.get("result") or "")
        if result.get("is_error") or result.get("subtype") != "success":
            raise self._explain(f"{text} {result.get('subtype')}")
        return ("geçersiz", {}) if _ENDLESS.search(text[-800:]) else to_call(text)

    def end(self):
        """İş bitti: konuşma uzadıysa ya da durdurulduysa yenisi şimdiden açılır, sıradaki komut beklemez."""
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self):
        with self.lock:
            if self.turns >= TURNS - 4:
                self.turns = TURNS
            try:
                self.warm_up()
            except (ModelError, OSError):
                pass  # sonraki komut yeniden dener ve nedenini söyler

    def close(self):
        proc = self.proc
        if proc and proc.poll() is None:  # kilit beklenmeden: süren istek de böylece hemen biter
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        with self.lock:
            if proc and proc is self.proc:
                self.proc = None
                shutil.rmtree(self.dir, ignore_errors=True)

    def _explain(self, error) -> ModelError:
        self.close()
        low = error.lower()
        if re.search(r"log ?in|logged|authenticat|oauth|invalid api key|\b401\b", low):
            return ModelError(REFUSED) if login() == "own" else ModelError(SIGN_IN, 401)
        if "requires usage credits" in low:
            return ModelError("Bu model Pro planında ek kullanım kredisi istiyor. Yazı kutusunun yanından başka model seç.")
        if re.search(r"limit|\b429\b|quota", low):
            return ModelError("Claude kullanım hakkın şimdilik doldu. Başka model seç ya da sonra dene.", 429)
        if re.search(r"model.{0,80}(?:not (?:found|available|exist)|no access|may not)", low, re.S):
            return ModelError("Bu model Claude hesabında kullanılamıyor. Yazı kutusunun yanından başka model seç.")
        return ModelError("Claude cevap veremedi. Yeniden dene ya da başka model seç.")
