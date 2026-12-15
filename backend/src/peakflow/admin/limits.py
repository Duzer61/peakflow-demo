"""Хранение журнала и закрытые виды административных действий."""

from datetime import timedelta
from typing import Literal

type JournalKind = Literal[
    "role", "pdf_quota", "deletion", "deletion_notice", "single_mail", "broadcast"
]
type MailJournalKind = Literal["deletion_notice", "single_mail", "broadcast"]
JOURNAL_TTL = timedelta(days=90)
