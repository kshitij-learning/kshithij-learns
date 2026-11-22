"""The problem+json error model, strict input and the probes without a database."""

import logging

import pytest
from fastapi.testclient import TestClient


def assert_problem(response_status: int, body: dict[str, object], code: str) -> None:
    assert body["status"] == response_status
    assert body["code"] == code
    assert body["type"] == "about:blank"
    assert isinstance(body["title"], str)


def test_api_errors_become_problems_with_the_trace_id(client: TestClient) -> None:
    response = client.get("/test/teapot")

    assert response.status_code == 418
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert_problem(418, body, "teapot")
    assert body["detail"] == "Short and stout."
    assert body["trace_id"] == response.headers["traceparent"].split("-")[1]


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [("GET", "/nowhere", 404, "not_found"), ("DELETE", "/healthz", 405, "method_not_allowed")],
)
def test_routing_errors_are_problems(
    client: TestClient, method: str, path: str, status: int, code: str
) -> None:
    response = client.request(method, path)

    assert response.status_code == status
    assert_problem(status, response.json(), code)


def test_unknown_fields_are_rejected_without_echoing_input(client: TestClient) -> None:
    response = client.post("/test/body", json={"name": "Asha", "phone": "+91 98765 43210"})

    assert response.status_code == 422
    body = response.json()
    assert_problem(422, body, "invalid_request")
    assert body["errors"] == [
        {
            "loc": ["body", "phone"],
            "msg": "Extra inputs are not permitted",
            "type": "extra_forbidden",
        }
    ]
    assert "98765" not in response.text


def test_a_valid_body_is_accepted(client: TestClient) -> None:
    assert client.post("/test/body", json={"name": "Asha"}).json() == {"name": "Asha"}


def test_unexpected_errors_are_logged_but_not_leaked(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        response = client.get("/test/boom")

    assert response.status_code == 500
    assert_problem(500, response.json(), "internal")
    assert "secret internal detail" not in response.text
    assert "secret internal detail" in caplog.text


def test_healthz_is_always_ok(client: TestClient) -> None:
    response = client.get("/healthz")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_readyz_is_not_ready_without_a_database(client: TestClient) -> None:
    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["code"] == "not_ready"
