import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import initialize, make_engine
from app.main import create_app
from app.reconciliation import ReconciliationRequest, reconcile


def row(event_id, transaction_id, kind, amount=None, charge_id=None):
    return dict(event_id=event_id, transaction_id=transaction_id, kind=kind, amount=amount, charge_id=charge_id)


def audit(*events):
    return reconcile(ReconciliationRequest(events=events))


def test_supplied_example_detects_every_anomaly():
    example = json.loads((Path(__file__).parents[1] / "examples/reconciliation.json").read_text())
    report = reconcile(ReconciliationRequest.model_validate(example))
    assert report.events_received == 8 and report.unique_charges == 3 and report.transactions == 2
    by_code = {anomaly.code: anomaly for anomaly in report.anomalies}
    assert len(report.anomalies) == 4
    assert set(by_code) == {"duplicate_event", "duplicate_charge_record", "double_charge", "missing_confirmation"}
    assert by_code["double_charge"].charge_ids == ["debit-1", "debit-2"]
    assert by_code["missing_confirmation"].transaction_id == "tx-2"
    assert by_code["missing_confirmation"].charge_ids == ["debit-3"]


def test_clean_log_and_pending_request():
    report = audit(row("r1", "a", "request", "1"), row("c1", "a", "confirmation", "1.00"),
                   row("d1", "a", "charge", "1.00", "debit1"), row("r2", "b", "request", "5"))
    assert report.anomalies == [] and report.unique_charges == 1


def test_late_confirmation_and_multiple_charges():
    report = audit(row("d1", "a", "charge", "1", "debit1"), row("c1", "a", "confirmation", "1"),
                   row("d2", "a", "charge", "2", "debit2"), row("d3", "a", "charge", "1", "debit3"))
    by_code = {anomaly.code: anomaly for anomaly in report.anomalies}
    assert set(by_code) == {"missing_confirmation", "double_charge", "amount_mismatch"}
    assert by_code["missing_confirmation"].charge_ids == ["debit1"]
    assert by_code["double_charge"].charge_ids == ["debit1", "debit2", "debit3"]


def test_conflicting_ids_and_duplicate_confirmation():
    report = audit(row("r1", "a", "request", "1"), row("r2", "a", "request", "1.00"),
                   row("c1", "a", "confirmation", "1"), row("c2", "a", "confirmation", "1.00"),
                   row("c3", "a", "confirmation", "2"), row("d1", "a", "charge", "1", "debit1"),
                   row("d1", "a", "charge", "1", "debit2"), row("d2", "b", "charge", "2", "debit1"))
    assert report.unique_charges == 2
    assert {a.code for a in report.anomalies} == {"duplicate_request", "duplicate_confirmation", "conflicting_confirmation",
                                                 "conflicting_event_id", "charge_id_conflict", "double_charge"}


@pytest.fixture
def recon_client(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'reconciliation.db'}")
    initialize(engine)
    with TestClient(create_app(Settings(), engine=engine)) as client:
        yield client
    engine.dispose()


def test_reconciliation_read_only_and_authenticated(recon_client):
    headers = {"X-User-ID": "reconciliation-test"}
    body = {"events": [row("d1", "a", "charge", "9.99", "debit1")]}
    assert recon_client.post("/reconciliation", json=body).status_code == 422
    result = recon_client.post("/reconciliation", headers=headers, json=body)
    assert result.status_code == 200
    assert result.json()["anomalies"][0]["code"] == "missing_confirmation"
    assert recon_client.get("/ledger", headers=headers).json() == []
    assert recon_client.get("/expenses", headers=headers).json() == []
    assert recon_client.get("/sips", headers=headers).json() == []


@pytest.mark.parametrize("events", [[], [row("d", "tx", "charge", "0", "debit")],
    [row("d", "tx", "charge", "1.001", "debit")], [row("d", "tx", "charge", 1.01, "debit")],
    [row("d", "tx", "charge", "1")], [row("d", "tx", "charge", None, "debit")],
    [row("c", "tx", "confirmation", "1", "debit")], [row("c", "tx", "invalid")]])
def test_invalid_logs(recon_client, events):
    result = recon_client.post("/reconciliation", headers={"X-User-ID": "test"}, json={"events": events})
    assert result.status_code == 422
