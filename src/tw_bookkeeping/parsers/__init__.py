"""The known formats. To add one, write a module beside these and list its class here."""

from .base import NotificationParser
from .fictional_bank_account import FictionalBankAccount
from .fictional_bank_card import FictionalBankCard
from .fictional_epayment import FictionalEpayment

PARSERS: tuple[NotificationParser, ...] = (FictionalBankCard(), FictionalBankAccount(), FictionalEpayment())
