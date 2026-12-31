"""Gemini, Google'ın resmî Antigravity programı (agy) üzerinden: kullanıcının kendi Google girişiyle, API anahtarı olmadan.

agy'nin başka programlar için sunduğu resmî bağlantı (ACP) kullanılır: ekran ve hedef gider, tek bir adım JSON olarak gelir.
agy'ye hiçbir araç verilmez; terminal, dosya, tarayıcı yoktur ve istediği her izin reddedilir. Adımları Dexstant kendi denetimlerinden
geçirip uygular. Giriş bilgilerini Dexstant görmez; agy kendisi saklar.
"""
import base64
import ctypes
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import __version__
from .agent import system_prompt
from .codex import _ENDLESS, FORMAT
from .steps import REMIND, ModelError, OwnTool, to_call

TURNS = 12  # konuşma uzadıkça yavaşlar; bu kadar adımdan sonra yenisi açılır
_NO_CREDIT = re.compile(r"credits? balance is too low|out of credits|insufficient credits", re.I)  # agy bunu hata olarak değil, cevap metni olarak yazıyor
WAIT = 90  # bir karar için en uzun bekleme, sn
SIGN_IN = "Antigravity'de Google girişi gerekiyor. Açılan pencerede giriş yap, sonra yeniden bağla."
_catalog: list[dict] | None = None


def exe() -> str | None:
    usual = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    return shutil.which("agy") or (str(usual) if usual.exists() else None)


def _run(*args, timeout=30) -> str:
    try:
        return subprocess.run([exe(), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def catalog(load=False) -> list[dict] | None:
    """Hesabın sunduğu Gemini modelleri; henüz sorulmadıysa None. Varsayılan model ailesi önce, hızlıdan yavaşa."""
    global _catalog
    if _catalog is None and load and exe():
        rows = [line.split("\t")[0].strip() for line in _run("models").splitlines() if "\t" in line]
        found = [{"id": r, "about": ""} for r in rows if r.startswith("gemini-")]
        family, speed = AntigravityModel.default_model.rsplit("-", 1)[0], ("low", "medium", "high", "xhigh")
        _catalog = sorted(found, key=lambda m: (not m["id"].startswith(family), m["id"].rsplit("-", 1)[0], next((i for i, s in enumerate(speed) if m["id"].endswith("-" + s)), 9))) or None
    return _catalog


def _alive(pid: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
    return bool(handle)


def _records() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli" / "brain"


def forget(conversation: str | None) -> bool:
    """Dexstant'ın açtığı tek bir konuşmayı ekran görüntüleriyle siler. agy'nin kendi komutu görüntü klasörünü bırakıyor.

    Kullanıcının öteki konuşmalarına dokunmamak için yalnızca tam kimlikle ve doğrudan o klasör silinir.
    """
    if not conversation:
        return True
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", conversation):
        return False
    _run("conversations", "clean", "--yes", conversation)
    folder = _records() / conversation
    for _ in range(5):
        if not folder.exists():
            return True
        if folder.is_symlink() or folder.is_junction():
            return False
        shutil.rmtree(folder, ignore_errors=True)
        time.sleep(0.1)
    return not folder.exists()


def sweep(root: Path):
    """Uygulama aniden kapandıysa geride kalan konuşmaları ve ekran görüntülerini siler."""
    for note in root.glob("*/konusma.txt"):
        try:
            pid, *conversations = note.read_text(encoding="utf-8").split("\n")
            if not _alive(int(pid)) and all([forget(c) for c in conversations]):
                shutil.rmtree(note.parent, ignore_errors=True)
        except (OSError, ValueError):
            pass


class AntigravityModel:
    default_model = "gemini-4-hydrogen-low"
    scale = 1000  # Gemini noktaları 0-1000 arasında verir
    watches = True  # her kararda ekran görüntüsü alır

    def __init__(self, model=None, cancel: threading.Event | None = None):
        self.model, self.cancel = model or self.default_model, cancel or threading.Event()
        self.proc = None
        self.lock = threading.RLock()  # açma ve hazırlama arka planda da olabilir
        self.system = ""
        self._reset()

    def _reset(self):
        self.inbox: queue.Queue = queue.Queue()
        self.session, self.sessions, self.turns, self.id, self.unfinished, self.trouble = None, [], 0, 0, None, ""

    # --- agy'yi açıp kapama ---

    def warm_up(self):
        with self.lock:
            try:
                self._ensure()
            except OSError as e:
                self.close()
                raise ModelError("Antigravity başlatılamadı.") from e

    def _ensure(self):
        if self.proc is None or self.proc.poll() is not None or self.system != system_prompt():
            self.close()
            self._start()
        if self.unfinished:  # durdurulan önceki isteğin kapanması kısa süre beklenir
            try:
                self._answer(self.unfinished, 3, stoppable=False)
            except ModelError:
                if self.proc is None or self.unfinished:
                    self.close()
                    self._start()
        if self.session is None or self.turns >= TURNS:
            self._new_session()

    def _start(self):
        program = exe()
        if not program:
            raise ModelError("Antigravity kurulu değil. Gemini için önce onu kur: antigravity.google/download")
        self._reset()
        self.system = system_prompt()
        self.home = Path(os.environ["APPDATA"]) / "Dexstant" / "antigravity" / secrets.token_hex(4)  # boş klasör: okunacak proje yok
        (self.home / ".agents" / "agents").mkdir(parents=True)
        self._note()
        threading.Thread(target=sweep, args=(self.home.parent,), daemon=True).start()
        (self.home / ".agents" / "agents" / "dexstant.md").write_text(
            f"---\nname: dexstant\ndescription: Dexstant\ntools: []\nexcludeDefaultComponents: true\n---\n# Dexstant\n{self.system}{FORMAT}\n", encoding="utf-8")
        self.proc = subprocess.Popen(
            [program, "acp", "--agent", "dexstant", "--include-default-customizations=false"], cwd=self.home, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self._read, args=(self.proc, self.inbox), daemon=True).start()
        threading.Thread(target=self._complaints, args=(self.proc,), daemon=True).start()
        self._request("initialize", {"protocolVersion": 1, "clientInfo": {"name": "dexstant", "version": __version__}, "clientCapabilities": {}})

    def _new_session(self):
        self.session = self._request("session/new", {"cwd": str(self.home), "mcpServers": []})["sessionId"]
        self.sessions.append(self.session)
        self.turns = 0
        self._note()
        self._request("session/set_model", {"sessionId": self.session, "modelId": self.model})

    def _note(self):
        try:
            (self.home / "konusma.txt").write_text("\n".join([str(os.getpid()), *self.sessions]), encoding="utf-8")
        except OSError:
            pass

    def _complaints(self, proc):
        for line in proc.stderr:
            if proc is self.proc:
                self.trouble = (self.trouble + line)[-2000:]

    @staticmethod
    def _read(proc, inbox):
        for line in proc.stdout:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                pass
        inbox.put(None)

    def close(self):
        proc = self.proc
        if proc and proc.poll() is None:  # kilit beklenmeden kapatılır: süren istek de böylece hemen biter
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        with self.lock:
            if proc is not self.proc:
                return  # arada kapatılmış ya da yenisi açılmış
            sessions, self.proc = self.sessions, None
            self.session, self.sessions, self.unfinished = None, [], None
            if proc:
                if all([forget(s) for s in sessions]):  # agy ekran görüntülerini diske yazar; silinemezse not kalır, sweep yeniden dener
                    shutil.rmtree(self.home, ignore_errors=True)

    # --- konuşma ---

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError:
            pass  # nedeni cevap beklenirken anlaşılır

    def _ask(self, method, params) -> int:
        self.id += 1
        self._send({"id": self.id, "method": method, "params": params})
        return self.id

    def _request(self, method, params, timeout=30) -> dict:
        return self._answer(self._ask(method, params), timeout, stoppable=False)[0]

    def _answer(self, rid, timeout, stoppable=True) -> tuple[dict, str]:
        """İsteğin sonucu ve o sırada yazılan metin. Durdurulursa ({}, "")."""
        written, checked, end = "", 0, time.monotonic() + timeout
        while time.monotonic() < end:
            if stoppable and self.cancel.is_set():
                return self._stop(rid)
            try:
                msg = self.inbox.get(timeout=0.05)
            except queue.Empty:
                continue
            if msg is None:
                raise self._explain("kapandı")
            if "method" in msg and "id" in msg:  # agy bir izin ya da dosya istiyor: hiçbirine izin yok
                self._send({"id": msg["id"], "error": {"code": -32601, "message": "not allowed"}})
            elif "method" in msg:
                params = msg.get("params") or {}
                update = params.get("update") or {}
                kind = update.get("sessionUpdate")
                if kind in ("tool_call", "tool_call_update"):
                    self.close()
                    raise OwnTool("Gemini kendi aracını kullanmaya kalktı, durdurdum.")
                if kind == "agent_message_chunk" and params.get("sessionId") == self.session and rid != self.unfinished:
                    written += (update.get("content") or {}).get("text") or ""
                    if len(written) - checked > 200:
                        checked = len(written)
                        if (loop := _ENDLESS.search(written[-800:])) and len(loop[0]) >= 300:  # aynı şeyi yazıp duruyor
                            return self._stop(rid)
            elif msg.get("id") == rid:
                if rid == self.unfinished:
                    self.unfinished = None
                if "error" in msg:
                    raise self._explain(json.dumps(msg["error"], ensure_ascii=False))
                return msg.get("result") or {}, written
        if rid == self.unfinished:
            raise ModelError("Gemini zamanında cevap vermedi.")
        self.close()
        raise ModelError("Gemini zamanında cevap vermedi.")

    def _stop(self, rid):
        self._send({"method": "session/cancel", "params": {"sessionId": self.session}})
        self.unfinished, self.turns = rid, TURNS  # yarım kalan konuşma sürdürülmez
        return {}, ""

    def __call__(self, messages):
        with self.lock:
            for remind in ("", REMIND):  # kendi aracına uzanırsa program kapatılır, aynı adım hatırlatmayla yeniden sorulur
                try:
                    return self._decide(messages[1], remind)
                except OwnTool:
                    pass
            return self._decide(messages[1], REMIND)

    def _decide(self, m, remind):
        self.warm_up()
        prompt = [{"type": "text", "text": m["content"] + remind}]
        if m.get("image"):
            prompt.append({"type": "image", "data": base64.b64encode(m["image"]).decode(), "mimeType": "image/jpeg"})
        self.turns += 1
        _, written = self._answer(self._ask("session/prompt", {"sessionId": self.session, "prompt": prompt}), WAIT)
        if "{" not in written and _NO_CREDIT.search(written):
            self.session = None  # uyarı konuşmada kalıp sonrakileri etkilemesin
            raise ModelError("Google hesabındaki yapay zekâ kredin Gemini için yetersiz. Antigravity'den kredine bak ya da başka bir hesabın modelini seç.", 429)
        return to_call(written)

    def end(self):
        """İş bitti: konuşma uzadıysa yenisi şimdiden açılır, sıradaki komut beklemez."""
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self):
        with self.lock:
            if self.proc is None or self.cancel.is_set() and not self.unfinished:
                return
            if self.turns >= TURNS - 4:
                self.turns = TURNS
            try:
                self._ensure()
            except (ModelError, OSError, KeyError):
                self.close()  # sonraki komut yeniden dener ve nedenini söyler

    def _explain(self, error) -> ModelError:
        time.sleep(0.2)  # ayrıntı ayrı kanaldan geliyor
        low = f"{error} {self.trouble}".lower()
        self.close()
        if "-32000" in low or "authentication" in low or "sign in" in low or "not logged in" in low:
            return ModelError(SIGN_IN, 401)
        if any(w in low for w in ("quota", "resource_exhausted", "429", "limit reached")):
            return ModelError("Gemini kullanım hakkın şimdilik doldu. Başka model seç ya da sonra dene.", 429)
        return ModelError("Gemini cevap veremedi. Yeniden dene ya da başka model seç.")


def open_login():
    """Google girişi için agy'yi kendi penceresinde açar."""
    subprocess.Popen([exe()], creationflags=subprocess.CREATE_NEW_CONSOLE)
