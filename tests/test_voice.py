import base64
import json
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import patch
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from app.clock import FrozenClock
from app.config import Settings
from app.db import initialize, make_engine
from app.main import create_app
from app.voice import GeminiSpeechProvider


class FakeSpeech:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, content_type):
        assert audio.startswith(b"RIFF") and content_type == "audio/wav"
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


@pytest.fixture
def voice_client(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'voice.db'}")
    initialize(engine)
    app = create_app(Settings(), engine=engine, clock=FrozenClock(datetime(2028, 1, 30, tzinfo=timezone.utc)))
    app.state.speech_provider = FakeSpeech("Buy gold for 500 rupees")
    with TestClient(app) as client:
        yield client
    engine.dispose()


def recording():
    buffer = BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(b"\0\0" * 1600)
    return buffer.getvalue()


HEADERS = {"X-User-ID": "voice-user", "Content-Type": "audio/wav"}


def upload(client, audio=None, headers=HEADERS):
    return client.post("/voice/transcribe", content=recording() if audio is None else audio, headers=headers)


def test_voice_review_then_purchase(voice_client):
    response = upload(voice_client)
    assert response.status_code == 200
    assert response.json() == {"transcript": "Buy gold for 500 rupees", "requires_review": True}
    headers = {"X-User-ID": "voice-user"}
    assert voice_client.get("/ledger", headers=headers).json() == []
    assert voice_client.get("/sips", headers=headers).json() == []
    quote = voice_client.post("/chat", json={"message": response.json()["transcript"]}, headers=headers).json()["quote"]
    assert quote["amount"] == "500.00"
    assert voice_client.get("/ledger", headers=headers).json() == []
    # Even transcription of an exact confirmation cannot charge.
    voice_client.app.state.speech_provider = FakeSpeech(f"confirm {quote['id']}")
    assert upload(voice_client).status_code == 200
    assert voice_client.get("/ledger", headers=headers).json() == []
    receipt = voice_client.post(f"/purchases/{quote['id']}/confirm", json={"confirm": True}, headers=headers)
    assert receipt.status_code == 200
    assert len(voice_client.get("/ledger", headers=headers).json()) == 1


@pytest.mark.parametrize("text,status", [(None, 503), (httpx.ReadTimeout("secret"), 503), ({}, 422), (" ", 422), ("a" * 2001, 422)])
def test_voice_failure_does_not_break_chat(voice_client, text, status):
    voice_client.app.state.speech_provider = None if text is None else FakeSpeech(text)
    response = upload(voice_client)
    assert response.status_code == status and "secret" not in response.text
    assert voice_client.post("/chat", json={"message": "What is gold price?"}, headers={"X-User-ID": "voice-user"}).status_code == 200


def test_voice_auth_and_size(voice_client):
    assert upload(voice_client, headers={"Content-Type": "audio/wav"}).status_code == 422
    assert upload(voice_client, headers={**HEADERS, "Content-Type": "text/plain"}).status_code == 415
    assert upload(voice_client, audio=b"").status_code == 400
    with patch("app.main.MAX_AUDIO_BYTES", 50):
        assert upload(voice_client).status_code == 413


def test_gemini_contract():
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent")
    result = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"thought": True, "text": "ignored reasoning"}, {"text": json.dumps({"transcript": "sona kharido"})}
    ]}}]}
    with patch("app.gemini.httpx.post", return_value=httpx.Response(200, json=result, request=request)) as post:
        assert GeminiSpeechProvider("test-key", "gemini-test").transcribe(recording(), "audio/x-wav") == "sona kharido"
    args, kwargs = post.call_args
    assert args == (str(request.url),)
    assert kwargs["headers"] == {"x-goog-api-key": "test-key"}
    inline = kwargs["json"]["contents"][0]["parts"][0]["inlineData"]
    assert inline["mimeType"] == "audio/wav" and base64.b64decode(inline["data"]) == recording()
    assert kwargs["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert kwargs["json"]["generationConfig"]["responseJsonSchema"]["required"] == ["transcript"]


@pytest.mark.parametrize("response_body,status,expected", [
    ({"error": {"message": "test-key"}}, 429, 503),
    ({"candidates": []}, 200, 503),
    ({"candidates": [{"finishReason": "SAFETY"}]}, 200, 503),
    ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "bad json"}]}}]}, 200, 503),
    ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"transcript":""}'}]}}]}, 200, 422),
])
def test_gemini_voice_http_failures(voice_client, response_body, status, expected):
    voice_client.app.state.speech_provider = GeminiSpeechProvider("test-key", "gemini-test")
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent")
    with patch("app.gemini.httpx.post", return_value=httpx.Response(status, json=response_body, request=request)):
        response = upload(voice_client)
    assert response.status_code == expected and "test-key" not in response.text


def test_configured_key_enables_voice_without_enabling_llm(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'config.db'}")
    try:
        app = create_app(Settings(gemini_api_key="test-key", gemini_model="gemini-test"), engine=engine)
        assert isinstance(app.state.speech_provider, GeminiSpeechProvider)
        assert app.state.speech_provider.model == "gemini-test"
        assert app.state.classifier is None
    finally:
        engine.dispose()
