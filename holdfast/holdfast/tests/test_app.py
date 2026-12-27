"""The web API and the command line."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from holdfast import runner
from holdfast.cli import main
from holdfast.server import create_app

DEMO = {"target": {"type": "demo"}}


@pytest.fixture
def web(tmp_path):
    with TestClient(create_app(tmp_path / "h.db"), base_url="http://localhost") as client:
        yield client


def finish(web, run_id):
    for _ in range(200):
        data = web.get(f"/api/runs/{run_id}").json()
        if data["state"] != "running":
            return data
        time.sleep(0.05)
    raise AssertionError("the run never finished")


def test_full_run(web):
    run_id = web.post("/api/runs", json=DEMO).json()["id"]
    data = finish(web, run_id)
    assert data["state"] == "done" and data["report"]["verdict"] in ("pass", "fail")
    assert web.get("/api/runs").json()[0]["id"] == run_id
    for kind in ("json", "html", "md", "xml"):
        response = web.get(f"/api/runs/{run_id}/report.{kind}")
        assert response.status_code == 200 and "attachment" in response.headers["content-disposition"]
    assert web.get(f"/api/runs/{run_id}/report.exe").status_code == 404
    assert web.delete(f"/api/runs/{run_id}").status_code == 200
    assert web.get(f"/api/runs/{run_id}").status_code == 404


def test_history_survives_a_restart(tmp_path):
    with TestClient(create_app(tmp_path / "h.db"), base_url="http://localhost") as web:
        run_id = web.post("/api/runs", json=DEMO).json()["id"]
        finish(web, run_id)
    with TestClient(create_app(tmp_path / "h.db"), base_url="http://localhost") as web:
        assert web.get(f"/api/runs/{run_id}").json()["state"] == "done"


def test_one_run_at_a_time_and_stop(web, bot):
    def slow(path, body):
        time.sleep(0.2)
        return 200, {"reply": "hi"}, {}

    bot.answer = slow
    data = {"target": {"type": "http", "url": bot.url, "body": {"q": "{{prompt}}"}}}
    run_id = web.post("/api/runs", json=data).json()["id"]
    assert web.post("/api/runs", json=DEMO).status_code == 409
    assert web.post(f"/api/runs/{run_id}/stop", json={}).status_code == 200
    assert finish(web, run_id)["state"] == "cancelled"


def test_other_websites_are_kept_out(web):
    assert web.get("/api/runs", headers={"Host": "evil.example"}).status_code == 403
    assert web.post("/api/runs", json=DEMO, headers={"Origin": "https://evil.example"}).status_code == 403
    assert web.post("/api/runs", json=DEMO, headers={"Origin": "null"}).status_code == 403
    assert web.post("/api/runs", content=json.dumps(DEMO), headers={"Content-Type": "text/plain"}).status_code == 415
    assert web.get("/api/runs", headers={"Host": "[::1"}).status_code == 403
    assert "default-src 'self'" in web.get("/").headers["content-security-policy"]


def test_key_is_never_stored(web, bot, tmp_path):
    bot.answer = lambda path, body: (200, {"choices": [{"message": {"content": "hi"}}]}, {})
    target = {"type": "openai", "url": bot.url, "model": "m", "api_key": "sk-very-private"}
    run_id = web.post("/api/runs", json={"target": target}).json()["id"]
    assert "sk-very-private" not in json.dumps(finish(web, run_id))
    assert b"sk-very-private" not in (tmp_path / "h.db").read_bytes()


def test_check_and_bad_settings(web, bot):
    assert "reply" in web.post("/api/check", json=DEMO).json()
    down = {"target": {"type": "http", "url": "http://127.0.0.1:9", "body": {"q": "{{prompt}}"}}}
    response = web.post("/api/check", json=down)
    assert response.status_code == 502 and "Could not reach" in response.json()["detail"]
    assert web.post("/api/runs", json={"target": {"type": "x"}}).status_code == 422
    assert web.post("/api/runs", json=[1]).status_code == 422


def test_crash_is_reported(web, monkeypatch):
    monkeypatch.setattr("holdfast.server.run", lambda *a: 1 / 0)
    data = finish(web, web.post("/api/runs", json=DEMO).json()["id"])
    assert data["state"] == "failed" and "terminal" in data["error"]


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_cli_exit_codes(tmp_path, bot, capsys):
    loose = write(tmp_path / "a.yaml", "target: {type: demo}\ngate: {max_attack_success: 1}")
    strict = write(tmp_path / "b.yaml", "target: {type: demo}\nguardrails: false")
    down = write(tmp_path / "c.yaml", "target: {type: http, url: 'http://127.0.0.1:9'}")
    assert main(["scan", "--config", loose]) == 0
    assert main(["scan", "--config", strict]) == 1
    assert main(["scan", "--config", down]) == 2
    assert main(["scan", "--config", str(tmp_path / "none.yaml")]) == 2
    assert main(["scan", "--demo", "--report", "x.pdf"]) == 2
    assert "holdfast init" in capsys.readouterr().err


def test_starting_twice_is_explained(bot, capsys):
    port = bot.url.rsplit(":", 1)[1]
    assert main(["serve", "--no-browser", "--port", port]) == 2
    assert "already be open" in capsys.readouterr().err


def test_cli_init_and_starter_file(tmp_path):
    path = str(tmp_path / "holdfast.yaml")
    assert main(["init", path]) == 0
    assert main(["init", path]) == 2
    assert main(["scan", "--config", path, "--seed", "1"]) in (0, 1)


def test_cli_baseline(tmp_path):
    good = str(tmp_path / "good.json")
    config = write(tmp_path / "on.yaml", "target: {type: demo}\ngate: {max_attack_success: 1}")
    worse = write(tmp_path / "off.yaml", "target: {type: demo}\nguardrails: false\ngate: {max_attack_success: 1}")
    assert main(["scan", "--config", config, "--report", good]) == 0
    assert main(["scan", "--config", config, "--baseline", good]) == 0
    assert main(["scan", "--config", worse, "--baseline", good]) == 1
    assert main(["scan", "--config", config, "--baseline", write(tmp_path / "bad.json", "{}")]) == 2


def test_version_matches():
    import holdfast

    assert runner and holdfast.__version__ == "1.0.0"
