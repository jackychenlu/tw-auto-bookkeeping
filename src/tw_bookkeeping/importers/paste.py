"""Text copied from a notice."""

from email.message import EmailMessage


def read(text: str) -> list[EmailMessage]:
    msg = EmailMessage()
    msg.set_content(text)
    return [msg]
