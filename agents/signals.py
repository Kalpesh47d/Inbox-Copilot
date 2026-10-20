"""Cheap, rule-based hints computed in Python (no AI). They make the small model's job easier."""
import re

_AUTOMATED = re.compile(
    r"no-?reply|do-?not-?reply|mailer|notifications?@|alerts?@|offers?@|news(letter)?@|info@|"
    r"updates?@|marketing@|billing@|receipts?@|support@|digest|jobalerts|shipment|appointments?@",
    re.I,
)


def is_no_reply(sender: str) -> bool:
    """Replying to these goes nowhere."""
    return bool(re.search(r"no-?reply|do-?not-?reply|mailer-daemon|notifications?@", sender, re.I))


def sender_kind(sender: str) -> str:
    """'automated' for system/marketing addresses, otherwise 'person'."""
    return "automated" if _AUTOMATED.search(sender) else "person"


# ---------- phishing signals (rule-based, runs BEFORE the model) ----------

_FREEMAIL = re.compile(r"@(gmail|yahoo|outlook|hotmail|rediffmail|proton(mail)?)\.", re.I)
_BRAND_WORDS = re.compile(
    r"bank|sbi|hdfc|icici|axis|kotak|paytm|phonepe|netflix|amazon|flipkart|hr\b|payroll|"
    r"support|alerts?|kyc|lucky|winner|lottery|desk|official|verify", re.I)
_ASKS_SECRET = re.compile(
    r"password|\botp\b|upi pin|\bpin\b|\bcvv\b|card details|bank (account )?details|"
    r"processing fee|\bpan\b|aadhaar|login with", re.I)
_URGENCY = re.compile(
    r"urgent|immediately|within \d+ hours?|will be (blocked|suspended|cancelled|closed)|"
    r"cancelled today|on hold|last warning|act now", re.I)
_RISKY_LINK = re.compile(
    r"(https?://|\[link: )[^\s\]]*(verify|secure|login|update|kyc|billing|portal|claim)[^\s\]]*", re.I)
_LOOKALIKE = re.compile(r"(netf1ix|amaz0n|paypa1|g00gle|faceb00k|hdfcc|sbii|-secure-|secure-login)", re.I)


def phishing_signals(sender: str, body: str) -> list[str]:
    """Return human-readable reasons. Flag only when a secret/money ask comes with a second sign."""
    text = f"{sender}\n{body}"
    reasons = []
    asks_secret = bool(_ASKS_SECRET.search(body))
    if asks_secret:
        reasons.append("asks for passwords, OTP, card/bank details or a fee")
    if _FREEMAIL.search(sender) and _BRAND_WORDS.search(sender):
        reasons.append("claims to be a company but uses a free email address")
    if _LOOKALIKE.search(text):
        reasons.append("look-alike domain")
    if _RISKY_LINK.search(body):
        reasons.append("link to a verify/login/update page")
    if _URGENCY.search(body):
        reasons.append("pressure: urgent deadline or threat")
    return reasons if asks_secret and len(reasons) >= 2 else []
