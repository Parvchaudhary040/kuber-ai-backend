import argparse
from datetime import date

from app.clock import SystemClock
from app.config import Settings
from app.db import make_engine, make_sessions
from app.identity import validate_user
from app.logging import event
from app.price import price_provider
from app.sips import process_due


def main():
    parser = argparse.ArgumentParser(description="Run the dedicated SIP scheduler")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--user-id")
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.as_of and (not args.once or not settings.demo_mode or not args.user_id):
        parser.error("--as-of requires --once, DEMO_MODE=true, and --user-id")
    if args.user_id and not args.once:
        parser.error("--user-id is only supported with --once")
    if args.user_id:
        validate_user(args.user_id)
    sessions = make_sessions(make_engine(settings.database_url))
    provider = price_provider(settings)
    clock = SystemClock()

    def tick():
        try:
            return process_due(sessions, provider, clock, args.as_of, args.user_id)
        except Exception as exc:
            event("worker_tick_failed", error_type=type(exc).__name__)
            if args.once:
                raise
            return None

    if args.once:
        tick()
        return

    from apscheduler.schedulers.blocking import BlockingScheduler

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(tick, "interval", seconds=settings.sip_poll_seconds,
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    event("worker_started", poll_seconds=settings.sip_poll_seconds)
    tick()  # recover missed due dates immediately on restart
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        event("worker_stopped")


if __name__ == "__main__":
    main()
