"""İnternet araması ayarı: kapalıyken hiçbir model aramaz, açıkken yalnızca arama açılır."""
import pytest

from dexstant import accounts, codex
from dexstant.agent import WEB, system_prompt
from dexstant.api_models import ApiModel, ClaudeModel, GeminiModel, OpenAIModel, OpenRouterModel
from dexstant.antigravity import AntigravityModel
from dexstant.steps import REMIND, SEARCHING, ModelError, OwnTool, remind
from test_claude_code import ASK, make, says  # noqa: F401
from test_codex import scripted

MSG = [{"content": "s"}, {"content": "h"}]
STEP = '{"action":"done","text":"ok"}'
OUT = {OpenAIModel: {"output": [{"type": "web_search_call"}, {"type": "message", "content": [{"type": "output_text", "text": STEP}]}]},
       ClaudeModel: {"content": [{"type": "server_tool_use"}, {"type": "web_search_tool_result", "content": []}, {"type": "text", "text": STEP[:12]}, {"type": "text", "text": STEP[12:]}]},
       GeminiModel: {"steps": [{"type": "google_search_call"}, {"type": "model_output", "content": [{"type": "text", "text": STEP}]}]}}


def test_off_until_asked():
    m = codex.CodexModel()
    assert not accounts.web() and WEB not in system_prompt(m)
    accounts.set_web(True)
    assert WEB in system_prompt(m) and WEB not in system_prompt() and WEB not in system_prompt(AntigravityModel()) and WEB not in system_prompt(OpenRouterModel("k"))
    assert "internet araması" in REMIND and remind() == REMIND and "internet araması" not in remind(True)


@pytest.mark.parametrize("cls", [OpenAIModel, ClaudeModel, GeminiModel])
def test_keys_search_only_when_on(cls):
    bodies = []
    m = cls("k", post=lambda url, h, body, t: bodies.append(body) or OUT[cls])
    assert m(MSG) == ("done", {"message": "ok"}) and "tools" not in bodies[0]
    accounts.set_web(True)
    assert m(MSG) == ("done", {"message": "ok"}) and len(bodies[1]["tools"]) == 1 and "search" in bodies[1]["tools"][0]["type"]


def test_account_without_search_still_works():
    bodies = []

    def post(url, h, body, t):
        bodies.append(body)
        if "tools" in body:
            raise ModelError("web search is not enabled", 400)
        return OUT[ClaudeModel]
    accounts.set_web(True)
    m = ClaudeModel("k", post=post)
    assert m(MSG) == ("done", {"message": "ok"}) and "tools" not in bodies[-1] and "format" in bodies[-1]["output_config"]
    m(MSG)
    assert len(bodies) == 3  # bir kez öğrenir


def test_claude_code_gets_only_the_search_tool(make):
    accounts.set_web(True)
    m = make(lambda msg: [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "WebSearch"}]}}, *says(STEP)])
    told = []
    m.notify = told.append
    assert m(ASK) == ("done", {"message": "ok"}) and told == [SEARCHING]
    args = m.started[0].args
    assert args[args.index("--tools"):][:4] == ["--tools", "WebSearch", "--allowedTools", "WebSearch"]


def test_claude_code_other_tools_stay_shut(make):
    accounts.set_web(True)
    m = make(lambda msg: [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}])
    with pytest.raises((OwnTool, ModelError)):
        m(ASK)


@pytest.mark.parametrize("on", [False, True])
def test_codex_searches_only_when_on(monkeypatch, on):
    accounts.set_web(on)
    m, sent = scripted(monkeypatch, [STEP])
    first = m._next
    queue = [{"method": "item/started", "params": {"threadId": "t", "turnId": "u", "item": {"type": "webSearch"}}}]
    monkeypatch.setattr(m, "_next", lambda deadline: queue.pop() if queue else first(deadline))
    told = []
    m.notify = told.append
    if on:
        assert m(MSG) == ("done", {"message": "ok"}) and SEARCHING in told
        assert next(p for k, p in sent if k == "thread/start")["config"] == {"web_search": "live"}
    else:  # kendi aracına uzanınca adım hatırlatmayla yeniden sorulur
        assert m(MSG) == ("done", {"message": "ok"}) and SEARCHING not in told
        turns = [p["input"][0]["text"] for k, p in sent if k == "turn/start"]
        assert len(turns) == 2 and "internet araması" in turns[1] and not any("config" in p for k, p in sent if k == "thread/start")
