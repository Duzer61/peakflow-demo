"""Безопасный отказ сценария без пользовательского содержимого."""


class Rejected(Exception):
    """Код и необязательное время ожидания — единственная публичная диагностика."""

    def __init__(
        self,
        code: str,
        retry: int | None = None,
        *,
        persist: bool = False,
        comment_codepoints: int | None = None,
    ) -> None:
        """Сохранить безопасный код; persist требует commit счётчиков перед отказом."""
        super().__init__(code)
        self.code = code
        self.retry = retry
        self.persist = persist
        self.comment_codepoints = comment_codepoints
