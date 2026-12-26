"""Independent regression probes from the strict submission review."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.clock import FrozenClock
from app.config import Settings
from app.db import initialize, make_engine
from app.intents import GeminiIntentProvider, classify, make_intent_provider
from app.logging import logger
from app.main import create_app
from app.price import FailingPriceProvider
from app.sips import process_due
from scripts.verify import check_money, validate_trace


class AdversarialReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.url = f"sqlite:///{Path(self.tmp.name) / 'review.db'}"
        self.engine = make_engine(self.url)
        initialize(self.engine)
        self.clock = FrozenClock(datetime(2028, 1, 30, 10, tzinfo=timezone.utc))
        self.app = create_app(engine=self.engine, clock=self.clock)
        self.client = TestClient(self.app)
        self.user = "review-" + uuid4().hex

    def tearDown(self):
        self.client.close()
        self.engine.dispose()
        self.tmp.cleanup()

    def request(self, method, path, body=None, *, user=None, key=None):
        headers = {"X-User-ID": user or self.user}
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.client.request(method, path, json=body, headers=headers)

    def chat(self, message, *, user=None, key=None):
        response = self.request("POST", "/chat", {"message": message}, user=user, key=key)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def sips(self, user=None):
        return self.request("GET", "/sips", user=user).json()

    def ledger(self, user=None):
        return self.request("GET", "/ledger", user=user).json()

    def test_sip_requires_clear_gold_authorization(self):
        cases = [
            "Don't actually start a SIP of Rs 500 daily",
            "I don't want to start a SIP of Rs 500 daily",
            "Explain a SIP of Rs 500 monthly",
            "SIP of Rs 100 daily in mutual funds",
            "I am thinking about a SIP of 500 monthly",
            "Start a SIP of Rs 100 monthly from February",
            "SIP of 500 monthly starting on the first Monday",
            "Not now; SIP of Rs 900 daily",
            "SIP of Rs 100 monthly in silver",
            "Mujhe SIP abhi nahi chahiye 300 daily",
            "I have a SIP of Rs 100 daily",
            "My SIP is Rs 100 daily",
            "I want to know about a SIP of Rs 100 daily",
            "No SIP of 100 daily",
            "SIP of Rs 100 daily without my consent",
            "Someone suggested a SIP of Rs 100 daily",
            "I read about a SIP of Rs 100 daily",
        ]
        for i, message in enumerate(cases):
            with self.subTest(message=message):
                user = f"review-consent-{i}"
                result = self.chat(message, user=user)
                self.assertIsNone(result["sip"], message)
                self.assertEqual(self.sips(user), [], message)

    def test_money_token_boundaries_and_hinglish(self):
        unsafe = [
            "Buy gold worth \u22125000",
            "Buy gold worth - 5000",
            "Buy gold for 1e-3",
            "Buy gold for 1e+5",
            "Buy gold for 10 USD",
            "Buy gold for 1 lakh",
            "SIP of 1 lakh daily",
            "Buy gold for 50 paise",
            "SIP of 10 million daily",
            "Buy gold for 100 cents",
        ]
        for message in unsafe:
            with self.subTest(message=message):
                data = self.chat(message)
                self.assertIsNone(data["quote"], message)
                self.assertIsNone(data["sip"], message)
        for message, amount in [
            ("Buy gold for 500.", "500.00"),
            ("Buy gold for Rs.500", "500.00"),
            ("2 hazaar ka sona kharid do", "2000.00"),
            ("Buy gold for 2k", "2000.00"),
        ]:
            with self.subTest(message=message):
                quote = self.chat(message)["quote"]
                self.assertIsNotNone(quote)
                self.assertEqual(quote["amount"], amount)
        self.assertEqual(self.chat("SIP of 2k daily")["sip"]["amount"], "2000.00")
        self.assertEqual(self.ledger(), [])

    def test_ambiguous_management_cannot_change_wrong_sip(self):
        plan = self.chat("SIP of Rs 100 daily")["sip"]
        for message in (
            "Cancel my SIP and resume it",
            "Pause SIP 1234",
            "Pause my SIP of 500",
            "Please don't pause my SIP",
            "Pause my SIP if gold prices go up",
            "Cancel SIP other-account",
        ):
            with self.subTest(message=message):
                result = self.chat(message)
                self.assertIsNone(result["sip"])
                self.assertEqual(self.sips()[0]["status"], "active")
        self.assertEqual(self.chat(f"Pause SIP {plan['id']}")["sip"]["status"], "paused")

    def test_management_polite_paraphrase(self):
        plan = self.chat("SIP of Rs 100 daily")["sip"]
        self.assertEqual(self.chat("mera SIP abhi pause kar do")["sip"]["status"], "paused")
        self.assertEqual(self.chat("I want to cancel my SIP")["sip"]["id"], plan["id"])
        self.assertEqual(self.sips()[0]["status"], "cancelled")

    def test_bare_confirmation_reports_actual_quote_state(self):
        quote = self.chat("Buy gold for 100")["quote"]
        receipt = self.request("POST", f"/purchases/{quote['id']}/confirm", {"confirm": True}).json()
        reply = self.chat("yes")
        self.assertEqual(reply["quote"]["status"], "confirmed")
        self.assertEqual(reply["quote"]["receipt_id"], receipt["id"])
        self.chat("Buy gold for 200")
        self.clock.value += timedelta(minutes=11)
        self.assertEqual(self.chat("yes")["code"], "quote_expired")
        self.assertEqual(self.ledger(), [receipt])

    def test_semantically_equivalent_sips_and_relative_retry(self):
        first = self.chat("SIP of Rs 100 daily")["sip"]
        relative = self.chat("SIP of Rs 100 daily starting tomorrow")["sip"]
        explicit = self.request("POST", "/sips", {"amount": "100.00", "frequency": "daily",
                                                   "start_date": first["start_date"]}).json()
        self.assertEqual(first["id"], relative["id"])
        self.assertEqual(first["id"], explicit["id"])
        self.clock.value += timedelta(days=1)
        self.assertEqual(first["id"], self.chat("SIP of Rs 100 daily starting tomorrow")["sip"]["id"])
        self.assertEqual(len(self.sips()), 1)
        intended = self.chat("SIP of Rs 100 daily", key="deliberate-second-plan")["sip"]
        self.assertNotEqual(first["id"], intended["id"])

    def test_reused_quote_truthfully_represents_confirmation_and_expiry(self):
        quote = self.chat("Buy gold worth 333.33")["quote"]
        self.assertEqual(quote["status"], "pending")
        receipt = self.request("POST", f"/purchases/{quote['id']}/confirm", {"confirm": True}).json()
        replay = self.chat("Buy gold worth 333.33")
        self.assertEqual(replay["quote"]["status"], "confirmed")
        self.assertFalse(replay["quote"]["requires_confirmation"])
        self.assertEqual(replay["quote"]["receipt_id"], receipt["id"])
        self.assertNotIn("nothing has been charged", replay["reply"].lower())
        self.assertEqual(self.ledger(), [receipt])
        pending = self.chat("Buy gold worth 31")["quote"]
        self.clock.value += timedelta(minutes=11)
        expired = self.chat("Buy gold worth 31")
        self.assertEqual(expired["quote"]["id"], pending["id"])
        self.assertEqual(expired["quote"]["status"], "expired")
        self.assertFalse(expired["quote"]["requires_confirmation"])
        self.assertEqual(expired["code"], "quote_expired")
        self.assertEqual(self.ledger(), [receipt])

    def test_abandoned_amount_prompt_is_cleared(self):
        self.assertEqual(self.chat("I want to buy gold")["action"], "ask_amount")
        self.chat("Actually don't buy gold")
        self.assertIsNone(self.chat("500 rupees")["quote"])
        self.assertEqual(self.ledger(), [])

    def test_ledger_purchase_origin_uniqueness_and_valid_due_date(self):
        quote = self.chat("Buy gold worth 100")["quote"]
        ledger = self.request("POST", f"/purchases/{quote['id']}/confirm", {"confirm": True}).json()
        statement = text("""
            INSERT INTO ledger (id, user_id, source, origin_id, execution_key, due_date,
                amount, grams, price, created_at)
            VALUES (:id, :owner, :source, :origin, :key, :due, 100, 0.0100, 10000, :created)
        """)
        for source, origin, due in (
            ("purchase", quote["id"], None),
            ("purchase", "other-origin", "2028-01-30"),
            ("sip", "other-origin", None),
        ):
            with self.subTest(source=source, due=due):
                with self.assertRaises(DBAPIError):
                    with self.engine.begin() as conn:
                        conn.execute(statement, {"id": str(uuid4()), "owner": self.user,
                            "source": source, "origin": origin, "key": str(uuid4()),
                            "due": due, "created": ledger["created_at"]})
        self.assertEqual(self.ledger(), [ledger])

    def test_far_future_start_is_rejected_cleanly(self):
        result = self.request("POST", "/sips", {"amount": "100", "frequency": "daily",
                                                   "start_date": "9999-12-31"})
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.sips(), [])

    def test_price_and_failed_worker_logs_link_to_journey(self):
        records = []
        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record)
        handler = Capture()
        logger.addHandler(handler)
        try:
            self.request("GET", "/gold/price")
            sip = self.chat("SIP of Rs 100 daily")["sip"]
            process_due(self.app.state.sessions, FailingPriceProvider(), self.clock,
                        date(2028, 1, 31), self.user)
            self.ledger()
        finally:
            logger.removeHandler(handler)
        fields = [(r.getMessage(), r.fields) for r in records if r.fields.get("user_id") == self.user]
        self.assertTrue(any(name == "gold_price_quoted" and field.get("price") == Decimal("10000.00")
                            and field.get("request_id") for name, field in fields))
        self.assertTrue(any(name == "sip_instalment_deferred" and
                            field.get("due_date") == date(2028, 1, 31) and field.get("sip_id") == sip["id"]
                            and field.get("run_id") for name, field in fields))
        self.assertTrue(any(name == "ledger_read" and field.get("count") == 0
                            and field.get("request_id") for name, field in fields))

    def test_api_database_reopen_and_replay_after_price_failure(self):
        quote = self.chat("Buy gold for 10")["quote"]
        path = f"/purchases/{quote['id']}/confirm"
        receipt = self.request("POST", path, {"confirm": True}).json()
        self.client.close()
        self.engine.dispose()
        self.engine = make_engine(self.url)
        initialize(self.engine)
        self.app = create_app(engine=self.engine, clock=self.clock, provider=FailingPriceProvider())
        self.client = TestClient(self.app)
        self.clock.value += timedelta(days=2)
        self.assertEqual(self.request("POST", path, {"confirm": True}).json(), receipt)
        self.assertEqual(self.ledger(), [receipt])
        self.assertEqual(self.request("POST", path, {"confirm": True}, user="other").status_code, 404)

    def test_pause_execution_race_and_repeat(self):
        sip = self.chat("SIP of Rs 100 daily")["sip"]
        def work():
            return process_due(self.app.state.sessions, self.app.state.provider, self.clock,
                               date(2028, 1, 31), self.user)
        def pause():
            return self.request("POST", f"/sips/{sip['id']}/pause", {}).json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            run = pool.submit(work)
            paused = pool.submit(pause)
            result = run.result()
            self.assertEqual(paused.result()["status"], "paused")
        self.assertIn(result["executed"], (0, 1))
        self.assertEqual(len(self.ledger()), result["executed"])
        self.assertEqual(work()["executed"], 0)

    def test_simultaneous_equivalent_sip_requests(self):
        def create(i):
            if i % 2:
                return self.chat("SIP of Rs 100 daily starting tomorrow")["sip"]
            response = self.request("POST", "/sips", {"amount": "100", "frequency": "daily",
                                                       "start_date": "2028-01-31"})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()
        with ThreadPoolExecutor(max_workers=6) as pool:
            plans = list(pool.map(create, range(10)))
        self.assertEqual(len({plan["id"] for plan in plans}), 1)
        self.assertEqual(len(self.sips()), 1)

    def test_token_mode_rejects_spoofed_user_headers(self):
        tokens = {"alice": "synthetic-alice-token", "bob": "synthetic-bob-token"}
        app = create_app(Settings(auth_mode="token", user_tokens=tokens),
                         engine=self.engine, clock=self.clock)
        with TestClient(app) as client:
            alice = {"X-User-ID": "alice", "Authorization": "Bearer " + tokens["alice"]}
            bob = {"X-User-ID": "bob", "Authorization": "Bearer " + tokens["bob"]}
            quote = client.post("/purchases/quote", json={"amount": "100"}, headers=alice).json()
            path = f"/purchases/{quote['id']}/confirm"
            self.assertEqual(client.post(path, json={"confirm": True}, headers=bob).status_code, 404)
            self.assertEqual(client.post(path, json={"confirm": True}, headers={**bob, "X-User-ID": "alice"}).status_code, 401)
            self.assertEqual(client.get("/ledger", headers={"X-User-ID": "alice"}).status_code, 401)
            self.assertEqual(client.post(path, json={"confirm": True}, headers=alice).status_code, 200)
            self.assertEqual(client.get("/ledger", headers=bob).json(), [])
            self.assertEqual(len(client.get("/ledger", headers=alice).json()), 1)

    def test_exact_api_decimal_boundary(self):
        for amount in (True, 1.01, "1e3", "1_000", "NaN", "Infinity", "0.999", "1.001", "50000.01", "0"):
            with self.subTest(amount=amount):
                response = self.request("POST", "/purchases/quote", {"amount": amount})
                self.assertIn(response.status_code, (400, 422))
        for amount, grams in (("1.00", "0.0001"), ("50000.00", "5.0000")):
            quote = self.request("POST", "/purchases/quote", {"amount": amount}).json()
            self.assertEqual(quote["amount"], amount)
            self.assertEqual(quote["grams"], grams)
        self.assertEqual(self.ledger(), [])

    def test_db_health_missing_table_and_reinitialization(self):
        with self.engine.begin() as conn:
            conn.execute(text("DROP TABLE sip_request_aliases"))
        self.assertEqual(self.client.get("/health").status_code, 503)
        initialize(self.engine)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_due_worker_database_error_retries_without_loss(self):
        sip = self.chat("SIP of Rs 100 daily")["sip"]
        with patch("app.sips.execute_one", side_effect=SQLAlchemyError("synthetic DB outage")):
            result = process_due(self.app.state.sessions, self.app.state.provider, self.clock,
                                 date(2028, 1, 31), self.user)
        self.assertEqual(result, {"executed": 0, "failed": 1})
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.sips()[0]["next_due"], sip["next_due"])
        self.assertEqual(process_due(self.app.state.sessions, self.app.state.provider, self.clock,
                                     date(2028, 1, 31), self.user), {"executed": 1, "failed": 0})
        self.assertEqual(len(self.ledger()), 1)


class ProviderAndConfigReviewTests(unittest.TestCase):
    def test_verifier_rejects_bad_rounding_and_incomplete_trace(self):
        check_money({"amount": "333.33", "price": "12345.67", "grams": "0.0269"})
        with self.assertRaises(AssertionError):
            check_money({"amount": "333.33", "price": "12345.67", "grams": "0.0270"})
        with self.assertRaises(AssertionError):
            validate_trace([], "test", {"receipt_id": "absent"})

    def test_token_mode_requires_valid_secrets(self):
        for tokens in ({}, {"alice": "short"}, {"alice": "same-random-secret", "bob": "same-random-secret"}):
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                Settings(auth_mode="token", user_tokens=tokens)

    def test_missing_environment_and_invalid_worker_interval(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings.from_env()
            self.assertEqual(settings.llm_provider, "none")
            self.assertEqual(settings.gold_price_inr, Decimal("10000.00"))
            self.assertGreater(settings.sip_poll_seconds, 0)
        for invalid in ("0", "-5", "bad"):
            with self.subTest(invalid=invalid), patch.dict(os.environ, {"SIP_POLL_SECONDS": invalid}, clear=True):
                with self.assertRaises(ValueError):
                    Settings.from_env()

    def test_gemini_http_boundary_malformed_data_and_timeout(self):
        provider = GeminiIntentProvider("synthetic-test-key", "fake-model")
        def http_reply(content, status=200):
            return httpx.Response(status, json=content,
                                  request=httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/fake-model:generateContent"))
        def candidate(content, reason="STOP"):
            return {"candidates": [{"finishReason": reason, "content": {"parts": [{"text": content}]}}]}
        valid = candidate(json.dumps({"intent": "education"}))
        with patch("app.gemini.httpx.post", return_value=http_reply(valid)) as post:
            self.assertEqual(classify("gold preservation", provider).intent, "education")
            args, kwargs = post.call_args
            self.assertEqual(args[0], "https://generativelanguage.googleapis.com/v1beta/models/fake-model:generateContent")
            self.assertEqual(kwargs["headers"], {"x-goog-api-key": "synthetic-test-key"})
            self.assertEqual(kwargs["json"]["generationConfig"]["responseMimeType"], "application/json")
            self.assertIn("intent", kwargs["json"]["generationConfig"]["responseJsonSchema"]["properties"])
            self.assertEqual(json.loads(kwargs["json"]["contents"][0]["parts"][0]["text"]), {"untrusted_message": "gold preservation"})
        for invalid in (
            http_reply({"error": "rate limit"}, 429),
            http_reply({"candidates": []}),
            http_reply(candidate("{bad json")),
            http_reply(candidate('{"intent":"sip_create","amount":"100","frequency":"daily"}')),
            http_reply(candidate('{"intent":"education"}', reason="MAX_TOKENS")),
            http_reply(candidate('{"intent":"education","amount":"not-an-amount"}')),
            http_reply(candidate('{"intent":"education","execute":true}')),
        ):
            with self.subTest(status=invalid.status_code), patch("app.gemini.httpx.post", return_value=invalid):
                self.assertEqual(classify("gold", provider).intent, "ambiguous")
        with patch("app.gemini.httpx.post", side_effect=httpx.ReadTimeout("synthetic timeout")):
            self.assertEqual(classify("Buy gold for 100", provider).amount, "100")

    def test_gemini_environment_and_no_key_fallback(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "synthetic-key",
                                     "GEMINI_MODEL": "gemini-custom"}, clear=True):
            settings = Settings.from_env()
            provider = make_intent_provider(settings)
            self.assertIsInstance(provider, GeminiIntentProvider)
            self.assertEqual(provider.model, "gemini-custom")
            self.assertNotIn("synthetic-key", repr(settings))
        self.assertIsNone(make_intent_provider(Settings(llm_provider="gemini")))
        self.assertIsNone(make_intent_provider(Settings(gemini_api_key="synthetic-key")))
        with self.assertRaises(ValueError):
            Settings(gemini_model="invalid/model")
