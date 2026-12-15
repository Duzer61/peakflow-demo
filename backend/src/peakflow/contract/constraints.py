"""Передать формам ограничения из предметных модулей без ручной копии значений."""

from typing import Any

from peakflow.accounts.limits import (
    BIRTH_MIN_DATE,
    NAME_MAX,
    PASSWORD_MAX,
    PASSWORD_MIN,
    SHORT_PASSWORD_MAX,
    SHORT_PASSWORD_MIN_DISTINCT,
)
from peakflow.auth.email import EMAIL_LOCAL_PART_ASCII_PATTERN
from peakflow.auth.limits import OTP_DIGITS, OTP_PATTERN
from peakflow.auth.registration import DOCUMENT_VERSIONS
from peakflow.calculations.calendar import (
    AUTO_MONTHS_MIN_DAYS,
    MANUAL_MONTHS_MIN_DAYS,
    SEPARATE_PERIODS_MAX_DAYS,
)
from peakflow.calculations.methods import METHODS
from peakflow.comparison.limits import FEMALE_HEIGHT, MALE_HEIGHT
from peakflow.contract.admin import (
    BROADCAST_PHRASE,
    CONFIRMED_ADDRESS_MAX,
    MAIL_BODY_MAX,
    MAIL_SUBJECT_MAX,
)
from peakflow.measurements.limits import (
    COMMENT_MAX,
    HISTORY_DAYS,
    MEASUREMENT_MIN_DATE,
    PEF_MAX,
    PEF_MIN,
    RANGE_YEARS,
)
from peakflow.reports.limits import REPORT_COMMENT_CODEPOINTS_MAX


def form_constraints() -> dict[str, Any]:
    """Вернуть публичные границы и источники методики; календарь проверяет сервер."""
    return {
        "registrationDocuments": dict(DOCUMENT_VERSIONS),
        "admin": {
            "searchMax": CONFIRMED_ADDRESS_MAX,
            "subjectMax": MAIL_SUBJECT_MAX,
            "bodyMax": MAIL_BODY_MAX,
            "broadcastPhrase": BROADCAST_PHRASE,
        },
        "pef": {"min": PEF_MIN, "max": PEF_MAX, "integer": True},
        "comment": {"maxCodePoints": COMMENT_MAX},
        "reportComments": {"maxCodePoints": REPORT_COMMENT_CODEPOINTS_MAX},
        "name": {"maxCodePoints": NAME_MAX},
        "code": {"digits": OTP_DIGITS, "pattern": OTP_PATTERN},
        "newEmail": {"localPartPattern": EMAIL_LOCAL_PART_ASCII_PATTERN},
        "password": {
            "minCodePoints": PASSWORD_MIN,
            "maxCodePoints": PASSWORD_MAX,
            "shortMaxCodePoints": SHORT_PASSWORD_MAX,
            "shortMinDistinctCodePoints": SHORT_PASSWORD_MIN_DISTINCT,
        },
        "birthDate": {"min": BIRTH_MIN_DATE.isoformat()},
        "measurementDate": {"min": MEASUREMENT_MIN_DATE.isoformat()},
        "calculationMethods": [
            {
                "id": method.id,
                "effectiveOn": method.effective_on.isoformat(),
                "ageRange": method.age_range,
                "maleHeight": method.male_height,
                "femaleHeight": method.female_height,
                "sources": method.sources,
            }
            for method in METHODS
        ],
        "heightApplicability": {"male": MALE_HEIGHT, "female": FEMALE_HEIGHT},
        "chartDetail": {
            "separatePeriodsMaxDays": SEPARATE_PERIODS_MAX_DAYS,
            "manualMonthsMinDays": MANUAL_MONTHS_MIN_DAYS,
            "autoMonthsMinDays": AUTO_MONTHS_MIN_DAYS,
        },
        "historyDays": HISTORY_DAYS,
        "rangeCalendarYears": RANGE_YEARS,
    }
