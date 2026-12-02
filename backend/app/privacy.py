"""Masking applied before any text leaves the backend (docs/API.md 'Privacy rules')."""
import re

_OTP = re.compile(r"(?<!\d)(\d[\s-]?){5}\d(?!\d)")          # 6 digits, optionally spaced
_LONG = re.compile(r"(?<!\d)(\d[\s-]?){11,18}\d(?!\d)")       # 12-19 digit runs (cards, accounts)
_PHONE = re.compile(r"(?:\+?91[\s-]?)?([6-9]\d)(\d{3})[\s-]?(\d{2})(\d{3})(?!\d)")


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)[-10:]
    if len(digits) < 10:
        return phone
    return f"+91 {digits[:2]}XXX XX{digits[-3:]}"


def mask_text(text: str) -> str:
    text = _LONG.sub("[redacted]", text)
    text = _PHONE.sub(lambda m: f"+91 {m.group(1)}XXX XX{m.group(4)}", text)
    text = _OTP.sub("••••••", text)
    return text
