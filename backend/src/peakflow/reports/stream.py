"""Ограниченная подача элементов Platypus без предварительной сборки всего отчёта."""

from collections.abc import Callable, Iterator
from typing import cast

from reportlab.platypus import Flowable
from reportlab.platypus.doctemplate import FrameActionFlowable
from reportlab.platypus.frames import Frame

# Размер порции ограничивает число одновременно созданных flowables.
STORY_BATCH_TARGET = 8


class StoryFeed(FrameActionFlowable):
    """
    Передавать очередную небольшую группу после потребления предыдущей.

    Не удерживает готовые таблицы/комментарии всего диапазона. Содержимое,
    созданное FrameAction, обрабатывается обычным механизмом split Platypus;
    остаток длинной строки заканчивается до следующего вызова подачи.
    Сам ReportLab всё ещё накапливает PDF-структуры страниц до save.
    """

    def __init__(self, source: Iterator[Flowable]) -> None:
        """Принять одноразовый итератор, ещё не создавая его содержимое."""
        Flowable.__init__(self)
        self.source = source

    def frameAction(self, frame: Frame) -> None:  # noqa: N802
        """Добавить до восьми элементов и продолжение; не разрывать keepWithNext."""
        batch: list[Flowable] = []
        for element in self.source:
            batch.append(element)
            # Заголовок на границе порции должен видеть следующее содержимое,
            # иначе keepWithNext свяжет его лишь с нулевой высотой StoryFeed.
            # В stubs метод не аннотирован; контракт проверен по закреплённому
            # Flowable: возвращается целочисленный флаг keepWithNext.
            keep_with_next = cast(Callable[[], int], element.getKeepWithNext)
            if len(batch) >= STORY_BATCH_TARGET and not keep_with_next():
                frame.add_generated_content(*batch, self)
                return
        if batch:
            frame.add_generated_content(*batch)
