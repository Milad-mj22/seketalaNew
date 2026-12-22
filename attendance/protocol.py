import re
from datetime import datetime
from hashlib import sha256
from uuid import UUID


TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")
UTC_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)"
)


def token_digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def parse_uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    return UUID(value)


def parse_timestamp(value):
    if not isinstance(value, str) or not UTC_TIMESTAMP.fullmatch(value):
        raise ValueError
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not 2 <= parsed.year <= 9998:
        raise ValueError
    return parsed
