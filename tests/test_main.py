from fastapi.testclient import TestClient

from kshitij.main import create_app


def test_empty_service_serves_openapi_with_no_routes() -> None:
    response = TestClient(create_app()).get("/openapi.json")

    assert response.status_code == 200
    body = response.json()
    assert body["info"]["title"] == "Kshitij API"
    assert body["paths"] == {}
