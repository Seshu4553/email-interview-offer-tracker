import base64
from datetime import datetime, timedelta
import html as _html
import json
import os as _os
from pathlib import Path
import re
from urllib.parse import urlencode

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
import requests

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

BASE_DIR = Path(__file__).resolve().parent.parent
CREDENTIALS_FILE = BASE_DIR / "credentials.json"
LEGACY_TOKEN_FILE = BASE_DIR / "token.json"
TOKENS_DIR = BASE_DIR / "tokens"


def _ensure_tokens_dir() -> None:
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)


def _token_path_for_email(email: str) -> Path:
    safe_name = Path(email.strip().lower()).name
    return TOKENS_DIR / f"{safe_name}.json"


def list_connected_accounts() -> list[str]:
    _ensure_tokens_dir()
    accounts: list[str] = []

    for token_file in sorted(TOKENS_DIR.glob("*.json")):
        email = token_file.stem.strip()
        if email:
            accounts.append(email)

    if LEGACY_TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(LEGACY_TOKEN_FILE), SCOPES)
            if creds and creds.valid:
                resp = requests.get(
                    f"{GMAIL_API_BASE}/profile",
                    headers={"Authorization": f"Bearer {creds.token}"},
                    timeout=15,
                )
                if resp.ok:
                    email = (resp.json().get("emailAddress") or "").strip().lower()
                    if email and email not in accounts:
                        dest = _token_path_for_email(email)
                        if not dest.exists():
                            dest.write_text(LEGACY_TOKEN_FILE.read_text(encoding="utf-8"), encoding="utf-8")
                        accounts.append(email)
        except Exception:
            pass

    return accounts


def _get_client_config() -> dict:
    if not CREDENTIALS_FILE.exists():
        return {}
    raw = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
    cfg = raw.get("installed") or raw.get("web") or {}
    return {
        "client_id": cfg.get("client_id"),
        "client_secret": cfg.get("client_secret"),
        "token_uri": cfg.get("token_uri", "https://oauth2.googleapis.com/token"),
    }


def _load_credentials(token_path: Path) -> Credentials | None:
    if not token_path.exists():
        return None

    token_data = json.loads(token_path.read_text(encoding="utf-8"))
    client_cfg = _get_client_config()

    if not token_data.get("client_id") and client_cfg.get("client_id"):
        token_data["client_id"] = client_cfg["client_id"]
    if not token_data.get("client_secret") and client_cfg.get("client_secret"):
        token_data["client_secret"] = client_cfg["client_secret"]
    if not token_data.get("token_uri") and client_cfg.get("token_uri"):
        token_data["token_uri"] = client_cfg["token_uri"]

    creds = Credentials.from_authorized_user_info(token_data, SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def connect_new_google_account() -> str:
    if not CREDENTIALS_FILE.exists():
        raise FileNotFoundError(f"Missing {CREDENTIALS_FILE}. Download OAuth client JSON from Google Cloud.")

    _ensure_tokens_dir()
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
    creds = flow.run_local_server(port=0)

    resp = requests.get(
        f"{GMAIL_API_BASE}/profile",
        headers={"Authorization": f"Bearer {creds.token}"},
        timeout=15,
    )
    resp.raise_for_status()
    email = (resp.json().get("emailAddress") or "").strip().lower()
    if not email:
        raise RuntimeError("Could not determine connected Google account email address.")

    token_path = _token_path_for_email(email)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return email


def _get_access_token_for_account(email: str) -> str:
    token_path = _token_path_for_email(email)
    creds = _load_credentials(token_path)
    if not creds or not creds.valid:
        raise RuntimeError(f"Token missing or expired for {email}. Re-connect this account.")
    return creds.token


def _build_date_query(scan_date: str | None) -> str:
    if not scan_date or not scan_date.strip():
        return ""
    dt = datetime.strptime(scan_date.strip(), "%Y-%m-%d")
    after_str = (dt - timedelta(days=1)).strftime("%Y/%m/%d")
    before_str = (dt + timedelta(days=2)).strftime("%Y/%m/%d")
    return f"after:{after_str} before:{before_str}"


def _get_header(headers: list[dict], name: str) -> str:
    target = name.lower()
    for h in headers or []:
        if (h.get("name") or "").lower() == target:
            return h.get("value") or ""
    return ""


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _extract_body_text(payload: dict) -> str:
    if not payload:
        return ""

    body = payload.get("body") or {}
    if body.get("data"):
        return _decode_b64url(body["data"])

    parts = payload.get("parts") or []
    for mime_pref in ("text/plain", "text/html"):
        for part in parts:
            if (part.get("mimeType") or "").lower() == mime_pref:
                p_body = part.get("body") or {}
                if p_body.get("data"):
                    return _decode_b64url(p_body["data"])
            nested = _extract_body_text(part)
            if nested:
                return nested

    return ""


def _format_received_date(detail: dict, fallback_date: str | None = None) -> str:
    raw_internal = detail.get("internalDate")
    if raw_internal:
        try:
            internal_ms = int(raw_internal)
            if internal_ms > 0:
                return datetime.fromtimestamp(internal_ms / 1000).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            pass

    if fallback_date and fallback_date.strip():
        return fallback_date.strip()

    return datetime.now().strftime("%Y-%m-%d")


def _strip_html_to_lines(text: str) -> list[str]:
    if not text:
        return []
    cleaned = _html.unescape(text)
    cleaned = re.sub(r"<style[^>]*>.*?</style>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<script[^>]*>.*?</script>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"</(div|p|tr|li|h[1-6]|blockquote)>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    lines = []
    for raw_line in cleaned.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if line:
            lines.append(line)
    return lines


def _parse_sender_field(raw_from: str) -> tuple[str, str]:
    """Returns (display_name, email_address) from a From header/line."""
    val = (raw_from or "").strip()
    if not val:
        return ("", "")

    match = re.match(r'^"?([^"<>]*?)"?\s*<([^<>@\s]+@[^<>@\s]+)>\s*$', val)
    if match:
        name = re.sub(r"\s+", " ", match.group(1)).strip().strip('"').strip("'")
        email = match.group(2).strip().lower()
        return (name, email)

    email_match = re.search(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", val)
    email = email_match.group(1).strip().lower() if email_match else ""
    name_part = re.sub(r"<[^>]*>", "", val)
    if email:
        name_part = name_part.replace(email, "")
    name_part = re.sub(r"\s+", " ", name_part).strip(" \"'<>()[]")
    return (name_part, email)


def _humanize_email_local_part(email_addr: str) -> str:
    if not email_addr or "@" not in email_addr:
        return ""
    local = email_addr.split("@", 1)[0]
    local = re.sub(r"[._-]+", " ", local)
    local = re.sub(r"\d+", " ", local)
    local = re.sub(r"\s+", " ", local).strip()
    return local.title() if local else ""


def _company_from_email_domain(email_addr: str) -> str:
    if not email_addr or "@" not in email_addr:
        return ""
    domain = email_addr.split("@", 1)[1].lower().strip()
    free_providers = {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.co.in",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "icloud.com",
        "proton.me",
        "protonmail.com",
        "rediffmail.com",
    }
    if domain in free_providers:
        return ""

    parts = [p for p in domain.split(".") if p and p not in {"com", "in", "co", "org", "net", "edu", "ac", "gov"}]
    if not parts:
        return ""
    # Skip common generic subdomains like mail, hr, careers, talent, recruit
    generic_subs = {"mail", "email", "hr", "careers", "career", "jobs", "talent", "recruit", "recruitment", "noreply", "no-reply"}
    filtered = [p for p in parts if p not in generic_subs]
    target = filtered[0] if filtered else parts[0]
    return target.replace("-", " ").replace("_", " ").title()


def _extract_forwarded_from_line(body_text: str) -> str:
    lines = _strip_html_to_lines(body_text)
    if not lines:
        return ""

    fwd_marker_idx = None
    for idx, line in enumerate(lines):
        if re.search(r"-{2,}\s*forwarded message\s*-{2,}", line, re.I) or re.match(
            r"^begin forwarded message\s*:?$", line, re.I
        ):
            fwd_marker_idx = idx
            break

    search_lines = lines[fwd_marker_idx + 1 : fwd_marker_idx + 12] if fwd_marker_idx is not None else lines[:20]
    for line in search_lines:
        m = re.match(r"^(?:from|sender)\s*:\s*(.+)$", line, re.I)
        if m:
            candidate_raw = m.group(1).strip()
            # Avoid matching "From: <student@gmail.com>" if it's the forwarding wrapper itself
            return candidate_raw

    return ""


def _extract_company_and_candidate(
    outer_sender: str,
    subject: str,
    snippet: str,
    body_text: str,
    connected_account: str = "",
) -> dict[str, str | bool]:
    outer_name, outer_email = _parse_sender_field(outer_sender)
    forwarded_from_raw = _extract_forwarded_from_line(body_text)
    fwd_name, fwd_email = _parse_sender_field(forwarded_from_raw)

    is_forwarded = bool(forwarded_from_raw) or bool(
        re.match(r"^(?:fwd?|fw)\s*:\s*", (subject or "").strip(), re.I)
    ) or bool(re.search(r"-{2,}\s*forwarded message\s*-{2,}", body_text or "", re.I))

    # Candidate identification:
    # When forwarded through a student account, outer_sender is typically the student account.
    candidate_name = outer_name or _humanize_email_local_part(outer_email) or _humanize_email_local_part(connected_account)
    candidate_email = outer_email or (connected_account or "").strip().lower()

    # Original Company identification:
    company = ""
    if fwd_name or fwd_email:
        domain_company = _company_from_email_domain(fwd_email)
        if domain_company:
            company = domain_company
        elif fwd_name:
            company = fwd_name
        elif fwd_email:
            company = _humanize_email_local_part(fwd_email)
    else:
        outer_domain_company = _company_from_email_domain(outer_email)
        if outer_domain_company:
            company = outer_domain_company
        elif outer_name:
            company = outer_name
        elif outer_email:
            company = _humanize_email_local_part(outer_email)

    if not company:
        company = "Unknown Sender"

    if not candidate_name:
        candidate_name = "Unknown Candidate"

    return {
        "company": company,
        "candidate_name": candidate_name,
        "candidate_email": candidate_email,
        "is_forwarded": is_forwarded,
    }


def fetch_messages_for_account(email: str, max_results: int = 100, scan_date: str | None = None) -> list[dict]:
    access_token = _get_access_token_for_account(email)
    headers = {"Authorization": f"Bearer {access_token}"}
    query = _build_date_query(scan_date)

    messages = []
    page_token = None
    while len(messages) < max_results:
        params = {"maxResults": min(100, max_results - len(messages))}
        if query:
            params["q"] = query
        if page_token:
            params["pageToken"] = page_token

        list_resp = requests.get(
            f"{GMAIL_API_BASE}/messages?{urlencode(params)}",
            headers=headers,
            timeout=20,
        )
        list_resp.raise_for_status()
        data = list_resp.json()
        messages.extend(data.get("messages", []))
        page_token = data.get("nextPageToken")
        if not page_token:
            break

    target_date = scan_date.strip() if scan_date and scan_date.strip() else None
    fetched = []
    for msg in messages:
        detail_resp = requests.get(
            f"{GMAIL_API_BASE}/messages/{msg['id']}",
            headers=headers,
            params={"format": "full"},
            timeout=20,
        )
        detail_resp.raise_for_status()
        detail = detail_resp.json()

        received_date = _format_received_date(detail, target_date)
        if target_date and received_date != target_date:
            continue

        payload = detail.get("payload", {})
        msg_headers = payload.get("headers", [])
        subject = _get_header(msg_headers, "Subject") or "(No Subject)"
        sender = _get_header(msg_headers, "From") or ""
        snippet = detail.get("snippet") or ""
        body_text = _extract_body_text(payload)

        extracted = _extract_company_and_candidate(
            outer_sender=sender,
            subject=subject,
            snippet=snippet,
            body_text=body_text,
            connected_account=email,
        )

        fetched.append({
            "message_id": detail.get("id", msg["id"]),
            "subject": subject,
            "sender": sender,
            "company": extracted["company"],
            "candidate_name": extracted["candidate_name"],
            "candidate_email": extracted["candidate_email"],
            "is_forwarded": extracted["is_forwarded"],
            "snippet": snippet,
            "body_text": body_text,
            "received_date": received_date,
        })

    return fetched


def _hydrate_tokens_from_env() -> None:
    raw_json = (_os.getenv("GMAIL_TOKENS_JSON") or "").strip()
    if not raw_json:
        return
    try:
        mapping = json.loads(raw_json)
    except Exception:
        return
    if not isinstance(mapping, dict):
        return
    _ensure_tokens_dir()
    for acct_email, payload in mapping.items():
        if not acct_email or not payload:
            continue
        dest = _token_path_for_email(str(acct_email))
        if not dest.exists():
            content = payload if isinstance(payload, str) else json.dumps(payload)
            dest.write_text(content, encoding="utf-8")


_hydrate_tokens_from_env()