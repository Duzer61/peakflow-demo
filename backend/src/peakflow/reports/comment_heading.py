"""Подпись повторяемой ячейки комментария при однопроходной вёрстке PDF."""

from reportlab.platypus import Flowable, Paragraph


class CommentHeading(Flowable):
    """
    Различать начало и продолжение одного комментария по фактической странице.

    Повторяемая строка LongTable сохраняет тот же Flowable при split.
    Состояние принадлежит только одному комментарию в одном документе;
    предварительные wrap/split не считаются появлением текста на странице.
    """

    def __init__(self, initial: Paragraph, continued: Paragraph) -> None:
        """Принять уже экранированные подписи, не меняя их стили и размер шрифта."""
        super().__init__()
        self.initial = initial
        self.continued = continued
        self.first_page: int | None = None
        self.initial_height = 0.0
        self.continued_height = 0.0

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        """Зарезервировать большую высоту двух подписей до выбора при рисовании."""
        _, self.initial_height = self.initial.wrap(availWidth, availHeight)
        _, self.continued_height = self.continued.wrap(availWidth, availHeight)
        self.width = availWidth
        self.height = max(self.initial_height, self.continued_height)
        return self.width, self.height

    def draw(self) -> None:
        """Пометить только повтор на следующем листе, а не начало комментария."""
        page = self.canv.getPageNumber()
        if self.first_page is None:
            # Фиксируем страницу только здесь: измерение и неудачная попытка
            # поместить таблицу в остаток листа не должны включать «продолжение».
            self.first_page = page
        initial = page == self.first_page
        paragraph = self.initial if initial else self.continued
        height = self.initial_height if initial else self.continued_height
        paragraph.drawOn(self.canv, 0, self.height - height)
