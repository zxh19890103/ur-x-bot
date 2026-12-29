from collections.abc import Collection
from datetime import datetime, timezone
import re
from typing import Literal, TypedDict
from urllib.parse import urlsplit


class OptionalCookieFields(TypedDict, total=False):
    expires: float
    sameSite: Literal["Strict", "Lax", "None"]
    partitionKey: str


class Cookie(OptionalCookieFields):
    name: str
    value: str
    domain: str
    path: str
    httpOnly: bool
    secure: bool


_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


def _normalize_domain(domain: str) -> str:
    if not isinstance(domain, str):
        raise ValueError("Cookie domains must be hostnames.")
    hostname = domain.removeprefix(".").lower()
    if (
        len(hostname) > 253
        or not hostname
        or any(not _DOMAIN_LABEL.fullmatch(label) for label in hostname.split("."))
    ):
        raise ValueError("Cookie domains must be ASCII hostnames.")
    return hostname


def parse_cookies(text: str, allowed_domains: Collection[str]) -> list[Cookie]:
    """Parse Chrome DevTools cookie rows for explicitly approved domains."""
    if isinstance(allowed_domains, str) or not allowed_domains:
        raise ValueError("Provide a non-empty collection of approved cookie domains.")
    approved = {_normalize_domain(domain) for domain in allowed_domains}
    cookies: list[Cookie] = []

    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        row = line.split("\t")
        if len(row) != 12 or not row[0] or not row[3].startswith("/"):
            raise ValueError(f"Invalid cookie format on line {line_number}.")
        try:
            domain = _normalize_domain(row[2])
        except ValueError:
            raise ValueError(f"Invalid cookie domain on line {line_number}.") from None
        if domain not in approved:
            raise ValueError(f"Unapproved cookie domain on line {line_number}.")
        if row[6] not in {"", "✓"} or row[7] not in {"", "✓"}:
            raise ValueError(f"Invalid cookie flags on line {line_number}.")

        cookie: Cookie = {
            "name": row[0],
            "value": row[1],
            "domain": row[2],
            "path": row[3],
            "httpOnly": row[6] == "✓",
            "secure": row[7] == "✓",
        }
        if row[9]:
            try:
                partition_url = urlsplit(row[9])
                partition_domain = _normalize_domain(partition_url.hostname or "")
            except ValueError:
                raise ValueError(f"Invalid partition key on line {line_number}.") from None
            if (
                partition_url.scheme not in {"http", "https"}
                or partition_url.username is not None
                or partition_url.password is not None
                or partition_url.path not in {"", "/"}
                or partition_url.query
                or partition_url.fragment
            ):
                raise ValueError(f"Invalid partition key on line {line_number}.")
            if partition_domain not in approved:
                raise ValueError(f"Unapproved partition key on line {line_number}.")
            cookie["partitionKey"] = row[9]
        if row[4].lower() != "session":
            try:
                expiry = datetime.fromisoformat(row[4].replace("Z", "+00:00"))
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                cookie["expires"] = expiry.timestamp()
            except (ValueError, OverflowError, OSError):
                raise ValueError(f"Invalid cookie expiry on line {line_number}.") from None
        if row[8] == "Strict":
            cookie["sameSite"] = "Strict"
        elif row[8] == "Lax":
            cookie["sameSite"] = "Lax"
        elif row[8] == "None":
            cookie["sameSite"] = "None"
        elif row[8]:
            raise ValueError(f"Invalid SameSite value on line {line_number}.")
        cookies.append(cookie)

    if not cookies:
        raise ValueError("No cookies found.")
    return cookies
