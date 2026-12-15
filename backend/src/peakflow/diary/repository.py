"""Запросы дневника; транзакцией и правами владеет вызывающий сценарий."""

from datetime import date
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

from peakflow.contract import models as m
from peakflow.measurements.limits import HISTORY_LOOKAHEAD_DAYS


class DiaryRepository:
    """Читать и изменять owner-scoped исходники без собственного commit."""

    def __init__(self, session: Session, owner: UUID) -> None:
        """Сохранить Session и уже проверенного владельца без SQL."""
        self.session, self.owner = session, owner

    def settings(self) -> tuple[m.ComparisonSettings, int | None]:
        """Прочитать действующие входы и последнее личное значение из одного снимка."""
        row = (
            self.session.execute(
                text(
                    "SELECT birth_date,sex,height,mode,personal_pef,last_personal_pef "
                    "FROM comparison_settings WHERE account_id=:owner"
                ),
                {"owner": self.owner},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return m.ComparisonSettings(
                birth_date=None, sex=None, height=None, mode="none", personal_pef=None
            ), None
        last = row["last_personal_pef"]
        return m.ComparisonSettings(
            birth_date=row["birth_date"],
            sex=row["sex"],
            height=row["height"],
            mode=row["mode"],
            personal_pef=row["personal_pef"],
        ), last

    def save_settings(self, settings: m.ComparisonSettings, today: date) -> None:
        """Под account lock записать действующие входы и заменить итог местного дня."""
        params = {"owner": self.owner, "day": today, **settings.model_dump()}
        self.session.execute(
            text(
                "INSERT INTO comparison_settings (account_id,birth_date,sex,height,mode,"
                "personal_pef,last_personal_pef) "
                "VALUES (:owner,:birth_date,:sex,:height,:mode,:personal_pef,:personal_pef) "
                "ON CONFLICT (account_id) DO UPDATE SET birth_date=:birth_date,sex=:sex,"
                "height=:height,mode=:mode,personal_pef=:personal_pef,last_personal_pef="
                "COALESCE(EXCLUDED.last_personal_pef, comparison_settings.last_personal_pef)"
            ),
            params,
        )
        # При смене режима строка дня отражает итог, а последнее личное значение
        # остаётся отдельно. Receipt и ревизия входят в ту же транзакцию сценария.
        self.session.execute(
            text(
                "INSERT INTO comparison_daily_history (account_id,changed_on,birth_date,sex,"
                "height,mode,personal_pef) VALUES (:owner,:day,:birth_date,:sex,:height,:mode,"
                ":personal_pef) ON CONFLICT (account_id,changed_on) DO UPDATE SET "
                "birth_date=:birth_date,sex=:sex,height=:height,mode=:mode,personal_pef=:personal_pef"
            ),
            params,
        )

    def measurement(self, identity: str) -> m.Measurement | None:
        """Чужой/неверный ID не отличается от отсутствующего; owner-фильтр обязателен."""
        try:
            UUID(identity)
        except ValueError:
            return None
        row = (
            self.session.execute(
                text("SELECT * FROM measurements WHERE account_id=:owner AND id=:id"),
                {"owner": self.owner, "id": identity},
            )
            .mappings()
            .one_or_none()
        )
        return from_row(row) if row else None

    def measurements(self, start: date, end: date) -> list[m.Measurement]:
        """Материализовать ограниченный календарём диапазон до закрытия снимка."""
        rows = self.session.execute(
            text(
                "SELECT * FROM measurements WHERE account_id=:owner "
                "AND measured_on BETWEEN :start AND :end "
                "ORDER BY measured_on,period"
            ),
            {"owner": self.owner, "start": start, "end": end},
        ).mappings()
        return [from_row(row) for row in rows]

    def has_before(self, day: date) -> bool:
        """Проверить наличие более раннего замера владельца в текущем RR-снимке."""
        return bool(
            self.session.execute(
                text(
                    "SELECT EXISTS(SELECT 1 FROM measurements "
                    "WHERE account_id=:owner AND measured_on<:day)"
                ),
                {"owner": self.owner, "day": day},
            ).scalar_one()
        )

    def dates(self, start: date, end: date, before: date | None) -> list[date]:
        """Выбрать полные дни и ещё одну дату для признака следующей страницы."""
        return list(
            self.session.execute(
                text(
                    "SELECT DISTINCT measured_on FROM measurements WHERE account_id=:owner "
                    "AND measured_on BETWEEN :start AND :end "
                    "AND (CAST(:before AS date) IS NULL OR measured_on<:before) "
                    "ORDER BY measured_on DESC LIMIT :limit"
                ),
                {
                    "owner": self.owner,
                    "start": start,
                    "end": end,
                    "before": before,
                    "limit": HISTORY_LOOKAHEAD_DAYS,
                },
            ).scalars()
        )

    def slot(self, value: m.MeasurementInput, identity: str | None) -> bool:
        """Проверить слот под общим account lock, сохраняя unique как защиту БД."""
        return (
            self.session.execute(
                text(
                    "SELECT id FROM measurements WHERE account_id=:owner AND measured_on=:day "
                    "AND period=:period AND (CAST(:id AS uuid) IS NULL OR id<>:id)"
                ),
                {"owner": self.owner, "day": value.date, "period": value.period, "id": identity},
            ).first()
            is not None
        )

    def save(
        self, identity: UUID, value: m.MeasurementInput, revision: int, creating: bool
    ) -> None:
        """Сохранить полные поля; вызывающий сценарий уже проверил слот и ревизию."""
        params = {
            "owner": self.owner,
            "id": identity,
            "day": value.date,
            "period": value.period,
            "pef": value.pef,
            "comment": value.comment,
            "revision": revision,
            **value.symptoms.model_dump(),
        }
        if creating:
            sql = (
                "INSERT INTO measurements (id,account_id,measured_on,period,pef,comment,revision,"
                "cough,breathlessness,wheezing,chest_tightness) "
                "VALUES (:id,:owner,:day,:period,:pef,:comment,:revision,"
                ":cough,:breathlessness,:wheezing,:chest_tightness)"
            )
        else:
            sql = (
                "UPDATE measurements SET measured_on=:day,period=:period,pef=:pef,comment=:comment,"
                "revision=:revision,cough=:cough,breathlessness=:breathlessness,"
                "wheezing=:wheezing,chest_tightness=:chest_tightness,updated_at=now() "
                "WHERE id=:id AND account_id=:owner"
            )
        self.session.execute(text(sql), params)

    def delete(self, identity: str) -> None:
        """Физически удалить строку без серверной копии для RAM-отмены."""
        self.session.execute(
            text("DELETE FROM measurements WHERE account_id=:owner AND id=:id"),
            {"owner": self.owner, "id": identity},
        )


def from_row(row: RowMapping) -> m.Measurement:
    """Отделить публичный исходник от внутренних owner/timestamps."""
    return m.Measurement(
        id=row["id"],
        revision=row["revision"],
        date=row["measured_on"],
        period=row["period"],
        pef=row["pef"],
        comment=row["comment"],
        symptoms=m.Symptoms(**{key: row[key] for key in m.Symptoms.model_fields}),
    )
