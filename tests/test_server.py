"""The WebSocket between the panel and the agent. The test plays the part of the panel."""
import pytest
from fake_gemini import FakeGemini, call
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from purchaseiq import server

PANEL = {"origin": "chrome-extension://abcdefghijklmnop"}
PAGE = {"url": "https://shop.example/p/1", "site": "Test Shop", "title": "Sony X5 Headphones", "price": 1000, "read_at": 0}


@pytest.fixture(autouse=True)
def test_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "RUNS", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")


def talk(panel, until="done", answers=None):
    """Collect the messages, and answer what the agent asks the browser."""
    messages = []
    while not messages or messages[-1]["type"] != until:
        message = panel.receive_json()
        messages.append(message)
        if message["type"] == "browser":
            value = (answers or {}).get(message["action"])
            panel.send_json({"type": "browser_result", "id": message["id"], "ok": value is not None, "value": value, "error": "no such tab"})
    return messages


def test_a_question_from_the_panel_to_the_answer(monkeypatch, tmp_path):
    with FakeGemini([call("read_product")], [{"text": "It costs ₹1,000."}]) as fake, TestClient(server.app) as client:
        monkeypatch.setenv("GEMINI_BASE_URL", fake.url)
        with client.websocket_connect("/agent", headers=PANEL) as panel:
            assert panel.receive_json() == {"type": "hello", "model": "test-model", "ready": True}
            panel.send_json({"type": "start", "question": "What does this cost?"})
            messages = talk(panel, answers={"read_own_tab": PAGE})
            assert [m["type"] for m in messages] == ["question", "query", "response", "tool_call", "browser", "tool_result", "query", "response", "answer", "done"]
            assert messages[5]["content"]["store"] == "Test Shop"
            panel.send_json({"type": "log"})
            log = panel.receive_json()["text"]
    assert "Model: test-model" in log and "**Final answer:**" in log and "test-key" not in log
    assert next(tmp_path.glob("*.md")).read_text(encoding="utf-8").splitlines()[3:] == log.splitlines()[3:]  # every chat is also saved


def test_an_error_in_the_browser_reaches_the_llm_as_a_tool_error(monkeypatch):
    with FakeGemini([call("read_product")], [{"text": "Please open a product page."}]) as fake, TestClient(server.app) as client:
        monkeypatch.setenv("GEMINI_BASE_URL", fake.url)
        with client.websocket_connect("/agent", headers=PANEL) as panel:
            panel.receive_json()
            panel.send_json({"type": "start", "question": "Is this good?"})
            result = next(m for m in talk(panel) if m["type"] == "tool_result")
    assert not result["ok"] and "This tab cannot be read" in result["content"]["error"]


def test_stop_and_a_plain_llm_without_tools(monkeypatch):
    with FakeGemini([call("read_product")], [{"text": "I cannot see your page."}]) as fake, TestClient(server.app) as client:
        monkeypatch.setenv("GEMINI_BASE_URL", fake.url)
        with client.websocket_connect("/agent", headers=PANEL) as panel:
            panel.receive_json()
            panel.send_json({"type": "start", "question": "Is this good?"})
            while panel.receive_json()["type"] != "browser":
                pass
            panel.send_json({"type": "stop"})  # while the browser is still reading
            assert [m.get("text") for m in talk(panel)] == ["Stopped by you.", None]
            panel.send_json({"type": "start", "question": "And now?", "plain": True})
            assert talk(panel)[-2] == {"type": "answer", "text": "I cannot see your page."}
    assert "tools" in fake.requests[0] and "tools" not in fake.requests[1]
    assert len(fake.requests[1]["contents"]) == 1  # the stopped run left nothing behind


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1:8765", ""])
def test_a_website_cannot_use_the_agent(origin):
    with TestClient(server.app) as client, pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/agent", headers={"origin": origin}):
            pass


def test_without_a_key_the_panel_is_told(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    with TestClient(server.app) as client:
        assert client.get("/").json() == {"app": "PurchaseIQ", "model": "test-model", "key_found": False}
        assert "text/html" in client.get("/demo/").headers["content-type"]
        with client.websocket_connect("/agent", headers=PANEL) as panel:
            assert panel.receive_json()["ready"] is False
