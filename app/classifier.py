import re


def _extract_company(sender: str, subject: str) -> str:
    # Try to get name before '<' in From header, e.g. "Google <no-reply@google.com>"
    match = re.match(r'^"?([^"<]+)"?\s*<', sender.strip())
    if match:
        name = match.group(1).strip()
        if name:
            return name[:80]

    # Fallback to email domain
    domain_match = re.search(r"@([A-Za-z0-9.-]+)", sender)
    if domain_match:
        domain = domain_match.group(1).split(".")[0]
        return domain.capitalize()

    return subject[:40] or "Unknown"


def _extract_key_date(text: str) -> str:
    patterns = [
        r"\b\d{4}-\d{2}-\d{2}\b",
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:,\s*\d{4})?\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            return m.group(0)
    return "Not specified"


def classify_and_extract(msg: dict) -> dict:
    subject = msg.get("subject", "(No Subject)")
    sender = msg.get("sender", "(Unknown Sender)")
    snippet = msg.get("snippet", "")
    body = msg.get("body_text") or msg.get("body") or ""
    combined = f"{subject}\n{snippet}\n{body}".lower()

    offer_keywords = [
        "offer letter",
        "job offer",
        "offer of employment",
        "compensation package",
        "ctc",
        "pleased to offer",
        "congratulations on your offer",
    ]
    interview_keywords = [
        "interview",
        "interview invite",
        "interview invitation",
        "interview scheduled",
        "schedule an interview",
        "technical round",
        "hr round",
        "assessment link",
        "coding test",
        "interview call",
        "mock interview",
        "round 1",
        "round 2",
    ]
    document_keywords = [
        "submit documents",
        "submit your documents",
        "upload documents",
        "send documents",
        "documents required",
        "document verification",
        "bgv",
        "background verification",
        "onboarding documents",
        "pan card",
        "aadhaar",
        "marksheets",
        "degree certificate",
        "relieving letter",
    ]
    noise_keywords = [
        "job alert",
        "jobs matching",
        "apply now",
        "new jobs for you",
        "unsubscribe",
    ]

    is_noise = any(k in combined for k in noise_keywords)

    if not is_noise and any(k in combined for k in offer_keywords):
        category = "Offer"
    elif not is_noise and any(k in combined for k in document_keywords):
        category = "Documents"
    elif not is_noise and any(k in combined for k in interview_keywords):
        category = "Interview"
    else:
        category = "Other"

    extracted_company = (msg.get("company") or "").strip()
    company = (
        extracted_company
        if extracted_company and extracted_company != "Unknown Sender"
        else _extract_company(sender, subject)
    )
    key_date = _extract_key_date(f"{subject} {snippet}")
    summary = (snippet or body or subject).strip().replace("\n", " ")[:220]

    return {
        "message_id": msg.get("message_id", ""),
        "subject": subject,
        "sender": sender,
        "company": company,
        "candidate_name": (msg.get("candidate_name") or "").strip(),
        "candidate_email": (msg.get("candidate_email") or "").strip(),
        "is_forwarded": bool(msg.get("is_forwarded", False)),
        "category": category,
        "role": "",
        "key_date": key_date,
        "summary": summary,
    }