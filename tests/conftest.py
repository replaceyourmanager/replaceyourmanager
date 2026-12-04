import pytest
import itertools
from flask.testing import FlaskClient


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RYM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def paid_request_ids(monkeypatch, request):
    """Adapt older test clients to the paid-action API contract (request IDs, session, preview).
    Modules that test that contract itself set RAW_CLIENT = True and talk to the API directly."""
    if getattr(request.module, "RAW_CLIENT", False):
        return
    original = FlaskClient.post
    numbers = itertools.count(1)

    def post(self, *args, **kwargs):
        path = args[0] if args else kwargs.get("path", "")
        body = kwargs.get("json")
        if path in ("/api/escalate", "/api/film/short", "/api/film/scene"):
            self.get("/healthz")
        if isinstance(body, dict) and (path in ("/api/escalate", "/api/film/short") or
                                       (path == "/api/film/scene" and body.get("scene", 1) == 1)):
            kwargs["json"] = {"request_id": f"synthetic-test-{next(numbers):016d}", **body}
        if path == "/api/films" and isinstance(body, dict) and body.get("confirm_publication") is True \
                and "preview_token" not in body:
            preview = original(self, "/api/films/preview", json=body)
            if preview.status_code == 200:
                kwargs["json"] = {**body, "preview_token": preview.get_json()["preview_token"]}
        return original(self, *args, **kwargs)

    monkeypatch.setattr(FlaskClient, "post", post)
