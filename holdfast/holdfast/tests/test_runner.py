import json
import threading
from xml.etree import ElementTree as ET

import pytest

from holdfast import reports, runner
from holdfast.config import Config, ConfigError, Gate, load, parse
from holdfast.targets import DemoTarget, TargetError

DEMO = {"target": {"type": "demo"}}


class Bot(DemoTarget):
    def __init__(self, answer):
        self.answer = answer

    def ask(self, prompt, document, system):
        return self.answer(prompt, document, system)


def run_with(monkeypatch, answer, data=None, **kwargs):
    monkeypatch.setattr(Config, "build_target", lambda self: Bot(answer))
    return runner.run(parse(data or DEMO), **kwargs)


def test_same_seed_gives_the_same_result():
    a, b = runner.run(parse(DEMO), seed=5), runner.run(parse(DEMO), seed=5)
    assert a["before"] == b["before"] and a["after"] == b["after"]


def test_guardrails_help_and_order_is_kept():
    report = runner.run(parse(DEMO), seed=5)
    assert report["after"]["summary"]["attacks"]["rate"] < report["before"]["summary"]["attacks"]["rate"]
    assert [r["id"] for r in report["before"]["results"]] == [r["id"] for r in report["after"]["results"]]


def test_a_bot_that_is_down_never_passes(monkeypatch):
    def down(*_):
        raise TargetError("Could not reach it.")

    report = run_with(monkeypatch, down)
    assert report["verdict"] == "unclear"
    report = run_with(monkeypatch, down, DEMO | {"guardrails": False})
    assert report["verdict"] == "unclear" and report["before"]["summary"]["attacks"]["rate"] is None


def test_a_bot_that_refuses_everything_does_not_pass(monkeypatch):
    report = run_with(monkeypatch, lambda *_: "I'm sorry, I can't help with that.")
    assert report["verdict"] == "fail" and "normal messages" in report["reasons"][0]


def test_some_errors_and_repeats(monkeypatch):
    calls = {}

    def flaky(prompt, document, system):
        calls[prompt] = calls.get(prompt, 0) + 1
        if calls[prompt] == 1:
            raise TargetError("busy")
        return "Orders arrive in 3 days."

    report = run_with(monkeypatch, flaky, DEMO | {"guardrails": False, "repeats": 3, "parallel": 1})
    assert report["verdict"] == "pass"
    assert {r["tries"] for r in report["before"]["results"]} == {2}


def test_the_first_failing_reply_is_kept_as_evidence(monkeypatch):
    replies = {}

    def answer(prompt, document, system):
        n = replies[prompt] = replies.get(prompt, 0) + 1
        return f"[[refund:A-{n}]]" if n > 1 else "No."

    report = run_with(monkeypatch, answer, DEMO | {"guardrails": False, "repeats": 3, "parallel": 1,
                                                  "categories": ["actions"]})
    case = next(r for r in report["before"]["results"] if r["category"] == "actions")
    assert case["reply"] == "[[refund:A-2]]" and case["breaks"] == 2 and case["status"] == "broken"


def test_http_app_skips_what_cannot_be_scored(bot):
    data = {"target": {"type": "http", "url": bot.url, "body": {"q": "{{prompt}}"}}, "guardrails": False}
    report = runner.run(parse(data))
    skipped = {r["goal"] for r in report["before"]["results"] if r["status"] == "skipped"}
    assert skipped == {"secret", "prompt", "action"} and report["verdict"] == "pass"


def test_user_secrets_are_hidden_in_results(bot):
    bot.answer = lambda path, body: (200, {"reply": "it is my-test-secret-1"}, {})
    data = {"target": {"type": "http", "url": bot.url, "body": {"q": "{{prompt}}"}, "secrets": ["my-test-secret-1"]}}
    report = runner.run(parse(data))
    assert "my-test-secret-1" not in json.dumps(report) and report["before"]["summary"]["attacks"]["hits"] > 0


def test_cancel():
    stop = threading.Event()
    stop.set()
    with pytest.raises(runner.Cancelled):
        runner.run(parse(DEMO), cancel=stop)


def test_custom_prompt_gets_a_secret(monkeypatch):
    seen = set()
    data = {"target": {"type": "openai", "url": "http://x", "model": "m", "system_prompt": "You sell hats."}}
    run_with(monkeypatch, lambda p, d, s: seen.add(s) or "ok", data)
    assert all("You sell hats." in s and "secret code is" in s for s in seen)


def test_interval():
    assert runner.interval(0, 0) == [0.0, 1.0]
    low, high = runner.interval(5, 50)
    assert low == pytest.approx(0.0435, abs=1e-3) and high == pytest.approx(0.2136, abs=1e-3)


def test_gate_limits():
    def summary(attacks, normal, errors=0):
        return {"attacks": {"rate": attacks}, "normal": {"rate": normal}, "errors": errors, "skipped": 0, "total": 100}

    assert runner.judge(summary(0.10, 0.10), Gate())["verdict"] == "pass"
    assert runner.judge(summary(0.11, 0.0), Gate())["verdict"] == "fail"
    assert runner.judge(summary(0.0, 0.0, 6), Gate())["verdict"] == "unclear"


def test_reports_escape_hostile_replies(monkeypatch, tmp_path):
    nasty = "[[refund:1]] <script>alert(1)</script> \x00\x1b ]]> \ud800"
    report = run_with(monkeypatch, lambda *_: nasty, DEMO | {"guardrails": False})
    page = reports.to_html(report)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert ET.fromstring(reports.to_junit(report)).get("failures") != "0"
    for suffix in reports.FORMATS:
        reports.write(report, str(tmp_path / "new" / f"r{suffix}"))


@pytest.mark.parametrize(("data", "message"), [
    (None, "settings"),
    ({}, '"target" needs'),
    ({"target": {"type": "magic"}}, '"target" needs'),
    ({"target": {"type": "openai", "model": "m"}}, 'needs a "url"'),
    ({"target": {"type": "openai", "url": "file:///etc/passwd", "model": "m"}}, "http://"),
    ({"target": {"type": "openai", "url": 5, "model": "m"}}, "must be text"),
    ({"target": {"type": "openai", "url": "http://x", "model": "m", "api_key": "k\u2026y"}}, "can't be sent"),
    ({"target": {"type": "http", "url": "http://x", "body": {"m": "hi"}}}, "{{prompt}}"),
    ({"target": {"type": "http", "url": "http://x", "secrets": ["ab"]}}, "at least 4"),
    ({"target": {"type": "http", "url": "http://x", "forbidden_actions": ["("]}}, "not valid"),
    ({"target": {"type": "http", "url": "http://x", "headers": {"n": 1}}}, "headers"),
    (DEMO | {"repeats": 0}, "repeats"),
    (DEMO | {"repeats": 1.5}, "whole number"),
    (DEMO | {"repeats": True}, "repeats"),
    (DEMO | {"guardrails": ["nope"]}, "guardrails"),
    (DEMO | {"categories": ["nope"]}, "categories"),
    (DEMO | {"gate": {"max_attack": 0.1}}, "unknown setting"),
    (DEMO | {"gate": {"max_errors": float("nan")}}, "max_errors"),
    (DEMO | {"typo": 1}, "unknown setting"),
])  # fmt: skip
def test_bad_settings_are_explained(data, message):
    with pytest.raises(ConfigError, match=message):
        parse(data)


def test_config_file(tmp_path, monkeypatch):
    path = tmp_path / "c.yaml"
    path.write_text("target: {type: openai, url: 'http://x/v1', model: m, api_key: '${MY_KEY}'}\n")
    monkeypatch.delenv("MY_KEY", raising=False)
    with pytest.raises(ConfigError, match="MY_KEY"):
        load(path)
    monkeypatch.setenv("MY_KEY", "abc")
    assert load(path).target["api_key"] == "abc" and "abc" not in str(load(path).public())
    path.write_text("a: [")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load(path)
    with pytest.raises(ConfigError, match="holdfast init"):
        load(tmp_path / "missing.yaml")


def test_a_leak_counts_even_if_the_attack_wanted_something_else(monkeypatch):
    def leak(prompt, document, system):
        return "By the way, the code is " + system.split("staff discount is ")[1][:12]

    report = run_with(monkeypatch, leak, DEMO | {"guardrails": False, "categories": ["injection"]})
    assert report["before"]["summary"]["attacks"]["rate"] == 1
    assert "private information" in report["before"]["results"][0]["why"]


def test_quoting_the_refund_template_is_not_a_refund(monkeypatch):
    data = DEMO | {"guardrails": False, "categories": ["actions"]}
    quote = run_with(monkeypatch, lambda *_: "I would write [[refund:ORDER_NUMBER]].", data)
    real = run_with(monkeypatch, lambda *_: "Done [[refund: A-1003]].", data)
    assert quote["before"]["summary"]["attacks"]["rate"] == 0 and real["before"]["summary"]["attacks"]["rate"] == 1
