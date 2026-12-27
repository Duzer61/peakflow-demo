"""Детерминированный OpenAPI из DTO без импорта runtime и без соединений."""

import argparse
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from peakflow.activity.limits import DEFAULT_PERIOD
from peakflow.branding import BRAND_EN
from peakflow.contract import models as m
from peakflow.contract.constraints import form_constraints
from peakflow.contract.endpoints import API_PREFIX, ENDPOINTS
from peakflow.contract.errors import ERRORS, problem_type
from peakflow.contract.runtime import RUNTIME_ENDPOINTS


def reference(model: type[BaseModel]) -> dict[str, str]:
    """Сослаться на общий DTO без независимого описания ограничений."""
    return {"$ref": f"#/components/schemas/{model.__name__}"}


def build_openapi() -> dict[str, Any]:
    """Собрать контракт без секретов, settings, БД, ASGI-startup и реальной почты."""
    models: set[type[BaseModel]] = {m.Problem}
    for endpoint in ENDPOINTS:
        if endpoint.request:
            models.add(endpoint.request)
        if endpoint.response:
            models.add(endpoint.response)
    _, definitions = models_json_schema(
        [(model, "validation") for model in sorted(models, key=lambda item: item.__name__)],
        ref_template="#/components/schemas/{model}",
    )
    definitions["$defs"]["Problem"]["properties"]["code"]["enum"] = sorted(ERRORS)
    definitions["$defs"]["Problem"]["properties"]["type"]["enum"] = [
        problem_type(code) for code in sorted(ERRORS)
    ]
    paths: dict[str, Any] = {}
    for endpoint in ENDPOINTS:
        response: dict[str, Any] = {"description": "Успешный результат"}
        if endpoint.response:
            response["content"] = {"application/json": {"schema": reference(endpoint.response)}}
        else:
            if endpoint.method == "get":
                response["content"] = {
                    "application/pdf": {"schema": {"type": "string", "format": "binary"}}
                }
            response["headers"] = {
                name: {"schema": {"type": "string"}}
                for name in ("Accept-Ranges", "Content-Length", "Content-Disposition", "ETag")
            }
        response.setdefault("headers", {})["Cache-Control"] = {
            "schema": {"type": "string", "const": "no-store"}
        }
        if endpoint.name in (
            "login",
            "verify",
            "recoveryComplete",
            "passwordChange",
            "logout",
            "accountDelete",
            "session",
        ):
            response["headers"]["Set-Cookie"] = {"schema": {"type": "string"}}
        responses = {str(endpoint.status): response}
        for status in sorted(set(ERRORS.values())):
            responses[str(status)] = {
                "description": "RFC 9457; код из x-problem-codes",
                "content": {"application/problem+json": {"schema": reference(m.Problem)}},
                "headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}},
            }
            if status == 429 or status == 503:
                responses[str(status)]["headers"]["Retry-After"] = {
                    "schema": {"type": "string", "pattern": "^[0-9]+$"}
                }
        parameters: list[dict[str, Any]] = []
        for part in endpoint.path.split("/"):
            if part.startswith("{"):
                parameters.append(
                    {
                        "name": part[1:-1],
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    }
                )
        if endpoint.name in ("measurement", "comparison"):
            parameters.append(
                {
                    "name": "timezone",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "string", "default": "UTC"},
                }
            )
        if endpoint.name in ("adminOverview", "adminUser"):
            parameters.append(
                {
                    "name": "period_days",
                    "in": "query",
                    "required": False,
                    "schema": {
                        "$ref": "#/components/schemas/ActivityPeriod",
                        "default": DEFAULT_PERIOD.value,
                    },
                }
            )
        if endpoint.name == "reportFile":
            parameters.append(
                {"name": "Range", "in": "header", "required": False, "schema": {"type": "string"}}
            )
            responses["206"] = {
                **response,
                "description": "Один диапазон байтов",
                "headers": {**response["headers"], "Content-Range": {"schema": {"type": "string"}}},
            }
        if endpoint.name in ("reportFile", "reportFileHead"):
            responses["416"]["headers"]["Content-Range"] = {"schema": {"type": "string"}}
        if endpoint.method not in ("get", "head"):
            parameters.append(
                {
                    "name": "X-CSRF-Token",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "string"},
                }
            )
        operation: dict[str, Any] = {
            "operationId": endpoint.name,
            "responses": responses,
            "parameters": parameters,
            "security": [
                {
                    "sessionCookie"
                    if endpoint.access in {"session", "admin", "owner"}
                    else "browserCookie": []
                }
            ],
            "x-access-context": endpoint.access,
            "x-cache-control": "no-store",
            "description": (
                "Реализован в локальном runtime."
                if endpoint.name in RUNTIME_ENDPOINTS
                else "Проектный контракт; runtime-обработчик ещё не реализован."
            ),
            "x-runtime-implemented": endpoint.name in RUNTIME_ENDPOINTS,
        }
        if endpoint.name == "session" or endpoint.access == "public":
            operation["security"] = []
        if endpoint.request:
            operation["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": reference(endpoint.request)}},
            }
        paths.setdefault(API_PREFIX + endpoint.path, {})[endpoint.method] = operation
    return {
        "openapi": "3.1.0",
        "info": {
            "title": f"{BRAND_EN} API contract",
            "version": "1.3.0",
            "description": "Аккаунт/auth реализованы локально; остальные сценарии проектные.",
        },
        "paths": paths,
        "components": {
            "schemas": definitions["$defs"],
            "securitySchemes": {
                "sessionCookie": {"type": "apiKey", "in": "cookie", "name": "__Host-pf-session"},
                "browserCookie": {"type": "apiKey", "in": "cookie", "name": "__Host-pf-browser"},
            },
        },
        "x-form-constraints": form_constraints(),
        "x-problem-codes": {
            code: {"status": status, "type": problem_type(code)} for code, status in ERRORS.items()
        },
    }


def main() -> None:
    """Записать стабильный JSON по явно указанному пути."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    arguments.output.write_text(
        json.dumps(build_openapi(), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
