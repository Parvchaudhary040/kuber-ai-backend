from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from sqlalchemy import literal, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clock import SystemClock
from app.config import Settings
from app.db import make_engine, make_sessions
from app.errors import DomainError
from app.expenses import ExpenseChatResponse, ExpenseRequest, ExpenseResponse, ExpenseSummary, list_expenses, record_expense, summarize_expenses
from app.identity import authenticate_user
from app.intents import make_intent_provider
from app.logging import event
from app.models import Base
from app.price import get_price, price_provider
from app.purchases import confirm_quote, create_quote, ledger_entries
from app.reconciliation import ReconciliationReport, ReconciliationRequest, reconcile
from app.router import route_chat
from app.schemas import ChatRequest, ChatResponse, ConfirmRequest, LedgerResponse, PriceResponse, QuoteRequest, QuoteResponse, SipAction, SipRequest, SipResponse
from app.sips import change_sip, create_sip, list_sips
from app.voice import AUDIO_MIME_TYPES, MAX_AUDIO_BYTES, GeminiSpeechProvider, TranscriptResponse, transcribe_audio


def create_app(settings: Settings | None = None, *, engine=None, clock=None, provider=None, classifier=None,
               speech_provider=None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_):
        event("api_started")
        yield
        event("api_stopped")

    app = FastAPI(title="Kuber.AI backend simulation", lifespan=lifespan)
    app.state.sessions = make_sessions(engine)
    app.state.clock = clock or SystemClock()
    app.state.provider = provider or price_provider(settings)
    app.state.classifier = classifier if classifier is not None else make_intent_provider(settings)
    app.state.speech_provider = speech_provider if speech_provider is not None else (
        GeminiSpeechProvider(settings.gemini_api_key, settings.gemini_model) if settings.gemini_api_key else None
    )

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request.state.request_id = str(uuid4())
        supplied = request.headers.get("X-User-ID")
        try:
            request.state.user_id = authenticate_user(settings, supplied, request.headers.get("Authorization")) if supplied else None
        except DomainError:
            request.state.user_id = None
        fields = dict(request_id=request.state.request_id, user_id=request.state.user_id,
                      method=request.method, path=request.url.path)
        event("request_started", **fields)
        try:
            response = await call_next(request)
        except Exception as exc:
            event("request_failed", error_type=type(exc).__name__, **fields)
            response = JSONResponse(status_code=500, content={
                "code": "internal_error", "message": "The request could not be completed."
            })
        event("request_completed", status=response.status_code, **fields)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        event("domain_error", user_id=request.state.user_id,
              request_id=request.state.request_id, code=exc.code)
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        event("validation_error", request_id=request.state.request_id, user_id=request.state.user_id)
        # Avoid echoing arbitrary input or secret-like values.
        errors = [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]} for item in exc.errors()]
        return JSONResponse(status_code=422, content={"code": "validation_error", "errors": errors})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        event("database_error", request_id=request.state.request_id, user_id=request.state.user_id,
              error_type=type(exc).__name__)
        return JSONResponse(status_code=503, content={"code": "database_unavailable", "message": "Please retry."})

    def session():
        with app.state.sessions() as db:
            yield db

    def user(x_user_id: str = Header(..., alias="X-User-ID"),
             authorization: str | None = Header(None, alias="Authorization")) -> str:
        return authenticate_user(settings, x_user_id, authorization)

    @app.get("/health")
    def health(db: Session = Depends(session)):
        # Catch missing/incomplete initialization, not just a reachable socket.
        for table in Base.metadata.sorted_tables:
            db.execute(select(literal(1)).select_from(table).limit(1))
        return {"status": "ok", "database": "ready"}

    @app.get("/gold/price", response_model=PriceResponse)
    def gold_price(request: Request):
        price = get_price(app.state.provider)
        event("gold_price_quoted", user_id=request.state.user_id,
              request_id=request.state.request_id, price=price)
        return PriceResponse(price=price)

    @app.post("/chat", response_model=ChatResponse | ExpenseChatResponse)
    def chat(body: ChatRequest, request: Request, user_id: str = Depends(user),
             key: str | None = Header(None, alias="Idempotency-Key")):
        return route_chat(app.state.sessions, user_id, body.message, key, app.state.provider,
                          app.state.classifier, app.state.clock, request.state.request_id)

    @app.post("/expenses", response_model=ExpenseResponse)
    def expense(body: ExpenseRequest, request: Request, user_id: str = Depends(user),
                db: Session = Depends(session), key: str | None = Header(None, alias="Idempotency-Key")):
        return record_expense(db, user_id, body, key, app.state.clock, request.state.request_id)

    @app.get("/expenses", response_model=list[ExpenseResponse])
    def expenses(request: Request, user_id: str = Depends(user), db: Session = Depends(session)):
        rows = list_expenses(db, user_id)
        event("expenses_read", user_id=user_id, request_id=request.state.request_id, count=len(rows))
        return rows

    @app.get("/expenses/summary", response_model=ExpenseSummary)
    def expense_summary(request: Request, user_id: str = Depends(user), db: Session = Depends(session)):
        result = summarize_expenses(db, user_id)
        event("expense_summary_read", user_id=user_id, request_id=request.state.request_id, count=result.count, total=result.total)
        return result

    @app.post("/reconciliation", response_model=ReconciliationReport)
    def reconciliation(body: ReconciliationRequest, request: Request, user_id: str = Depends(user)):
        report = reconcile(body)
        event("reconciliation_completed", user_id=user_id, request_id=request.state.request_id,
              events=report.events_received, unique_charges=report.unique_charges,
              anomaly_count=len(report.anomalies))
        return report

    @app.post("/voice/transcribe", response_model=TranscriptResponse, openapi_extra={
        "requestBody": {"required": True, "content": {
            mime: {"schema": {"type": "string", "format": "binary"}} for mime in AUDIO_MIME_TYPES
        }}
    })
    async def voice(request: Request, user_id: str = Depends(user)):
        mime = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if mime not in AUDIO_MIME_TYPES:
            raise DomainError("unsupported_audio", "Upload WAV, MP3, M4A, OGG, WebM or FLAC audio.", 415)
        audio = bytearray()
        async for chunk in request.stream():
            if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
                raise DomainError("audio_too_large", "Audio must be at most 10 MiB.", 413)
            audio.extend(chunk)
        result = await run_in_threadpool(transcribe_audio, app.state.speech_provider, bytes(audio), mime)
        # Log metadata, not the raw recording or an unreviewed transcript.
        event("voice_transcribed", user_id=user_id, request_id=request.state.request_id,
              audio_bytes=len(audio), transcript_length=len(result.transcript))
        return result

    @app.post("/purchases/quote", response_model=QuoteResponse)
    def quote(body: QuoteRequest, request: Request, user_id: str = Depends(user),
              db: Session = Depends(session), key: str | None = Header(None, alias="Idempotency-Key")):
        return create_quote(db, user_id, body.amount, key, app.state.provider, app.state.clock,
                            request.state.request_id)

    @app.post("/purchases/{quote_id}/confirm", response_model=LedgerResponse)
    def confirm(quote_id: str, body: ConfirmRequest, request: Request,
                user_id: str = Depends(user), db: Session = Depends(session)):
        return confirm_quote(db, user_id, quote_id, body.confirm, app.state.clock, request.state.request_id)

    @app.get("/purchases", response_model=list[LedgerResponse])
    def purchases(request: Request, user_id: str = Depends(user), db: Session = Depends(session)):
        entries = ledger_entries(db, user_id, purchases_only=True)
        event("purchase_history_read", user_id=user_id, request_id=request.state.request_id, count=len(entries))
        return entries

    @app.get("/ledger", response_model=list[LedgerResponse])
    def ledger(request: Request, user_id: str = Depends(user), db: Session = Depends(session)):
        entries = ledger_entries(db, user_id)
        event("ledger_read", user_id=user_id, request_id=request.state.request_id, count=len(entries))
        return entries

    @app.post("/sips", response_model=SipResponse)
    def sip(body: SipRequest, request: Request, user_id: str = Depends(user),
            db: Session = Depends(session), key: str | None = Header(None, alias="Idempotency-Key")):
        return create_sip(db, user_id, body, key, app.state.provider, app.state.clock, request.state.request_id)

    @app.get("/sips", response_model=list[SipResponse])
    def sips(request: Request, user_id: str = Depends(user), db: Session = Depends(session)):
        plans = list_sips(db, user_id)
        event("sip_list_read", user_id=user_id, request_id=request.state.request_id, count=len(plans))
        return plans

    @app.post("/sips/{sip_id}/{action}", response_model=SipResponse)
    def manage_sip(sip_id: str, action: SipAction, request: Request,
                   user_id: str = Depends(user), db: Session = Depends(session)):
        return change_sip(db, user_id, sip_id, action, app.state.clock, request.state.request_id)

    web = Path(__file__).with_name("web")
    app.mount("/assets", StaticFiles(directory=web), name="assets")

    @app.get("/", include_in_schema=False)
    def demo():
        return FileResponse(web / "index.html")

    @app.get("/demo/sample-log", include_in_schema=False)
    def sample_log():
        return FileResponse(web.parents[1] / "examples" / "reconciliation.json")

    return app


app = create_app()
