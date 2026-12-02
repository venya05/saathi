"""Masking applied before any text leaves the backend (docs/API.md 'Privacy rules')."""
import re

# 6 digits right after a code/OTP keyword (pincodes and order numbers stay visible)
_OTP_CTX = re.compile(r"((?<![a-zA-Z\u0900-\u097F])(?:code|otp|o\.t\.p|कोड|ओटीपी)\D{0,15}?)((?:\d[\s-]?){5}\d)(?!\d)", re.IGNORECASE)
_LONG = re.compile(r"(?<!\d)(\d[\s-]?){11,18}\d(?!\d)")       # 12-19 digit runs (cards, accounts)
_PHONE = re.compile(r"(?:\+?91[\s-]?)?([6-9]\d)(\d{3})[\s-]?(\d{2})(\d{3})(?!\d)")


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)[-10:]
    if len(digits) < 10:
        return phone
    return f"+91 {digits[:2]}XXX XX{digits[-3:]}"


def mask_text(text: str, otp_codes: tuple[str, ...] | list[str] = ()) -> str:
    text = _LONG.sub("[redacted]", text)
    text = _PHONE.sub(lambda m: f"+91 {m.group(1)}XXX XX{m.group(4)}", text)
    for code in otp_codes:  # the exact codes sent in this call, however they were spoken/spaced
        text = re.sub(r"(?<!\d)" + r"[\s-]?".join(code) + r"(?!\d)", "••••••", text)
    text = _OTP_CTX.sub(lambda m: m.group(1) + "••••••", text)
    return text
