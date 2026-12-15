from typing import Any

from peakflow.contract.export import build_openapi


def test_contract_describes_future_api_without_exposing_runtime_routes() -> None:
    schema = build_openapi()
    assert "/api/v1/diary/overview" in schema["paths"]
    assert "/api/v1/operations/{operation_id}" in schema["paths"]
    assert "/api/v1/auth/flows/{flow_id}" in schema["paths"]
    assert "/api/v1/reports/{report_id}/file" in schema["paths"]
    assert "/api/v1/mail" not in schema["paths"]


def test_no_contract_endpoints_are_enabled_on_runtime() -> None:
    from peakflow.app import create_app

    assert create_app().openapi()["paths"] == {}


def test_dto_rejects_unicode_overflow_fractional_pef_and_invalid_ranges() -> None:
    import pytest
    from pydantic import ValidationError

    from peakflow.contract.models import DateRange, MeasurementInput

    valid = {
        "date": "2026-10-29",
        "period": "am",
        "pef": 999,
        "symptoms": {},
        "comment": "😀" * 500,
        "timezone": "Europe/Moscow",
    }
    assert len(MeasurementInput.model_validate(valid).comment) == 500
    for changes in (
        {"pef": 1.5},
        {"pef": True},
        {"pef": 1000},
        {"comment": "😀" * 501},
        {"timezone": "Unknown/Zone"},
    ):
        with pytest.raises(ValidationError):
            MeasurementInput.model_validate({**valid, **changes})
    DateRange.model_validate({"start": "2024-02-29", "end": "2029-02-28", "timezone": "UTC"})
    with pytest.raises(ValidationError):
        DateRange.model_validate({"start": "2024-02-29", "end": "2029-03-01", "timezone": "UTC"})
    with pytest.raises(ValidationError):
        DateRange.model_validate({"start": "2020-01-01", "end": "2025-01-01", "timezone": "UTC"})


def test_comparison_settings_keep_the_archive_closed() -> None:
    import pytest
    from pydantic import ValidationError

    from peakflow.contract.models import ComparisonSettings

    empty: dict[str, object] = {
        "birth_date": None,
        "sex": None,
        "height": None,
        "personal_pef": None,
        "mode": "none",
    }
    assert ComparisonSettings.model_validate(empty).mode == "none"
    assert (
        ComparisonSettings.model_validate(
            {**empty, "mode": "personal", "personal_pef": 540}
        ).personal_pef
        == 540
    )
    invalid: tuple[dict[str, object], ...] = (
        {"personal_pef": 540},
        {"mode": "personal", "personal_pef": 1000},
        {"personal_changes": []},
        {"last_personal_pef": 540},
    )
    for overrides in invalid:
        with pytest.raises(ValidationError):
            ComparisonSettings.model_validate({**empty, **overrides})


def test_problem_catalog_has_bijective_types_and_safe_fields() -> None:
    from peakflow.contract.errors import ERRORS, problem_type

    assert len({problem_type(code) for code in ERRORS}) == len(ERRORS)
    fields = build_openapi()["components"]["schemas"]["FieldError"]["properties"]
    assert set(fields) == {"field", "code"}


def visit_schema(schema: dict[str, Any], node: object) -> None:
    if isinstance(node, dict):
        if "$ref" in node:
            value = schema
            for segment in node["$ref"].removeprefix("#/").split("/"):
                value = value[segment]
        for child in node.values():
            visit_schema(schema, child)
    elif isinstance(node, list):
        for child in node:
            visit_schema(schema, child)


def test_schema_references_resolve_and_mutations_require_csrf() -> None:
    schema = build_openapi()

    visit_schema(schema, schema)
    names = []
    for path in schema["paths"].values():
        for method, operation in path.items():
            names.append(operation["operationId"])
            if method not in ("get", "head"):
                assert any(
                    p["name"] == "X-CSRF-Token" and p["required"] for p in operation["parameters"]
                )
    assert len(names) == len(set(names))


def test_offline_migration_exports_without_connections() -> None:
    import io
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    output = io.StringIO()
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"), output_buffer=output)
    command.upgrade(config, "head", sql=True)
    sql = output.getvalue()
    assert "CREATE TABLE measurements" in sql
    assert "CREATE UNIQUE INDEX accounts_active_email" in sql
    assert "INSERT INTO alembic_version" in sql
    assert "0001" in sql


def test_registration_address_can_be_corrected_and_resend_times_are_independent() -> None:
    schema = build_openapi()
    assert "/api/v1/auth/flows/{flow_id}/address" in schema["paths"]
    timings = schema["components"]["schemas"]["FlowCodes"]["properties"]
    assert set(timings) == {"primary", "old", "new"}
