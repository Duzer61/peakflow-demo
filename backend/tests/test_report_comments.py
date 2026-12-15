import json
import subprocess
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError
from test_report_model import sample_model

from peakflow.calculations.models import Measurement, Settings
from peakflow.calculations.summaries import calculate
from peakflow.contract.common import DateRange
from peakflow.contract.constraints import form_constraints
from peakflow.contract.reports import ReportRequest
from peakflow.reports.model import CommentsLimitExceeded, ReportModel, prepare


def budget_model(count: int, *, include: bool) -> ReportModel:
    """Собрать реальные расчётные исходники, не обходя проверку через model_copy."""
    base = sample_model()
    first = base.parameters.range.start
    values = []
    remaining = count
    index = 0
    while remaining:
        length = min(remaining, 500)
        values.append(
            Measurement(
                UUID(int=index + 1),
                first + timedelta(days=index // 2),
                "am" if index % 2 == 0 else "pm",
                460,
                comment=("🌿\n" * 249 + "🌿Z")[:length],
            )
        )
        remaining -= length
        index += 1
    last = values[-1].date
    period = DateRange(start=first, end=last, timezone="Europe/Moscow")
    parameters = base.parameters.model_dump() | {"range": period, "include_comments": include}
    params = type(base.parameters).model_validate(parameters)
    calculated = calculate(values, Settings(), first, last, last, "days")
    context = base.context.model_copy(
        update={"range": period, "calculation_version": calculated.calculation_version}
    )
    return prepare(params, base.prepared_at, context, Settings(), calculated, ())


def test_exact_budget_counts_unicode_and_newlines_without_truncation() -> None:
    model = budget_model(100_000, include=True)
    assert sum(len(e.measurement.comment) for e in model.calculated.entries) == 100_000
    assert model.parameters.include_comments is True


def test_over_budget_is_rejected_before_layout_without_exposing_content() -> None:
    with pytest.raises(CommentsLimitExceeded, match="report_comments_limit") as caught:
        budget_model(100_001, include=True)
    assert "🌿" not in str(caught.value)
    assert caught.value.total == 100_001
    assert caught.value.limit == 100_000


def test_disabling_comments_removes_snapshot_content_and_keeps_calculations() -> None:
    model = budget_model(100_001, include=False)
    assert model.parameters.include_comments is False
    assert all(e.measurement.comment == "" for e in model.calculated.entries)
    assert len(model.calculated.entries) == 201
    assert model.calculated.statistics.coverage.count == 201
    assert model.calculated.statistics.maximum == 460
    assert all(e.measurement.pef == 460 for e in model.calculated.entries)
    assert "🌿" not in model.model_dump_json()
    assert ReportModel.model_validate_json(model.model_dump_json()) == model


def test_restored_model_cannot_bypass_comment_budget_or_disabled_content() -> None:
    valid = sample_model()
    with pytest.raises(ValidationError):
        ReportModel.model_validate(
            valid.model_dump()
            | {
                "parameters": valid.parameters.model_dump() | {"include_comments": False},
            }
        )
    # Контракт входного набора остаётся под проверкой и при чтении JSON snapshot.
    over = budget_model(100_000, include=True)
    extra = replace(
        over.calculated.entries[0],
        measurement=replace(over.calculated.entries[0].measurement, id=UUID(int=5000), comment="Z"),
    )
    values = over.model_dump() | {
        "calculated": replace(over.calculated, entries=(*over.calculated.entries, extra))
    }
    with pytest.raises(ValidationError, match="report_comments_limit"):
        ReportModel.model_validate(values)


def test_contract_default_and_strict_flag_and_exported_limit() -> None:
    base = sample_model()
    payload = base.parameters.model_dump() | {
        "operation": {
            "operation_id": str(UUID(int=1)),
            "permit": "synthetic-only",
            "expires_at": "2026-11-02T00:00:00Z",
        }
    }
    payload.pop("include_comments")
    assert ReportRequest.model_validate(payload).include_comments is True
    assert (
        ReportRequest.model_validate(payload | {"include_comments": False}).include_comments
        is False
    )
    for value in ("false", 0, 1, None):
        with pytest.raises(ValidationError):
            ReportRequest.model_validate(payload | {"include_comments": value})
    assert form_constraints()["reportComments"]["maxCodePoints"] == 100_000


def test_excluding_comments_does_not_mutate_source_or_recalculate_results() -> None:
    original = sample_model()
    assert original.settings is not None
    parameters = type(original.parameters).model_validate(
        original.parameters.model_dump() | {"include_comments": False}
    )
    projected = prepare(
        parameters,
        original.prepared_at,
        original.context,
        original.settings,
        original.calculated,
        original.bands,
    )
    assert original.calculated.entries[0].measurement.comment
    assert projected.calculated.entries[0].measurement.comment == ""
    assert projected.calculated.points is original.calculated.points
    assert projected.calculated.statistics is original.calculated.statistics
    assert projected.calculated.entries[0].comparison is original.calculated.entries[0].comparison
    assert (
        projected.calculated.entries[0].measurement.symptoms
        is original.calculated.entries[0].measurement.symptoms
    )


def test_probe_rejects_over_limit_before_creating_pdf(tmp_path: Path) -> None:
    output = tmp_path / "over-budget.pdf"
    completed = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("report_probe.py")),
            str(output),
            "--comment-budget",
            "100001",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert json.loads(completed.stdout) == {
        "phase": "rejected",
        "code": "report_comments_limit",
        "total": 100001,
        "limit": 100000,
    }
    assert not output.exists()


def test_pdf_normalizes_legacy_empty_lines_without_changing_diary() -> None:
    original = sample_model()
    assert original.settings is not None
    legacy = replace(
        original.calculated,
        entries=(
            replace(
                original.calculated.entries[0],
                measurement=replace(
                    original.calculated.entries[0].measurement, comment="\n" * 499 + "Z"
                ),
            ),
        ),
    )
    model = prepare(
        original.parameters,
        original.prepared_at,
        original.context,
        original.settings,
        legacy,
        original.bands,
    )
    assert model.calculated.entries[0].measurement.comment == "Z"
    assert legacy.entries[0].measurement.comment == "\n" * 499 + "Z"
    assert model.calculated.statistics is legacy.statistics
    assert model.calculated.points is legacy.points


def test_report_budget_counts_normalized_text_of_legacy_records() -> None:
    base = budget_model(100001, include=False)
    entries = tuple(
        replace(entry, measurement=replace(entry.measurement, comment="\n" * 499 + "Z"))
        for entry in base.calculated.entries
    )
    legacy = replace(base.calculated, entries=entries)
    assert sum(len(e.measurement.comment) for e in legacy.entries) == 100500
    parameters = type(base.parameters).model_validate(
        base.parameters.model_dump() | {"include_comments": True}
    )
    assert base.settings is not None
    projected = prepare(
        parameters, base.prepared_at, base.context, base.settings, legacy, base.bands
    )
    assert sum(len(e.measurement.comment) for e in projected.calculated.entries) == 201
    restored = ReportModel.model_validate(
        base.model_dump() | {"parameters": parameters, "calculated": legacy}
    )
    assert restored == projected
    assert all(len(e.measurement.comment) == 500 for e in legacy.entries)
