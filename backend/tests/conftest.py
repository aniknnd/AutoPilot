import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.config import Settings


@pytest.fixture()
def client(tmp_path):
    cfg = Settings(data_dir=tmp_path)
    app = create_app(cfg)
    with TestClient(app) as c:
        yield c
