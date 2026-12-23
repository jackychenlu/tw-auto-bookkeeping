"""A whole mailbox in an .mbox file. Apple Mail exports a folder with the file inside."""

import email
import mailbox
from collections.abc import Iterator
from email.message import EmailMessage
from email.policy import default
from pathlib import Path


def read(path: Path) -> Iterator[EmailMessage]:
    box = mailbox.mbox(path / "mbox" if path.is_dir() else path, create=False)
    try:
        for key in box.iterkeys():
            yield email.message_from_bytes(box.get_bytes(key), policy=default)
    finally:
        box.close()
