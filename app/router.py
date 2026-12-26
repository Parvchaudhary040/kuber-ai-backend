"""Route explicit expense commands; keep the original gold specialist intact."""
from app.chat import answer_chat, set_context
from app.errors import DomainError
from app.expenses import ExpenseChatResponse, ExpenseRequest, record_expense, summarize_expenses
from app.intents import GOLD, INJECTION, NEGATED, amount_from, matches, normalize
from app.logging import event

EXPENSE = r"\b(expenses?|spent|spending|expenditure|kharch|kharche|kharcha)\b"
RECORD = r"^(?:please\s+)?(?:(?:i\s+)?spent\b|(?:log|record|add)\b.*\bexpense\b)|\bkharch(?:a)?\s+(?:kiya|kiye|hua|hue|hua hai)\b"
SUMMARY = r"\b(total|summary|summarize|show|list|how much|kitna|kitne|dikhao|batao)\b"
CATEGORIES = {
    "food": r"\b(food|groceries|grocery|lunch|dinner|breakfast|restaurant|meal|khana|khaana)\b",
    "transport": r"\b(transport|taxi|cab|bus|metro|fuel|petrol|travel|auto|train)\b",
    "shopping": r"\b(shopping|clothes|clothing|shoes|kapde)\b",
    "bills": r"\b(bills?|electricity|rent|internet|utilities|recharge)\b",
    "health": r"\b(health|medicine|hospital|doctor|medical)\b",
    "entertainment": r"\b(entertainment|movies?|cinema|games?)\b",
    "other": r"\b(other|miscellaneous)\b",
}


def route_chat(sessions, user_id, message, key, price_provider, classifier, clock, request_id):
    normalized = normalize(message)
    if not matches(EXPENSE, normalized) or matches(INJECTION, normalized):
        event("specialist_selected", user_id=user_id, request_id=request_id, specialist="gold")
        return answer_chat(sessions, user_id, message, key, price_provider, classifier, clock, request_id)

    event("specialist_selected", user_id=user_id, request_id=request_id, specialist="expenses")
    event("chat_received", user_id=user_id, request_id=request_id, message=message)
    # Amount-only messages must not reuse a previous gold purchase prompt after
    # changing specialist. Exact explicit quote-ID confirmation remains valid.
    set_context(sessions, user_id, clock, "idle")

    def clarify(reply, code=None):
        return ExpenseChatResponse(intent="expense_ambiguous", reply=reply, code=code, action="clarify")

    def respond():
        record = matches(RECORD, normalized)
        summary = matches(SUMMARY, normalized)
        if matches(GOLD, normalized) or matches(r"\bsips?\b|\bconfirm\b", normalized):
            return clarify("Please specify either an expense command or a gold/SIP command, not both.")
        if matches(NEGATED, normalized) or matches(r"\b(if|maybe|example|imagine|what if|hypothetical|how to|can i|should i|could i|would i)\b", normalized):
            return clarify("Please send a definite expense command. Nothing was recorded.")
        if record and not summary:
            categories = [category for category, pattern in CATEGORIES.items() if matches(pattern, normalized)]
            amount = amount_from(normalized)
            if amount is None or len(categories) != 1:
                return clarify("Specify one INR amount and one category, e.g. 'I spent 250 on food'.")
            with sessions() as db:
                expense = record_expense(db, user_id, ExpenseRequest(amount=amount, category=categories[0]),
                                         key, clock, request_id)
            return ExpenseChatResponse(intent="expense_record", action="expense_recorded", expense=expense,
                                       reply=f"Expense recorded: INR {expense.amount:.2f} for {expense.category}. No payment was made.")
        if summary and not record and not matches(r"\b(today|yesterday|week|weekly|month|monthly|year|yearly|category|food|transport|shopping|bills?|health|entertainment|aaj|kal)\b", normalized):
            with sessions() as db:
                total = summarize_expenses(db, user_id)
            event("expense_summary_read", user_id=user_id, request_id=request_id, count=total.count, total=total.total)
            return ExpenseChatResponse(intent="expense_summary", action="show_expenses", summary=total,
                                       reply=f"All-time recorded expenses: INR {total.total:.2f} across {total.count} expense(s).")
        return clarify("Try 'I spent 250 on food' or 'show my total expenses' for an all-time summary.")

    try:
        result = respond()
    except DomainError as exc:
        result = clarify(exc.message + " No new expense was recorded.", exc.code)
    event("chat_replied", user_id=user_id, request_id=request_id, intent=result.intent,
          reply=result.reply, action=result.action, code=result.code,
          expense_id=result.expense.id if result.expense else None)
    return result
