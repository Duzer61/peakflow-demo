"""Научная методика и ревизия её программной реализации различаются."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from math import exp, log

from peakflow.measurements.limits import MEASUREMENT_MIN_DATE

from .models import Sex, positive_integer

MALE_HEIGHT = (160, 190)
FEMALE_HEIGHT = (152, 183)
AGE_RANGE = (18, 85)
CONTENT_REVISION = "summaries-2"

# Идентификатор и ссылки сохраняются в снимках и опознаются при печати.
NUNN_GREGG_EU_METHOD_ID = "nunn-gregg-1989-wright-eu-1"
NUNN_GREGG_STUDY = "https://doi.org/10.1136/bmj.298.6680.1068"
MINI_WRIGHT_CHART = "https://flexicare.com/wp-content/uploads/1902368_iss_4-Mini-Wright_Peak_Expiratory_Flow_Chart.pdf"
WRIGHT_EU_CONVERSION = (
    "https://web.archive.org/web/20070930094154/http://www.mortonmedical.co.uk/PEFscale.exe"
)
# Уравнение 6.4 - текстовый источник вместо загрузки исторического EXE.
# Старый URL оставлен идентификатором в уже сохранённых снимках.
WRIGHT_EU_CONVERSION_REFERENCE = (
    "https://era.ed.ac.uk/server/api/core/bitstreams/4e819e46-25bc-46d4-9ef0-0fefdc275b36"
    "/content#page=161"
)


def nunn_gregg_eu(sex: Sex, age: int, height: int) -> float:
    """Вычислить согласованную цепочку без промежуточного округления."""
    positive_integer(age)
    positive_integer(height)
    if sex not in ("male", "female"):
        raise ValueError("sex_invalid")
    bounds = MALE_HEIGHT if sex == "male" else FEMALE_HEIGHT
    if not AGE_RANGE[0] <= age <= AGE_RANGE[1] or not bounds[0] <= height <= bounds[1]:
        raise ValueError("method_parameters_unsupported")
    if sex == "male":
        wright = exp(0.544 * log(age) - 0.0151 * age - 74.7 / height + 5.48)
    elif sex == "female":
        wright = exp(0.376 * log(age) - 0.0120 * age - 58.8 / height + 5.63)
    return 50.356 + 0.4 * wright + 0.0008814 * wright**2 - 0.0000001116 * wright**3


@dataclass(frozen=True)
class Method:
    """Дата действия в проекте не является датой публикации исследования."""

    id: str
    effective_on: date
    implementation_revision: str
    sources: tuple[str, ...]
    calculate: Callable[[Sex, int, int], float]
    age_range: tuple[int, int] = AGE_RANGE
    male_height: tuple[int, int] = MALE_HEIGHT
    female_height: tuple[int, int] = FEMALE_HEIGHT


METHODS = (
    Method(
        id=NUNN_GREGG_EU_METHOD_ID,
        effective_on=MEASUREMENT_MIN_DATE,
        implementation_revision="1",
        sources=(NUNN_GREGG_STUDY, MINI_WRIGHT_CHART, WRIGHT_EU_CONVERSION_REFERENCE),
        calculate=nunn_gregg_eu,
    ),
)


def method_on(on: date, methods: tuple[Method, ...] = METHODS) -> Method:
    """Выбрать научную версию по дате записи, включая ввод задним числом."""
    if (
        not methods
        or len({method.id for method in methods}) != len(methods)
        or any(a.effective_on >= b.effective_on for a, b in zip(methods, methods[1:], strict=False))
    ):
        raise ValueError("method_catalog_invalid")
    for method in reversed(methods):
        if on >= method.effective_on:
            return method
    raise ValueError("method_date_unsupported")


def calculation_version(start: date, end: date, methods: tuple[Method, ...] = METHODS) -> str:
    """
    Вернуть детерминированную версию расчётного содержания диапазона.

    Включает общий CONTENT_REVISION и применимые научные ID/ревизии реализации;
    будущий метод за end не меняет результат. Пользовательские данные и текущее
    время не участвуют. Обратный диапазон/неверный каталог дают ValueError.
    """
    if end < start:
        raise ValueError("range_invalid")
    first = method_on(start, methods)
    applicable = (first,) + tuple(
        method for method in methods if start < method.effective_on <= end
    )
    # Префикс длины исключает неоднозначное склеивание ID; медицинских данных нет.
    parts = [CONTENT_REVISION]
    for method in applicable:
        parts.extend((method.id, method.effective_on.isoformat(), method.implementation_revision))
    canonical = "".join(f"{len(part)}:{part}" for part in parts)
    return "calc-1-" + sha256(canonical.encode()).hexdigest()[:24]
