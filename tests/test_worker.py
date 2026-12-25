from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.clock import FrozenClock
from app.db import initialize, make_engine
from app.main import create_app
from app.price import FixedPriceProvider
from app.sips import next_date


class WorkerTests(unittest.TestCase):
    def test_calendar(self):
        self.assertEqual(next_date(date(2027, 1, 31), "monthly", 31), date(2027, 2, 28))
        self.assertEqual(next_date(date(2027, 2, 28), "monthly", 31), date(2027, 3, 31))
        self.assertEqual(next_date(date(2027, 12, 31), "monthly", 31), date(2028, 1, 31))
        self.assertEqual(next_date(date(2028, 1, 31), "monthly", 31), date(2028, 2, 29))
        self.assertEqual(next_date(date(2028, 2, 29), "weekly", 29), date(2028, 3, 7))

    def test_actual_one_shot_worker_process_restarts_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            url = f"sqlite:///{Path(tmp) / 'worker.db'}"
            engine = make_engine(url)
            initialize(engine)
            clock = FrozenClock(datetime(2028, 1, 30, tzinfo=timezone.utc))
            app = create_app(engine=engine, clock=clock, provider=FixedPriceProvider(Decimal("10000.00")))
            with TestClient(app) as client:
                headers = {"X-User-ID": "worker-user"}
                created = client.post("/sips", headers=headers, json={"amount": "100", "frequency": "daily"})
                self.assertEqual(created.status_code, 200, created.text)
                root = Path(__file__).resolve().parents[1]
                command = [sys.executable, "-m", "app.worker", "--once", "--as-of", "2028-02-02",
                           "--user-id", "worker-user"]
                def run(mode):
                    process = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                             env={**os.environ, "DATABASE_URL": url,
                                                  "DEMO_MODE": "true", "GOLD_PRICE_MODE": mode,
                                                  "GOLD_PRICE_INR": "10000.00"}, timeout=30)
                    self.assertEqual(process.returncode, 0, process.stderr)
                    return [json.loads(line) for line in process.stdout.splitlines()]
                failed = run("fail")
                self.assertTrue(any(x["event"] == "sip_instalment_deferred" and
                                    x["user_id"] == "worker-user" for x in failed))
                self.assertEqual(client.get("/ledger", headers=headers).json(), [])
                first = run("fixed")
                logged = [x for x in first if x["event"] == "sip_instalment_executed"]
                self.assertEqual(len(logged), 3)
                self.assertTrue(all(x["user_id"] == "worker-user" and x["ledger_id"] for x in logged))
                second = run("fixed")
                self.assertFalse(any(x["event"] == "sip_instalment_executed" for x in second))
                self.assertEqual(len(client.get("/ledger", headers=headers).json()), 3)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
