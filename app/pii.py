import re

# Public contacts listed in the fictional company policies.
HELPDESK_EMAILS = frozenset({"hr.helpdesk@example.com", "it.helpdesk@example.com"})
HELPDESK_PHONES = {
    "international_phone": frozenset({"12025550142", "0012025550142"}),
    "phone": frozenset({"2025550142"}),
}

# Ten-digit national numbers, including common mobile and landline groupings.
NATIONAL_PHONE = (
    r"(?:\d{10}|\d{5}[ .-]\d{5}|(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]\d{4}"
    r"|\d{2}[ .-]\d{4}[ .-]\d{4}|\d{2}[ .-]\d{8}|\d{3}[ .-]\d{7}|\d{4}[ .-]\d{6})"
)

# Prefer full international phone matches over overlapping 12-digit Aadhaar matches.
# A single substitution preserves allow-listed contacts without matching their substrings again.
PII_PATTERN = re.compile(
    r"(?P<email>[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)+)"
    r"|(?P<pan>(?<![A-Z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Z0-9]))"
    rf"|(?P<international_phone>(?<![A-Z0-9+])(?:(?:\+\d{{1,3}}|00\d{{1,3}}|91[ .-])"
    rf"[ .-]?{NATIONAL_PHONE}|(?:\+|00)\d{{8,15}})(?![A-Z0-9]))"
    r"|(?P<aadhaar>(?<![A-Z0-9])\d{4}[ \t-]?\d{4}[ \t-]?\d{4}(?![A-Z0-9]))"
    rf"|(?P<phone>(?<![A-Z0-9+])(?:0[ .-]?)?{NATIONAL_PHONE}(?![A-Z0-9]))",
    re.IGNORECASE,
)


def redact_pii(text: str) -> str:
    """Redact common PII formats while preserving exact public helpdesk contacts."""
    def replace(match: re.Match[str]) -> str:
        value = match.group()
        kind = match.lastgroup
        if kind == "email" and value.casefold() in HELPDESK_EMAILS:
            return value
        if kind in ("international_phone", "phone"):
            digits = re.sub(r"\D", "", value)
            if digits in HELPDESK_PHONES[kind]:
                return value
            return "[REDACTED_PHONE]"
        return f"[REDACTED_{kind.upper()}]"

    return PII_PATTERN.sub(replace, text)
