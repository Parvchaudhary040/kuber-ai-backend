"""Exercise the backend using Compose by default; --local uses a temporary SQLite DB."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def compose(*args: str) -> str:
    result = subprocess.run(["docker", "compose", *args], cwd=ROOT,
                            check=True, capture_output=True, text=True)
    return result.stdout


def verify(request, execute, user: str, now, direct_only: bool):
    headers = {"X-User-ID": user}
    def get(path):
        return request("GET", path, None, headers)
    def post(path, body, **extra):
        return request("POST", path, body, {**headers, **extra})

    assert get("/health")["status"] == "ok"
    if not direct_only:
        reply = post("/chat", {"message": "Is gold a good investment right now?"})
        assert reply["intent"] == "education"
        print("Conversation:", reply["reply"])
        recommendation = post("/chat", {"message": "purchase recommendation"})
        assert recommendation["intent"] == "recommendation"
        assert post("/chat", {"message": "digital gold purchase"})["action"] == "ask_amount"
        quote = post("/chat", {"message": "333.33 rupees"})["quote"]
        assert post("/chat", {"message": "333.33 rupees"})["quote"]["id"] == quote["id"]
    else:
        quote = post("/purchases/quote", {"amount": "333.33"})
    assert quote["grams"] == "0.0333" or quote["price"] != "10000.00"
    assert post("/purchases/quote", {"amount": "333.33"})["id"] == quote["id"]
    path = f"/purchases/{quote['id']}/confirm"
    receipt = post(path, {"confirm": True})
    assert post(path, {"confirm": True}) == receipt
    assert len(get("/purchases")) == 1
    print("Purchase confirmed once:", receipt["id"], receipt["amount"], receipt["grams"])
    start = now + timedelta(days=1)
    body = {"amount": "100.00", "frequency": "daily", "start_date": start.isoformat()}
    if direct_only:
        sip = post("/sips", body)
    else:
        message = f"SIP of Rs 100 daily starting {start.isoformat()}"
        sip = post("/chat", {"message": message})["sip"]
        assert post("/chat", {"message": message})["sip"]["id"] == sip["id"]
    assert post("/sips", body)["id"] == sip["id"]
    execute(start + timedelta(days=2))
    execute(start + timedelta(days=2))  # intentionally retry worker run
    entries = get("/ledger")
    instalments = [entry for entry in entries if entry["source"] == "sip"]
    assert len(entries) == 4
    assert {entry["due_date"] for entry in instalments} == {
        (start + timedelta(days=i)).isoformat() for i in range(3)
    }
    print("Three instalments:", [entry["due_date"] for entry in instalments])
    assert post(f"/sips/{sip['id']}/pause", {})["status"] == "paused"
    execute(start + timedelta(days=6))
    assert len(get("/ledger")) == 4
    assert post(f"/sips/{sip['id']}/cancel", {})["status"] == "cancelled"
    execute(start + timedelta(days=10))
    assert len(get("/ledger")) == 4
    other = request("GET", "/ledger", None, {"X-User-ID": "other-" + uuid4().hex})
    assert not other
    print("Duplicate prevention, pause, cancel, ledger and isolation: PASS")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--direct-only", action="store_true", help="Exercise only the typed transaction endpoints")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    user = "verify-" + uuid4().hex[:12]
    now = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    print("Verification user:", user)
    if args.local:
        from fastapi.testclient import TestClient
        from app.clock import FrozenClock
        from app.db import initialize, make_engine
        from app.main import create_app
        from app.sips import process_due
        with tempfile.TemporaryDirectory() as tmp:
            engine = make_engine(f"sqlite:///{Path(tmp) / 'verify.db'}")
            initialize(engine)
            clock = FrozenClock(datetime.now(timezone.utc))
            app = create_app(engine=engine, clock=clock)
            with TestClient(app) as client:
                def request(method, path, body, headers):
                    response = client.request(method, path, json=body, headers=headers)
                    response.raise_for_status()
                    return response.json()
                def execute(as_of):
                    print("Worker simulation:", process_due(app.state.sessions, app.state.provider, clock, as_of, user))
                verify(request, execute, user, now, args.direct_only)
            engine.dispose()
        print("Local verification PASS (SQLite / direct worker invocation).")
    else:
        def request(method, path, body, headers):
            data = json.dumps(body).encode() if body is not None else None
            with urlopen(Request(args.base_url + path, data=data, method=method,
                                 headers={**headers, "Content-Type": "application/json"}), timeout=15) as response:
                return json.load(response)
        def execute(as_of):
            # These logs are printed by the one-shot worker to stdout.
            print(compose("exec", "-T", "worker", "python", "-m", "app.worker",
                          "--once", "--as-of", as_of.isoformat(), "--user-id", user))
        verify(request, execute, user, now, args.direct_only)
        print("API logs for verification user:")
        logs = compose("logs", "--no-log-prefix", "api")
        for line in logs.splitlines():
            try:
                if json.loads(line).get("user_id") == user:
                    print(line)
            except (ValueError, AttributeError):
                pass
        print("Compose verification PASS.")


if __name__ == "__main__":
    main()
