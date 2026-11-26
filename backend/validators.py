"""Shared input checks. Every form that takes text goes through these."""
import re
from datetime import date

_L = r"[^\W\d_]"  # one letter (includes Ñ, é, etc.; excludes digits, _ and symbols)
# Letters, with single separators between parts: space, "Ma. ", hyphen, apostrophe. Optional trailing "." (Jr.)
NAME_RE = re.compile(_L + r"+(?:(?:\.?[ ]|[.'’\-])" + _L + r"+)*\.?")
ADDRESS_RE = re.compile(r"[\w ,.#/'’()\-]+")
PHONE_RE = re.compile(r"\+?[0-9][0-9 \-]*")


def clean(s):
    """Trim and collapse repeated spaces."""
    return re.sub(r"\s+", " ", (s or "").strip())


def name(value, label="Name", max_len=50):
    v = clean(value)
    if not v:
        raise ValueError(f"{label} is required.")
    if len(v) > max_len:
        raise ValueError(f"{label} must be {max_len} characters or fewer.")
    if not NAME_RE.fullmatch(v):
        raise ValueError(f"{label} can only contain letters, spaces, hyphens, apostrophes and periods (no numbers or symbols).")
    return v


def contact(value):
    v = clean(value)
    if not v:
        return None
    digits = re.sub(r"\D", "", v)
    if not PHONE_RE.fullmatch(v) or not 7 <= len(digits) <= 15 or len(v) > 20:
        raise ValueError("Contact number must have 7-15 digits and may only use digits, spaces, hyphens and a leading +.")
    return v


def address(value):
    v = clean(value)
    if not v:
        return None
    if len(v) > 255:
        raise ValueError("Address must be 255 characters or fewer.")
    if not ADDRESS_RE.fullmatch(v):
        raise ValueError("Address contains invalid characters. Use letters, numbers, spaces and , . # / ' - ( ) only.")
    return v


def birthdate(b, today):
    if b > today:
        raise ValueError("Birthdate cannot be in the future.")
    if b.year < today.year - 130:
        raise ValueError("Enter a valid birthdate.")
    return b