"""Analyze an externally supplied chronological transaction log, without writing money."""
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.money import MAX_PRICE, PAISE
from app.schemas import ExactDecimal, InputModel

LogID = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]


class TransactionEvent(InputModel):
    event_id: LogID
    transaction_id: LogID
    kind: Literal["request", "confirmation", "charge"]
    charge_id: LogID | None = None
    amount: ExactDecimal | None = None

    @model_validator(mode="after")
    def validate_event(self):
        if self.kind == "charge" and (self.charge_id is None or self.amount is None):
            raise ValueError("Charges require charge_id and amount")
        if self.kind != "charge" and self.charge_id is not None:
            raise ValueError("Only charges have charge_id")
        if self.amount is not None:
            if not PAISE <= self.amount <= MAX_PRICE or self.amount != self.amount.quantize(PAISE):
                raise ValueError("Amount must be positive exact INR with at most two decimal places")
            self.amount = self.amount.quantize(PAISE)
        return self


class ReconciliationRequest(InputModel):
    events: list[TransactionEvent] = Field(min_length=1, max_length=1000)


class Anomaly(BaseModel):
    code: Literal["duplicate_event", "conflicting_event_id", "duplicate_charge_record", "charge_id_conflict",
                  "duplicate_request", "duplicate_confirmation", "conflicting_confirmation", "double_charge",
                  "missing_confirmation", "amount_mismatch"]
    transaction_id: str
    event_ids: list[str]
    charge_ids: list[str] = Field(default_factory=list)
    message: str


class ReconciliationReport(BaseModel):
    events_received: int
    unique_charges: int
    transactions: int
    anomalies: list[Anomaly]


def reconcile(log: ReconciliationRequest) -> ReconciliationReport:
    anomalies: list[Anomaly] = []
    seen_events = defaultdict(set)
    requests = {}
    confirmations: dict[str, TransactionEvent] = {}
    charges: dict[str, TransactionEvent] = {}
    tx_charges = defaultdict(list)
    unconfirmed = defaultdict(list)
    transactions = set()

    def report(code, transaction, rows, message):
        anomalies.append(Anomaly(code=code, transaction_id=transaction,
                                 event_ids=[row.event_id for row in rows],
                                 charge_ids=list(dict.fromkeys(row.charge_id for row in rows if row.charge_id)),
                                 message=message))

    for row in log.events:
        tx = row.transaction_id
        transactions.add(tx)
        signature = (tx, row.kind, row.charge_id, row.amount)
        if signature in seen_events[row.event_id]:
            report("duplicate_event", tx, [row], "Repeated event ID and payload; not counted twice.")
            continue
        if seen_events[row.event_id]:
            report("conflicting_event_id", tx, [row], "Event ID reused with a different payload.")
        seen_events[row.event_id].add(signature)
        if row.kind == "request":
            identity = (tx, row.amount)
            if identity in requests:
                report("duplicate_request", tx, [requests[identity], row], "Identical request logged again.")
            else:
                requests[identity] = row
        elif row.kind == "confirmation":
            if tx in confirmations:
                previous = confirmations[tx]
                if previous.amount == row.amount:
                    report("duplicate_confirmation", tx, [previous, row], "Confirmation logged again.")
                else:
                    report("conflicting_confirmation", tx, [previous, row], "Confirmation amount changed.")
            else:
                confirmations[tx] = row
        else:
            # Same processor charge ID is one debit, even if delivered repeatedly.
            previous = charges.get(row.charge_id)
            if previous is not None:
                if previous.transaction_id == tx and previous.amount == row.amount:
                    report("duplicate_charge_record", tx, [previous, row], "Same debit logged again; not counted twice.")
                else:
                    report("charge_id_conflict", tx, [previous, row], "Charge ID has contradictory transaction or amount data.")
                continue
            charges[row.charge_id] = row
            tx_charges[tx].append(row)
            confirmation = confirmations.get(tx)
            if confirmation is None:
                unconfirmed[tx].append(row)
            elif confirmation.amount is not None and confirmation.amount != row.amount:
                report("amount_mismatch", tx, [confirmation, row], "Charged amount differs from the first confirmation.")

    for tx, rows in tx_charges.items():
        if len(rows) > 1:
            report("double_charge", tx, rows, "Multiple distinct charge IDs for one transaction.")
    for tx, rows in unconfirmed.items():
        report("missing_confirmation", tx, rows, "Charge occurred before any confirmation in the supplied log.")

    return ReconciliationReport(events_received=len(log.events), unique_charges=len(charges),
                                transactions=len(transactions), anomalies=anomalies)
