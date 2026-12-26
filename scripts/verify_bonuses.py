"""Verify bonus contracts; --local uses a temporary database and fake speech."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(client, *, local=False):
    headers = {"X-User-ID": "bonus-" + uuid4().hex}

    def call(method, path, body=None, **kwargs):
        response = client.request(method, path, headers=headers, json=body, **kwargs)
        response.raise_for_status()
        return response.json()

    if local:
        from io import BytesIO
        import wave
        audio = BytesIO()
        with wave.open(audio, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            output.writeframes(b"\0\0" * 1600)
        response = client.post("/voice/transcribe", content=audio.getvalue(),
                               headers={**headers, "Content-Type": "audio/wav"})
        response.raise_for_status()
        assert response.json()["requires_review"] is True
        assert call("GET", "/expenses") == []
        command = response.json()["transcript"]
        print("Voice review boundary (mock speech provider): PASS")
    else:
        command = "I spent 125.50 on food"
        print("Live voice not run: use scripts/voice_demo.py with an actual recording and configured Gemini key.")
    expense = call("POST", "/chat", {"message": command})["expense"]
    assert expense["amount"] == "125.50"
    assert call("POST", "/chat", {"message": command})["expense"] == expense
    summary = call("GET", "/expenses/summary")
    assert summary == {"total": "125.50", "count": 1, "by_category": {"food": "125.50"}}
    assert call("POST", "/chat", {"message": "show my total expenses"})["summary"] == summary
    assert client.get("/expenses", headers={"X-User-ID": "other-" + uuid4().hex}).json() == []
    assert call("POST", "/chat", {"message": "What is the gold price?"})["intent"] == "price"
    print("Expense routing, exact totals, retry prevention and isolation: PASS")

    example = json.loads((ROOT / "examples/reconciliation.json").read_text())
    report = call("POST", "/reconciliation", example)
    assert report["unique_charges"] == 3 and len(report["anomalies"]) == 4
    assert {item["code"] for item in report["anomalies"]} == {
        "duplicate_event", "duplicate_charge_record", "double_charge", "missing_confirmation"}
    assert call("GET", "/ledger") == [] and call("GET", "/sips") == []
    assert call("GET", "/expenses/summary") == summary
    print("Reconciliation and no investment-side effects: PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    if args.local:
        from fastapi.testclient import TestClient
        from app.config import Settings
        from app.db import initialize, make_engine
        from app.main import create_app

        class DemoSpeech:
            def transcribe(self, audio, content_type):
                return "I spent 125.50 on food"

        with TemporaryDirectory() as tmp:
            engine = make_engine(f"sqlite:///{Path(tmp) / 'bonus.db'}")
            initialize(engine)
            try:
                with TestClient(create_app(Settings(), engine=engine, speech_provider=DemoSpeech())) as client:
                    verify(client, local=True)
            finally:
                engine.dispose()
    else:
        with httpx.Client(base_url=args.base_url, timeout=15) as client:
            verify(client)


if __name__ == "__main__":
    main()
