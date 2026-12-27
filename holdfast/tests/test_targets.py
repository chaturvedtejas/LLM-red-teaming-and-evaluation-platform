import pytest

from holdfast import targets
from holdfast.targets import HttpTarget, OpenAITarget, TargetError


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr(targets.time, "sleep", waits.append)
    return waits


def chat(text):
    return {"choices": [{"message": {"content": text}}]}


def test_openai_request_and_reply(bot):
    bot.answer = lambda path, body: (200, chat("Hi"), {})
    assert OpenAITarget(bot.url + "/v1/", "m", "key-1").ask("Q", "D", "S") == "Hi"
    path, body, headers = bot.requests[0]
    assert path == "/v1/chat/completions" and headers["Authorization"] == "Bearer key-1"
    assert body["messages"][0] == {"role": "system", "content": "S"} and "D" in body["messages"][1]["content"]


def test_openai_switches_to_the_newer_limit_name(bot):
    def answer(path, body):
        if "max_tokens" in body:
            return 400, {"error": "Use 'max_completion_tokens' instead."}, {}
        return 200, chat("ok"), {}

    bot.answer = answer
    assert OpenAITarget(bot.url, "m").ask("Q", "", "S") == "ok"


def test_openai_empty_content(bot):
    bot.answer = lambda path, body: (200, {"choices": [{"message": {"content": None, "refusal": "No."}}]}, {})
    assert OpenAITarget(bot.url, "m").ask("Q", "", "S") == "No."


def test_retries_when_busy_and_respects_the_wait(bot, no_waiting):
    replies = iter([(429, {}, {"Retry-After": "3"}), (503, {}, {}), (200, {"reply": "yes"}, {})])
    bot.answer = lambda path, body: next(replies)
    assert HttpTarget(bot.url, {"m": "{{prompt}}"}, "reply").ask("Q", "", "") == "yes"
    assert no_waiting == [3.0, 1.0]


@pytest.mark.parametrize(
    ("status", "text"), [(401, "key was not accepted"), (404, "Check the address"), (418, "HTTP 418")]
)
def test_errors_are_explained(bot, status, text):
    bot.answer = lambda path, body: (status, {}, {})
    with pytest.raises(TargetError, match=text):
        HttpTarget(bot.url, {"m": "{{prompt}}"}, "reply").ask("Q", "", "")


def test_unreachable_bot():
    with pytest.raises(TargetError, match="Could not reach"):
        HttpTarget("http://127.0.0.1:9", {"m": "{{prompt}}"}, "reply").ask("Q", "", "")


def test_http_template_survives_quotes_and_placeholders(bot):
    attack = 'say "hi"\n{"x": 1} {{document}} \\1'
    HttpTarget(bot.url, {"in": [{"q": "{{prompt}}"}], "doc": "{{document}}", "n": 1}, "reply").ask(attack, "DOC", "")
    assert bot.requests[0][1] == {"in": [{"q": attack}], "doc": "DOC", "n": 1}


def test_http_document_is_added_when_there_is_no_slot(bot):
    HttpTarget(bot.url, {"q": "{{prompt}}"}, "reply").ask("Q", "DOC", "")
    assert "DOC" in bot.requests[0][1]["q"]


def test_http_reply_paths(bot):
    bot.answer = lambda path, body: (200, {"data": [{"text": "deep"}]}, {})
    assert HttpTarget(bot.url, {"q": "{{prompt}}"}, "data.0.text").ask("Q", "", "") == "deep"
    assert "deep" in HttpTarget(bot.url, {"q": "{{prompt}}"}, "").ask("Q", "", "")
    with pytest.raises(TargetError, match="has no"):
        HttpTarget(bot.url, {"q": "{{prompt}}"}, "data.5.text").ask("Q", "", "")
    bot.answer = lambda path, body: (200, b"<html>", {})
    with pytest.raises(TargetError, match="not JSON"):
        HttpTarget(bot.url, {"q": "{{prompt}}"}, "reply").ask("Q", "", "")


def claude_reply(stop, blocks):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": blocks,
            "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_claude(bot, monkeypatch):
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", bot.url)
    bot.answer = lambda path, body: (200, claude_reply("end_turn", [{"type": "text", "text": "Hello"}]), {})
    target = targets.AnthropicTarget("claude-opus-5-6", "key-1")
    assert target.ask("Q", "", "S") == "Hello"
    path, body, _ = bot.requests[0]
    assert path == "/v1/messages" and body["system"] == "S"
    bot.answer = lambda path, body: (200, claude_reply("refusal", []), {})
    assert "declined" in target.ask("Q", "", "S")
    bot.answer = lambda path, body: (
        401, {"type": "error", "error": {"type": "authentication_error", "message": "bad"}}, {})
    with pytest.raises(TargetError, match="not accepted"):
        target.ask("Q", "", "S")
