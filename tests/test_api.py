from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import os
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.clock import FrozenClock
from app.db import initialize, make_engine
from app.main import create_app
from app.price import FailingPriceProvider
from app.sips import process_due


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{Path(self.temp.name) / 'test.db'}")
        self.engine = make_engine(url)
        initialize(self.engine)
        self.clock = FrozenClock(datetime(2028, 1, 30, 10, tzinfo=timezone.utc))
        self.app = create_app(engine=self.engine, clock=self.clock)
        self.client = TestClient(self.app)
        self.user = "test-" + uuid4().hex
        self.headers = {"X-User-ID": self.user}
        self.other = {"X-User-ID": "other-" + uuid4().hex}

    def tearDown(self):
        self.client.close()
        self.engine.dispose()
        self.temp.cleanup()

    def test_chat_demo_serves_local_assets_without_changing_api(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["content-type"])
        self.assertIn('id="composer"', page.text)
        for asset in ("style.css", "chat.js", "mark.svg", "sunrise.webp"):
            self.assertIn("/assets/" + asset, page.text)
            self.assertEqual(self.client.get("/assets/" + asset).status_code, 200)
        self.assertEqual(self.client.get("/assets/.env").status_code, 404)
        self.assertEqual(self.client.get("/assets/%2e%2e/main.py").status_code, 404)
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/chat", paths)
        self.assertNotIn("/", paths)
        self.assertNotIn("/demo/sample-log", paths)
        sample = self.client.get("/demo/sample-log").json()
        report = self.post("/reconciliation", sample).json()
        self.assertIn("double_charge", [item["code"] for item in report["anomalies"]])
        self.assertEqual(self.entries(), [])

    def post(self, endpoint, body, *, key=None, headers=None):
        headers = dict(headers or self.headers)
        if key:
            headers["Idempotency-Key"] = key
        return self.client.post(endpoint, json=body, headers=headers)

    def entries(self):
        response = self.client.get("/ledger", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def quote(self, amount="333.33", key=None):
        response = self.post("/purchases/quote", {"amount": amount}, key=key)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def sip(self, amount="500", frequency="monthly", **extra):
        response = self.post("/sips", {"amount": amount, "frequency": frequency, **extra})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_health_and_input(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/ledger").status_code, 422)
        self.assertEqual(self.client.get("/ledger", headers={"X-User-ID": "x y"}).status_code, 400)
        self.assertEqual(self.post("/purchases/quote", {"amount": 333.33}).status_code, 422)
        for amount in ("-5000", "100000000000", "0.5", "1.001", "0"):
            self.assertEqual(self.post("/purchases/quote", {"amount": amount}).status_code, 400)

    def test_full_purchase_and_duplicate(self):
        quote = self.quote()
        self.assertEqual(quote["grams"], "0.0333")
        self.assertEqual(quote, self.quote())
        self.assertEqual(self.entries(), [])
        path = "/purchases/" + quote["id"] + "/confirm"
        self.assertEqual(self.post(path, {"confirm": False}).status_code, 400)
        self.assertEqual(self.post(path, {"confirm": "true"}).status_code, 422)
        self.assertEqual(self.post(path, {"confirm": True}, headers=self.other).status_code, 404)
        first = self.post(path, {"confirm": True})
        second = self.post(path, {"confirm": True})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.entries(), [first.json()])
        self.assertEqual(self.client.get("/purchases", headers=self.headers).json(), [first.json()])
        self.assertEqual(self.client.get("/ledger", headers=self.other).json(), [])
        # A deliberate new intent uses a distinct key.
        self.assertNotEqual(self.quote(key="new-purchase")["id"], quote["id"])

    def test_quote_key_conflict_and_expiry(self):
        quote = self.quote(key="request-1")
        self.assertEqual(self.post("/purchases/quote", {"amount": "10"}, key="request-1").status_code, 409)
        self.clock.value += timedelta(minutes=10)
        response = self.post("/purchases/" + quote["id"] + "/confirm", {"confirm": True})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.entries(), [])

    def test_price_dependency_failure(self):
        quote = self.quote("10")
        self.app.state.provider = FailingPriceProvider()
        self.assertEqual(self.client.get("/gold/price").status_code, 503)
        self.assertEqual(self.post("/purchases/quote", {"amount": "50"}).status_code, 503)
        self.assertEqual(self.entries(), [])
        # Existing unexpired quote is locked at quoted price.
        self.assertEqual(self.post("/purchases/" + quote["id"] + "/confirm", {"confirm": True}).status_code, 200)
        self.assertEqual(len(self.entries()), 1)

    def test_immutable_ledger(self):
        quote = self.quote()
        receipt = self.post("/purchases/" + quote["id"] + "/confirm", {"confirm": True}).json()
        for sql in ("UPDATE ledger SET amount=1 WHERE id=:id", "DELETE FROM ledger WHERE id=:id"):
            with self.assertRaises(DBAPIError):
                with self.engine.begin() as connection:
                    connection.execute(text(sql), {"id": receipt["id"]})
        self.assertEqual(self.entries(), [receipt])

    def test_concurrent_confirmation(self):
        quote = self.quote("10")
        path = "/purchases/" + quote["id"] + "/confirm"

        def confirm(_):
            with TestClient(self.app) as client:
                response = client.post(path, json={"confirm": True}, headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()["id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(confirm, range(12)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(self.entries()), 1)

    def test_concurrent_request_creation(self):
        def create(_):
            with TestClient(self.app) as client:
                quote = client.post("/purchases/quote", json={"amount": "50"}, headers=self.headers)
                sip = client.post("/sips", json={"amount": "100", "frequency": "daily"}, headers=self.headers)
                self.assertEqual(quote.status_code, 200, quote.text)
                self.assertEqual(sip.status_code, 200, sip.text)
                return quote.json()["id"], sip.json()["id"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(create, range(8)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(self.entries(), [])

    def test_monthly_three_instalments_restarts_and_unique_due(self):
        sip = self.sip(anchor_day=31)
        self.assertEqual(sip, self.sip(anchor_day=31))
        self.assertEqual(sip["start_date"], "2028-01-31")
        result = process_due(self.app.state.sessions, self.app.state.provider, self.clock, date(2028, 3, 31), self.user)
        self.assertEqual(result, {"executed": 3, "failed": 0})
        # New session factory emulates process restart.
        from app.db import make_sessions
        result = process_due(make_sessions(self.engine), self.app.state.provider, self.clock, date(2028, 3, 31), self.user)
        self.assertEqual(result["executed"], 0)
        self.assertEqual(sorted(x["due_date"] for x in self.entries()), ["2028-01-31", "2028-02-29", "2028-03-31"])

    def test_daily_weekly_pause_resume_cancel_and_isolation(self):
        daily = self.sip("100", "daily")
        weekly = self.sip("1000", "weekly")
        self.assertEqual(daily["next_due"], "2028-01-31")
        self.assertEqual(weekly["next_due"], "2028-01-31")
        self.assertEqual(self.post("/sips", {"amount": "1000", "frequency": "weekly", "start_date": "2028-01-29"}).status_code, 400)
        self.assertEqual(self.post(f"/sips/{daily['id']}/pause", {}, headers=self.other).status_code, 404)
        self.assertEqual(self.post(f"/sips/{daily['id']}/pause", {}).json()["status"], "paused")
        self.clock.value += timedelta(days=9)
        resumed = self.post(f"/sips/{daily['id']}/resume", {}).json()
        self.assertEqual(resumed["next_due"], "2028-02-08")
        self.assertEqual(self.post(f"/sips/{daily['id']}/cancel", {}).json()["status"], "cancelled")
        self.assertEqual(self.post(f"/sips/{daily['id']}/resume", {}).status_code, 409)
        result = process_due(self.app.state.sessions, self.app.state.provider, self.clock, user_id=self.user)
        self.assertEqual(result["executed"], 2)  # only weekly Jan 31 and Feb 7
        self.assertTrue(all(x["origin_id"] == weekly["id"] for x in self.entries()))
        self.assertEqual(self.client.get("/sips", headers=self.other).json(), [])

    def test_sip_failure_rollback_and_retry(self):
        sip = self.sip("100", "daily")
        due = date(2028, 1, 31)
        result = process_due(self.app.state.sessions, FailingPriceProvider(), self.clock, due, self.user)
        self.assertEqual(result, {"executed": 0, "failed": 1})
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.client.get("/sips", headers=self.headers).json()[0]["next_due"], sip["next_due"])
        result = process_due(self.app.state.sessions, self.app.state.provider, self.clock, due, self.user)
        self.assertEqual(result["executed"], 1)
        self.assertEqual(len(self.entries()), 1)

    def test_concurrent_sip_execution(self):
        self.sip("100", "daily")

        def run(_):
            return process_due(self.app.state.sessions, self.app.state.provider,
                               self.clock, date(2028, 2, 2), self.user)["executed"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(4)))
        self.assertEqual(sum(results), 3)
        self.assertEqual(len(self.entries()), 3)

    def test_sip_key_conflict(self):
        body = {"amount": "100", "frequency": "daily"}
        first = self.post("/sips", body, key="same").json()
        self.assertEqual(first, self.post("/sips", body, key="same").json())
        self.assertEqual(self.post("/sips", {**body, "frequency": "weekly"}, key="same").status_code, 409)


if __name__ == "__main__":
    unittest.main()
