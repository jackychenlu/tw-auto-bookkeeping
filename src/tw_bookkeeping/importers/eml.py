"""A single message in an .eml file."""

import email
from email.message import EmailMessage
from email.policy import default
from pathlib import Path


def read(path: Path) -> list[EmailMessage]:
    return [email.message_from_bytes(path.read_bytes(), policy=default)]
