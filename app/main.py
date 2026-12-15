from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import requests

from app.classifier import classify_and_extract
from app.db import email_exists, init_db, insert_tracked_email, list_tracked_emails
from app.gmail_client import (
    connect_new_google_account,
    fetch_messages_for_account,
    list_connected_accounts,
)

logger = logging.getLogger("tracker.sync")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"


def _sync_single_account(email: str, max_results: int, scan_date: str | None) -> dict:
    try:
        messages = fetch_messages_for_account(
            email=email,
            max_results=max_results,
            scan_date=scan_date,
        )
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "HTTP"
        return {
            "fetched": 0,
            "new": 0,
            "matched": 0,
            "warning": f"{email}: HTTP {code} (check Gmail API scope & re-connect)",
        }
    except Exception as e:
        return {
            "fetched": 0,
            "new": 0,
            "matched": 0,
            "warning": f"{email}: {e}",
        }

    new_processed = 0
    matched = 0
    for msg in messages:
        if email_exists(email, msg["message_id"]):
            continue
        new_processed += 1
        record = classify_and_extract(msg)
        record["account_email"] = email
        record["received_date"] = msg["received_date"]
        insert_tracked_email(record)
        if record["category"] in ("Interview", "Offer", "Documents"):
            matched += 1

    return {
        "fetched": len(messages),
        "new": new_processed,
        "matched": matched,
        "warning": None,
    }


def _execute_sync(scan_date: str | None = None, accounts: str | None = None) -> None:
    try:
        all_accounts = list_connected_accounts()
        if not all_accounts:
            logger.warning("Sync skipped: no Google account connected.")
            return

        if accounts:
            requested = [a.strip() for a in accounts.split(",") if a.strip()]
            target_accounts = [a for a in all_accounts if a in requested]
            if not target_accounts:
                logger.warning("Sync skipped: selected account(s) not found.")
                return
        else:
            target_accounts = all_accounts

        total_fetched = 0
        total_new = 0
        total_matched = 0
        warnings = []

        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [
                pool.submit(_sync_single_account, acc, 100, scan_date)
                for acc in target_accounts
            ]
            for fut in as_completed(futures):
                res = fut.result()
                total_fetched += res["fetched"]
                total_new += res["new"]
                total_matched += res["matched"]
                if res.get("warning"):
                    warnings.append(res["warning"])

        logger.info(
            "Sync finished: accounts=%s fetched=%s new=%s matched=%s warnings=%s",
            len(target_accounts),
            total_fetched,
            total_new,
            total_matched,
            len(warnings),
        )
        for w in warnings:
            logger.warning("Sync warning: %s", w)
    except Exception as e:
        logger.exception("Background sync failed: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Email Interview & Offer Tracker", lifespan=lifespan)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"request": request},
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/accounts")
def get_accounts():
    return {"accounts": list_connected_accounts()}


@app.post("/api/accounts/connect")
def connect_account():
    try:
        email = connect_new_google_account()
        return {"connected": email, "accounts": list_connected_accounts()}
    except Exception as e:
        return {
            "error": (
                "Cloud server lo browser OAuth connect direct ga run avvadu. "
                "Local lo connect chesi GMAIL_TOKENS_JSON update cheyyandi: "
                f"({e})"
            )
        }


@app.get("/api/items")
def get_items(
    category: str | None = Query(default=None),
    date: str | None = Query(default=None),
    accounts: str | None = Query(default=None),
    q: str | None = Query(default=None),
):
    items = list_tracked_emails(category=category, date_filter=None, account_filter=None)

    if accounts:
        allowed = {a.strip().lower() for a in accounts.split(",") if a.strip()}
        items = [it for it in items if (it.get("account_email") or "").lower() in allowed]

    if date and date.strip():
        target = date.strip()
        items = [it for it in items if (it.get("received_date") or "").startswith(target)]

    if q and q.strip():
        needle = q.strip().lower()
        items = [
            it
            for it in items
            if needle in (it.get("subject") or "").lower()
            or needle in (it.get("company") or "").lower()
            or needle in (it.get("candidate_name") or "").lower()
            or needle in (it.get("sender") or "").lower()
            or needle in (it.get("summary") or "").lower()
        ]

    return {"items": items}


@app.api_route("/api/sync", methods=["GET", "POST"])
def sync_now(
    background_tasks: BackgroundTasks,
    scan_date: str | None = Query(default=None),
    accounts: str | None = Query(default=None),
):
    background_tasks.add_task(_execute_sync, scan_date, accounts)
    return {"status": "ok"}