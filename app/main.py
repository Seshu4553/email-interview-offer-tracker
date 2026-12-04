from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import requests

from app.db import init_db, email_exists, insert_tracked_email, list_tracked_emails
from app.gmail_client import (
    connect_new_google_account,
    list_connected_accounts,
    fetch_messages_for_account,
)
from app.classifier import classify_and_extract


def _sync_single_account(email: str, max_results: int, scan_date: str | None) -> dict:
    try:
        messages = fetch_messages_for_account(email=email, max_results=max_results, scan_date=scan_date)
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
        if record["category"] in ("Interview", "Offer"):
            matched += 1
    return {"fetched": len(messages), "new": new_processed, "matched": matched, "warning": None}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Email Interview & Offer Tracker", lifespan=lifespan)
templates = Jinja2Templates(directory="app/templates")


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={"request": request})


@app.get("/api/accounts")
def get_accounts():
    return {"accounts": list_connected_accounts()}


@app.post("/api/accounts/connect")
def connect_account():
    email = connect_new_google_account()
    return {"connected": email, "accounts": list_connected_accounts()}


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
        parts = target.split("-")
        alt_formats = {target}
        if len(parts) == 3:
            yyyy, mm, dd = parts
            alt_formats.update({
                f"{mm}/{dd}/{yyyy}",
                f"{dd}/{mm}/{yyyy}",
                f"{mm}-{dd}-{yyyy}",
                f"{dd}-{mm}-{yyyy}",
            })
        items = [
            it for it in items
            if any((it.get("received_date") or "").strip().startswith(fmt) for fmt in alt_formats)
        ]

    if q and q.strip():
        needle = q.strip().lower()
        items = [
            it for it in items
            if needle in (it.get("subject") or "").lower()
            or needle in (it.get("company") or "").lower()
            or needle in (it.get("sender") or "").lower()
            or needle in (it.get("summary") or "").lower()
        ]

    return {"items": items}


@app.post("/api/sync")
def sync_now(
    scan_date: str | None = Query(default=None),
    accounts: str | None = Query(default=None),
):
    all_accounts = list_connected_accounts()
    if not all_accounts:
        return {"error": "No Google account connected yet. Click '+ Connect Google Account' first."}

    if accounts:
        requested = [a.strip() for a in accounts.split(",") if a.strip()]
        target_accounts = [a for a in all_accounts if a in requested]
        if not target_accounts:
            return {"error": "Selected account(s) not found in connected accounts."}
    else:
        target_accounts = all_accounts

    total_fetched = 0
    total_new = 0
    total_matched = 0
    warnings = []

    with ThreadPoolExecutor(max_workers=15) as pool:
        futures = [pool.submit(_sync_single_account, acc, 100, scan_date) for acc in target_accounts]
        for fut in as_completed(futures):
            res = fut.result()
            total_fetched += res["fetched"]
            total_new += res["new"]
            total_matched += res["matched"]
            if res.get("warning"):
                warnings.append(res["warning"])

    return {
        "accounts_scanned": len(target_accounts),
        "fetched": total_fetched,
        "new_processed": total_new,
        "interview_or_offer_found": total_matched,
        "warnings": warnings,
    }
from fastapi.staticfiles import StaticFiles

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

from fastapi.staticfiles import StaticFiles

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
