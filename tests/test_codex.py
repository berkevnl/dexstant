"""ChatGPT hesabının model listesi ve modeller arası geçiş."""
import pytest

from dexstant import accounts, codex
from dexstant.codex import CodexModel, usable
from dexstant.steps import ModelError

EFFORTS = [{"reasoningEffort": e} for e in ("low", "medium", "high")]


def entry(id, **more):
    return {"model": id, "hidden": False, "inputModalities": ["text", "image"], "supportedReasoningEfforts": EFFORTS, "description": "x", **more}


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(codex, "_catalog", None)


def test_only_models_it_can_use_are_listed():
    got = usable([entry("gpt-6.1-terra"), entry("gizli", hidden=True), entry("yazi", inputModalities=["text"]), entry("derin", supportedReasoningEfforts=EFFORTS[2:])])
    assert [m["id"] for m in got] == ["gpt-6.1-terra"]


def test_list_is_asked_once_and_only_when_needed(home, monkeypatch):
    starts = []
    monkeypatch.setattr(CodexModel, "warm_up", lambda self: starts.append(1) or setattr(codex, "_catalog", usable([entry("gpt-6-luna")])))
    assert accounts.chatgpt_models(load_now=True) is None and not starts  # hesap hiç bağlanmadıysa Codex açılmaz
    accounts.save("chatgpt", None)
    assert accounts.chatgpt_models() is None
    assert [m["title"] for m in accounts.chatgpt_models(load_now=True)] == ["GPT-6 Luna"] and accounts.chatgpt_models(load_now=True) and len(starts) == 1


def test_chosen_model_is_used_and_remembered(home, monkeypatch):
    accounts.save("chatgpt", None)
    monkeypatch.setattr(accounts, "codex_login", lambda: True)
    assert accounts.connect("chatgpt", "gpt-6-astra") and accounts.current().model == "gpt-6-astra"
    assert accounts.model_now()["title"] == "GPT-6 Astra"
    accounts.save("openrouter", "a/b")
    assert accounts.last()["chatgpt"] == "gpt-6-astra"


def test_model_removed_from_account_is_explained(monkeypatch):
    def fail(*a):
        raise ModelError("The 'x' model is not supported when using Codex with a ChatGPT account.")
    m = CodexModel("x")
    monkeypatch.setattr(m, "_ensure", lambda: None)
    monkeypatch.setattr(m, "_turn", fail)
    with pytest.raises(ModelError, match="başka model seç"):
        m([{"content": "s"}, {"content": "h"}])


def test_leaked_marks_never_reach_the_user_or_the_keyboard():
    from dexstant.steps import clean_text, to_call
    assert clean_text("İyidir, senden naber? 😊\u0333 final ledger entry omitted? No.") == "İyidir, senden naber? 😊"
    assert clean_text("enes batur\ue007") == "enes batur" and clean_text("i\u0307yi ❤️ günler\nşğıİ") == "i\u0307yi ❤️ günler\nşğıİ"
    assert to_call('Tamam: {"action":"type_text","id":3,"text":"kedi\\ue007","then":[{"action":"press_key","text":"enter"}]} ') == ("type_text", {"id": 3, "text": "kedi", "then": [("press_key", {"key": "enter"})]})


def scripted(monkeypatch, deltas):
    m, sent = CodexModel(), []
    msgs = iter([{"method": "item/agentMessage/delta", "params": {"threadId": "t", "turnId": "u", "delta": d}} for d in deltas]
                + [{"method": "item/completed", "params": {"threadId": "t", "turnId": "u", "item": {"type": "agentMessage", "text": "".join(deltas)}}},
                   {"method": "turn/completed", "params": {"threadId": "t", "turn": {"id": "u", "status": "completed"}}}])
    monkeypatch.setattr(m, "_ensure", lambda: None)
    m.dir = "x"
    monkeypatch.setattr(m, "_request", lambda method, params, timeout=20: sent.append((method, params)) or {"thread": {"id": "t"}, "turn": {"id": "u"}})
    monkeypatch.setattr(m, "_next", lambda deadline: next(msgs))
    return m, sent


def test_endless_answer_is_cut_off(monkeypatch):
    m, sent = scripted(monkeypatch, ['{"action":"type_text","text":"enes batur'] + ["\\nue007nponuyh"] * 5000)
    assert m([{"content": "s"}, {"content": "h"}]) == ("geçersiz", {}) and sent[-1][0] == "turn/interrupt"


def test_free_format_and_fast_tier_only_where_offered(monkeypatch):
    monkeypatch.setattr(codex, "_catalog", usable([entry("gpt-6.1-terra", serviceTiers=[{"id": "priority"}])]))
    m, sent = scripted(monkeypatch, ['{"action":"done","text":"', "a" * 90 + "\\n" + "uzun ama düzgün bir metin, " * 5, '"}'])
    assert m([{"content": "s"}, {"content": "h"}])[0] == "done"
    start, turn = dict(sent)["thread/start"], dict(sent)["turn/start"]
    assert start["serviceTier"] == "priority" and "outputSchema" not in turn and '"action"' in start["baseInstructions"]
    monkeypatch.setattr(codex, "_catalog", usable([entry("gpt-6.1-terra")]))
    m, sent = scripted(monkeypatch, ['{"action":"done"}'])
    m([{"content": "s"}, {"content": "h"}])
    assert "serviceTier" not in dict(sent)["thread/start"]


def throttled(monkeypatch, errors, used=2):
    m, tries = CodexModel("x"), []
    monkeypatch.setattr(codex, "PAUSES", (0, 0))
    monkeypatch.setattr(m, "_ensure", lambda: None)
    monkeypatch.setattr(m, "close", lambda: tries.append("kapandı"))
    monkeypatch.setattr(m, "_request", lambda *a, **k: {"rateLimits": {"primary": {"usedPercent": used}, "secondary": None}})

    def turn(*a):
        tries.append(1)
        if errors:
            e = errors.pop(0)
            raise e if isinstance(e, Exception) else ModelError(e)
        return '{"action":"done","text":"ok"}'
    monkeypatch.setattr(m, "_turn", turn)
    return m, tries


BUSY = "exceeded retry limit, last status: 429 Too Many Requests"


def test_too_many_requests_waits_and_continues(monkeypatch):
    m, tries = throttled(monkeypatch, [BUSY])
    assert m([{"content": "s"}, {"content": "h"}]) == ("done", {"message": "ok"}) and tries == [1, 1] and m.calm > 0
    m, tries = throttled(monkeypatch, [BUSY] * 3)
    with pytest.raises(ModelError, match="çok sık istek"):
        m([{"content": "s"}, {"content": "h"}])
    assert tries == [1, 1, 1]  # bağlantı kapatılmaz, sonsuza dek denenmez


def test_spent_allowance_is_not_retried(monkeypatch):
    for errors, used in (([BUSY], 100), (["You've hit your usage limit."], 100)):
        m, tries = throttled(monkeypatch, errors, used)
        with pytest.raises(ModelError, match="kullanım hakkın"):
            m([{"content": "s"}, {"content": "h"}])
        assert tries == [1]


def test_own_tool_attempt_is_refused_and_the_step_asked_again(monkeypatch):
    from dexstant.steps import OwnTool
    m, tries = throttled(monkeypatch, [OwnTool("Codex kendi aracını kullanmaya kalktı, durdurdum.")])
    assert m([{"content": "s"}, {"content": "h"}]) == ("done", {"message": "ok"}) and tries == [1, "kapandı", 1]
    m, tries = throttled(monkeypatch, [OwnTool("Codex kendi aracını kullanmaya kalktı, durdurdum.") for _ in range(9)])
    with pytest.raises(ModelError, match="kendi aracını"):
        m([{"content": "s"}, {"content": "h"}])
    assert tries.count(1) == 3


def test_login_page_opens_when_not_signed_in(monkeypatch):
    calls = []
    monkeypatch.setattr(codex, "_exe", lambda: "codex")
    monkeypatch.setattr(codex.subprocess, "run", lambda cmd, **k: calls.append(cmd) or type("R", (), {"returncode": int("status" in cmd)}))
    assert codex.login() and calls[-1] == ["codex", "login"]


def test_program_is_found_where_the_installer_puts_it(monkeypatch, tmp_path):
    monkeypatch.setattr(codex.shutil, "which", lambda name: None)  # kurucu PATH'i değiştirse de açık duran Dexstant görmez
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert not codex.installed()
    exe = tmp_path / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert codex.installed() and codex._exe() == str(exe)
