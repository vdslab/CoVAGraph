"""The API docs are served in development and hidden in production."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import docs_options


@pytest.mark.parametrize(
    "setting, status", [(None, 200), ("true", 200), ("false", 404)]
)
def test_api_docs_setting_covers_every_docs_page(monkeypatch, setting, status):
    if setting is None:
        monkeypatch.delenv("API_DOCS", raising=False)
    else:
        monkeypatch.setenv("API_DOCS", setting)
    client = TestClient(FastAPI(**docs_options()))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == status, path
