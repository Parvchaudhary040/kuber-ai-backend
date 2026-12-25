"""Exercise the backend using Compose by default; --local uses a temporary SQLite DB."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
import json
import logging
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


def check_money(entry):
    amount, price, grams = (Decimal(entry[field]) for field in ("amount", "price", "grams"))
    assert amount.as_tuple().exponent == -2 and price.as_tuple().exponent == -2
    assert grams.as_tuple().exponent == -4
    assert grams == (amount / price).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)


def parse_events(lines):
    for line in lines.splitlines():
        try:
            record = json.loads(line)
            if isinstance(record, dict) and "event" in record:
                yield record
        except ValueError:
            pass


def validate_trace(records, user, expected):
    events = [record for record in records if record.get("user_id") == user]
    def named(name):
        return [record for record in events if record["event"] == name]
    confirmed = named("purchase_confirmed")
    assert len(confirmed) == 1 and confirmed[0]["ledger_id"] == expected["receipt_id"]
    assert confirmed[0]["quote_id"] == expected["quote_id"]
    assert any(record["ledger_id"] == expected["receipt_id"] for record in named("purchase_confirmation_replayed"))
    assert any(record["sip_id"] == expected["sip_id"] for record in named("sip_created"))
    instalments = named("sip_instalment_executed")
    assert len(instalments) == 3
    assert {record["ledger_id"] for record in instalments} == expected["instalment_ids"]
    assert {record["due_date"] for record in instalments} == expected["due_dates"]
    assert all(record["sip_id"] == expected["sip_id"] and record.get("run_id") for record in instalments)
    assert {record["status"] for record in named("sip_status_changed") if record["sip_id"] == expected["sip_id"]} >= {"paused", "cancelled"}
    assert any(record.get("count") == 4 for record in named("ledger_read"))
    started = {record["request_id"] for record in named("request_started")}
    completed = {record["request_id"] for record in named("request_completed")}
    assert started and started == completed
    assert confirmed[0]["request_id"] in completed
    if not expected["direct_only"]:
        received = {record["request_id"] for record in named("chat_received")}
        replied = {record["request_id"] for record in named("chat_replied")}
        assert received and received == replied and received <= completed
    print("Correlated JSON journey logs: PASS")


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
    check_money(quote)
    assert quote["amount"] == "333.33" and quote["status"] == "pending"
    assert post("/purchases/quote", {"amount": "333.33"})["id"] == quote["id"]
    path = f"/purchases/{quote['id']}/confirm"
    receipt = post(path, {"confirm": True})
    check_money(receipt)
    assert receipt["origin_id"] == quote["id"]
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
    for entry in instalments:
        check_money(entry)
        assert entry["amount"] == "100.00" and entry["origin_id"] == sip["id"]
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
    return {"quote_id": quote["id"], "receipt_id": receipt["id"], "sip_id": sip["id"],
            "instalment_ids": {entry["id"] for entry in instalments},
            "due_dates": {entry["due_date"] for entry in instalments}, "direct_only": direct_only}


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
        from app.logging import JsonFormatter, logger
        from app.sips import process_due
        with tempfile.TemporaryDirectory() as tmp:
            engine = make_engine(f"sqlite:///{Path(tmp) / 'verify.db'}")
            initialize(engine)
            clock = FrozenClock(datetime.now(timezone.utc))
            app = create_app(engine=engine, clock=clock)
            records = []
            class Capture(logging.Handler):
                def emit(self, record):
                    records.append(json.loads(JsonFormatter().format(record)))
            capture = Capture()
            logger.addHandler(capture)
            with TestClient(app) as client:
                def request(method, path, body, headers):
                    response = client.request(method, path, json=body, headers=headers)
                    response.raise_for_status()
                    return response.json()
                def execute(as_of):
                    print("Worker simulation:", process_due(app.state.sessions, app.state.provider, clock, as_of, user))
                try:
                    expected = verify(request, execute, user, now, args.direct_only)
                    validate_trace(records, user, expected)
                finally:
                    logger.removeHandler(capture)
            engine.dispose()
        print("Local verification PASS (SQLite / direct worker invocation).")
    else:
        records = []
        def request(method, path, body, headers):
            data = json.dumps(body).encode() if body is not None else None
            with urlopen(Request(args.base_url + path, data=data, method=method,
                                 headers={**headers, "Content-Type": "application/json"}), timeout=15) as response:
                return json.load(response)
        def execute(as_of):
            # These logs are printed by the one-shot worker to stdout.
            output = compose("exec", "-T", "worker", "python", "-m", "app.worker",
                             "--once", "--as-of", as_of.isoformat(), "--user-id", user)
            print(output)
            records.extend(parse_events(output))
        expected = verify(request, execute, user, now, args.direct_only)
        print("API logs for verification user:")
        logs = compose("logs", "--no-log-prefix", "api")
        records.extend(parse_events(logs))
        for record in records:
            if record.get("user_id") == user:
                print(json.dumps(record, ensure_ascii=False))
        validate_trace(records, user, expected)
        print("Compose verification PASS.")


if __name__ == "__main__":
    main()
