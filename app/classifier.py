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
    body = msg.get("body", "")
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
        "interview invite",
        "interview invitation",
        "interview scheduled",
        "schedule an interview",
        "technical round",
        "hr round",
        "assessment link",
        "coding test",
        "interview call",
    ]
    noise_keywords = [
        "job alert",
        "jobs matching",
        "apply now",
        "new jobs for you",
        "unsubscribe",
        "ipo is live",
        "payment due",
        "overdue",
    ]

    if any(k in combined for k in offer_keywords) and not any(k in combined for k in noise_keywords):
        category = "Offer"
    elif any(k in combined for k in interview_keywords) and not any(k in combined for k in noise_keywords):
        category = "Interview"
    else:
        category = "Other"

    company = _extract_company(sender, subject)
    key_date = _extract_key_date(f"{subject} {snippet}")
    summary = (snippet or body or subject).strip().replace("\n", " ")[:220]

    return {
        "message_id": msg.get("message_id", ""),
        "subject": subject,
        "sender": sender,
        "category": category,
        "company": company,
        "role": "",
        "key_date": key_date,
        "summary": summary,
    }