from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel, Field

from app.core.errors import PROBLEM_JSON, Conflict, FieldError, NotFound, ValidationFailed


class _Payload(BaseModel):
    deposit_amount: int = Field(gt=0)


@pytest.fixture
def app_with_routes(app: FastAPI) -> FastAPI:
    @app.get("/_test/conflict")
    async def conflict() -> None:
        raise Conflict(
            "Unit A-0304 is already reserved.",
            code="UNIT_NOT_AVAILABLE",
            title="Unit is not available",
            extra={"unit_code": "A-0304"},
        )

    @app.get("/_test/not-found")
    async def not_found() -> None:
        raise NotFound("Contact not found")

    @app.get("/_test/field-errors")
    async def field_errors() -> None:
        raise ValidationFailed(
            errors=[FieldError(field="phone", message="Invalid number", code="phone_invalid")]
        )

    @app.post("/_test/validate")
    async def validate(payload: _Payload) -> _Payload:
        return payload

    @app.get("/_test/crash")
    async def crash() -> None:
        msg = "secret internal detail"
        raise RuntimeError(msg)

    return app


@pytest.mark.usefixtures("app_with_routes")
async def test_app_error_renders_problem_json(client: AsyncClient) -> None:
    resp = await client.get("/_test/conflict")

    assert resp.status_code == 409
    assert resp.headers["content-type"] == PROBLEM_JSON
    body = resp.json()
    assert body["code"] == "UNIT_NOT_AVAILABLE"
    assert body["title"] == "Unit is not available"
    assert body["type"] == "https://errors.eshbelia.local/unit-not-available"
    assert body["detail"] == "Unit A-0304 is already reserved."
    assert body["instance"] == "/_test/conflict"
    assert body["unit_code"] == "A-0304"
    assert body["request_id"] == resp.headers["x-request-id"]


@pytest.mark.usefixtures("app_with_routes")
async def test_default_code_and_field_errors(client: AsyncClient) -> None:
    resp = await client.get("/_test/not-found")
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    resp = await client.get("/_test/field-errors")
    assert resp.status_code == 422
    assert resp.json()["errors"] == [
        {"field": "phone", "message": "Invalid number", "code": "phone_invalid"}
    ]


@pytest.mark.usefixtures("app_with_routes")
async def test_request_validation_error_lists_fields(client: AsyncClient) -> None:
    resp = await client.post("/_test/validate", json={"deposit_amount": 0})

    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert body["errors"][0]["field"] == "body.deposit_amount"
    assert body["errors"][0]["code"] == "greater_than"


async def test_unknown_route_is_problem_json(client: AsyncClient) -> None:
    resp = await client.get("/nope")

    assert resp.status_code == 404
    assert resp.headers["content-type"] == PROBLEM_JSON
    assert resp.json()["code"] == "NOT_FOUND"


async def test_wrong_method_is_problem_json(client: AsyncClient) -> None:
    resp = await client.delete("/health/live")
    assert resp.status_code == 405
    assert resp.json()["code"] == "METHOD_NOT_ALLOWED"


@pytest.mark.usefixtures("app_with_routes")
async def test_unhandled_exception_hides_internals(client: AsyncClient) -> None:
    resp = await client.get("/_test/crash")

    assert resp.status_code == 500
    body = resp.json()
    assert body["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in resp.text
    assert body["request_id"]
