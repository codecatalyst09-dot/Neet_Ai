"""The OpenAI-compatible client against a real local HTTP server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.agents.llm import LLMBadOutput, LLMUnavailable, OpenAICompatible
from app.agents.prompts import Solved


@pytest.fixture
def server(database):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            h.requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            status, body, *extra = h.replies.pop(0) if len(h.replies) > 1 else h.replies[0]
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            for k, v in (extra[0] if extra else {}).items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    h = HTTPServer(("127.0.0.1", 0), Handler)
    h.requests, h.replies = [], []
    threading.Thread(target=h.serve_forever, daemon=True).start()
    yield h
    h.shutdown()


def say(content, finish="stop"):
    return 200, {"id": "1", "object": "chat.completion", "created": 1, "model": "m", "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
                 "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}]}  # fmt: skip


def client(server):
    return OpenAICompatible(f"http://127.0.0.1:{server.server_port}/v1", "k", "author", "checker", timeout=5)


GOOD = json.dumps({"reasoning": "r", "answer": "B", "arithmetic": "", "confidence": 90})


def test_structured_output_and_usage(server):
    server.replies = [say(GOOD)]
    c = client(server)
    assert c.structured("s", "u", Solved, solver=True).answer == "B"
    sent = server.requests[0]
    assert sent["model"] == "checker" and sent["max_tokens"] > 0
    schema = sent["response_format"]["json_schema"]
    assert schema["strict"] and schema["schema"]["additionalProperties"] is False and set(schema["schema"]["required"]) == set(Solved.model_fields)
    assert (c.usage.tokens_in, c.usage.tokens_out) == (7, 3)


def test_a_model_that_only_takes_the_default_temperature(server):
    server.replies = [(400, {"error": {"message": "Unsupported value: 'temperature'"}}), say("ready")]
    assert client(server).text("s", [{"role": "user", "content": "u"}]) == "ready"
    assert "temperature" in server.requests[0] and "temperature" not in server.requests[1]


@pytest.mark.parametrize("status,word", [(401, "API key"), (404, "does not have the model"), (429, "quota"), (500, "did not respond")])
def test_provider_errors_are_readable(server, status, word):
    server.replies = [(status, {"error": {"message": "x"}})]
    with pytest.raises(LLMUnavailable, match=word):
        client(server).text("s", [{"role": "user", "content": "u"}])


def test_a_per_minute_limit_is_waited_out(server, monkeypatch):
    from app.agents import llm

    naps = []
    monkeypatch.setattr(llm.time, "sleep", naps.append)
    busy = (429, {"error": {"message": "tokens per minute"}}, {"retry-after": "12"})
    server.replies = [busy, busy, say("ready")]
    assert client(server).text("s", [{"role": "user", "content": "u"}]) == "ready"
    assert naps == [13, 13] and len(server.requests) == 3


def test_a_daily_limit_is_reported_at_once(server):
    server.replies = [(429, {"error": {"message": "requests per day"}}, {"retry-after": "864"})]
    with pytest.raises(LLMUnavailable, match="about 14 minutes"):
        client(server).text("s", [{"role": "user", "content": "u"}])
    assert len(server.requests) == 1


def test_a_provider_that_could_not_produce_the_format(server):
    server.replies = [(400, {"error": {"message": "Failed to generate JSON", "code": "json_validate_failed"}})]
    with pytest.raises(LLMBadOutput):
        client(server).structured("s", "u", Solved)


@pytest.mark.parametrize("reply", [say(GOOD, "length"), say("not json"), say('{"answer": "Q"}')])
def test_unusable_answers_are_rejected(server, reply):
    server.replies = [reply]
    with pytest.raises(LLMBadOutput):
        client(server).structured("s", "u", Solved)
