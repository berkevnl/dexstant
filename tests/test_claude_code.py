"""Claude Code bağlantısı: araçsız, girişe dokunmadan. Gerçek program açılmaz."""
import json
import threading
import time

import pytest

from dexstant import accounts, claude_code as c
from dexstant.steps import ModelError

ASK = [{"content": "s"}, {"content": "h", "image": b"jpg"}]
ROWS = [{"value": "default", "resolvedModel": "claude-opus-5-6", "displayName": "Default"}, {"value": "opus", "resolvedModel": "claude-opus-5-6", "displayName": "Opus 5.6"},
        {"value": "haiku", "resolvedModel": "claude-haiku-5-5", "displayName": "Haiku 5.5"}, {"value": "claude-opus-5", "resolvedModel": "claude-opus-5", "displayName": "Opus 5", "overflow": True}]


class Program:
    pid = 0

    def __init__(self, m, play, args, env):
        self.m, self.play, self.args, self.env, self.got, self.dead, self.stdin, self.stdout, self.stderr = m, play, args, env, [], None, self, [], []

    def poll(self):
        return self.dead

    def flush(self): ...

    def write(self, line):
        msg = json.loads(line)
        self.got.append(msg)
        if msg["type"] == "control_request":
            self.m.inbox.put({"type": "control_response", "response": {"response": {"models": ROWS}}})
        elif msg["type"] == "user":
            for out in self.play(msg):
                self.m.inbox.put(out)


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(c, "exe", lambda: "claude.exe")
    monkeypatch.setattr(c, "_catalog", None)
    monkeypatch.setattr(c.ClaudeCodeModel, "_read", staticmethod(lambda proc, inbox: None))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(accounts, "claude_login", lambda: "account")
    monkeypatch.setattr(c, "untested", False)

    def start(play):
        m = c.ClaudeCodeModel(cancel=threading.Event())
        m.started = []
        monkeypatch.setattr(c.subprocess, "Popen", lambda args, **k: m.started.append(Program(m, play, args, k["env"])) or m.started[-1])
        monkeypatch.setattr(c.subprocess, "run", lambda *a, **k: setattr(m.started[-1], "dead", 1))
        return m
    return start


def says(text, **more):
    return [{"type": "result", "subtype": "success", "result": text, **more}]


def test_picture_goes_out_and_one_step_comes_back(make):
    m = make(lambda msg: says('{"action":"click","id":3}'))
    assert m(ASK) == ("click", {"id": 3})
    assert [p["type"] for p in m.started[0].got[1]["message"]["content"]] == ["image", "text"]


def test_no_tools_settings_or_keys_reach_the_program(make):
    m = make(lambda msg: says('{"action":"done","text":"ok"}'))
    m(ASK)
    p = m.started[0]
    assert p.args[p.args.index("--tools") + 1] == "" and {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(p.args)
    assert "ANTHROPIC_API_KEY" not in p.env and not any("bypass" in a or "dangerous" in a for a in p.args)


def test_own_tool_attempt_is_asked_again_with_a_reminder(make):
    def play(msg):
        if "Kendi araçların" in msg["message"]["content"][-1]["text"]:
            return says('{"action":"done","text":"ok"}')
        return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}]
    m = make(play)
    assert m(ASK) == ("done", {"message": "ok"}) and m.started[0].dead


@pytest.mark.parametrize("text,why,code", [("Claude usage limit reached", "kullanım hakkın", 429), ("Not logged in · Please run /login", "giriş", 401), ("boom", "cevap veremedi", None)])
def test_errors_are_explained(make, text, why, code):
    m = make(lambda msg: says(text, is_error=True))
    with pytest.raises(ModelError, match=why) as e:
        m(ASK)
    assert e.value.code == code and m.proc is None


def test_stopping_is_immediate(make):
    m = make(lambda msg: [])
    threading.Timer(0.2, m.cancel.set).start()
    since = time.monotonic()
    assert m(ASK) == ("geçersiz", {}) and time.monotonic() - since < 1.5 and m.proc is None


def test_list_shows_current_models_fastest_first(make):
    make(lambda msg: []).warm_up()
    assert [m["title"] for m in c.catalog()] == ["Haiku 5.5", "Opus 5.6"]


def test_connecting_without_a_login_opens_claude_code_and_saves_nothing(make, monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    opened, told = [], []
    monkeypatch.setattr(c, "signed_in", lambda: False)
    monkeypatch.setattr(c, "open_login", lambda: opened.append(1))
    assert accounts.connect("claude_code", tell=told.append) is False and opened == [1] and "giriş" in told[0] and accounts.load() == {}


def test_model_outside_the_plan_is_marked_and_explained(make):
    fable = [{"value": "fable", "resolvedModel": "claude-fable-5-2", "displayName": "Fable 5.2"}]
    assert c.usable(fable, "Claude Pro")[0]["extra"] and not c.usable(fable, "Claude Max")[0]["extra"] and not c.usable(ROWS, "Claude Pro")[0]["extra"]
    m = make(lambda msg: says("Fable 5.2 requires usage credits. Manage at https://claude.ai/settings/usage?from=cc_cli_limit_message", is_error=True))
    with pytest.raises(ModelError, match="ek kullanım kredisi"):
        m(ASK)


@pytest.fixture
def clean(monkeypatch, tmp_path):
    for k in [k for k in c.os.environ if k.upper().startswith(("ANTHROPIC", "CLAUDE"))]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(c, "untested", False)
    monkeypatch.setattr(c, "_catalog", None)
    monkeypatch.setattr(c, "exe", lambda: "claude.exe")


def test_the_user_picks_which_saved_login_claude_code_gets(clean, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "d")
    assert c.found() == "" and c.login() == "account" and "CLAUDECODE" not in c._env() and c._env()["CLAUDE_CONFIG_DIR"] == "d"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert c.found() == "key" and c.login() == "" and "ANTHROPIC_API_KEY" not in c._env()
    accounts.set_claude_login("own")
    assert c.login() == "own" and c._env()["ANTHROPIC_API_KEY"] == "x"
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    assert c.found() == "cloud" and c._env()["CLAUDE_CODE_USE_BEDROCK"] == "1"
    accounts.set_claude_login("account")
    assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK"} & set(c._env())


def test_nothing_starts_until_the_login_is_chosen(clean, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(c.subprocess, "Popen", lambda *a, **k: pytest.fail("başlatıldı"))
    monkeypatch.setattr(c, "open_login", lambda: pytest.fail("giriş açıldı"))
    told = []
    assert accounts.connect("claude_code", tell=told.append, key="") is False and told == [c.CHOOSE] and accounts.load() == {}
    with pytest.raises(c.ModelError, match="seç"):
        c.ClaudeCodeModel().warm_up()


def test_changed_login_is_tried_before_it_is_accepted(clean, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    accounts.save("claude_code", None)
    accounts.set_claude_login("own")
    monkeypatch.setattr(c, "signed_in", lambda: pytest.fail("hesap girişi arandı"))
    monkeypatch.setattr(c, "open_login", lambda: pytest.fail("giriş açıldı"))
    calls = []

    def refuse(self, messages):
        calls.append(1)
        raise self._explain("Invalid API key")
    monkeypatch.setattr(c.ClaudeCodeModel, "__call__", refuse)
    told = []
    assert accounts.connect("claude_code", tell=told.append, key="") is False and "kabul etmedi" in told[0]
    monkeypatch.setattr(c.ClaudeCodeModel, "__call__", lambda self, messages: calls.append(1))
    assert accounts.connect("claude_code", key="") and accounts.connect("claude_code", key="") and len(calls) == 2
