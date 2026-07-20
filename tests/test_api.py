import os

os.environ.setdefault(
    "TRIVIA_APP_SECRET", "import-secret-that-is-at-least-thirty-two-characters"
)

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


SETTINGS = Settings(
    app_secret="test-secret-that-is-at-least-thirty-two-characters",
    state_backend="memory",
    allowed_origins="http://testserver",
    cookie_secure=False,
    frame_count=3,
    frame_interval_ms=80,
)


def test_round_stream_and_single_use_submission():
    with TestClient(create_app(SETTINGS)) as client:
        home = client.get("/")
        assert home.status_code == 200
        created = client.post("/api/rounds", headers={"Origin": "http://testserver"})
        assert created.status_code == 201
        payload = created.json()
        serialized = created.text.lower()
        assert "which planet" not in serialized
        assert "answer_count" not in payload

        with client.websocket_connect(
            f"/ws/rounds/{payload['round_id']}", headers={"Origin": "http://testserver"}
        ) as websocket:
            websocket.send_json({"ticket": payload["websocket_ticket"]})
            metadata = websocket.receive_json()
            assert metadata["type"] == "start"
            assert metadata["frame_count"] == 3
            for _ in range(3):
                assert websocket.receive_bytes()[:4] == b"RIFF"

        headers = {"Origin": "http://testserver", "X-Trivia-Client": "web-v2"}
        invalid = client.post(
            f"/api/rounds/{payload['round_id']}/answer",
            json={"submission_token": payload["submission_token"], "x": 0.5, "y": 0.8},
            headers=headers,
        )
        assert invalid.status_code == 422

        body = {"submission_token": payload["submission_token"], "x": 0.25, "y": 0.46}
        first = client.post(
            f"/api/rounds/{payload['round_id']}/answer", json=body, headers=headers
        )
        assert first.status_code == 200
        assert first.json()["accepted"] is True
        replay = client.post(
            f"/api/rounds/{payload['round_id']}/answer", json=body, headers=headers
        )
        assert replay.status_code == 409


def test_round_creation_rejects_cross_origin_request():
    with TestClient(create_app(SETTINGS)) as client:
        response = client.post(
            "/api/rounds", headers={"Origin": "https://evil.example"}
        )
        assert response.status_code == 403


def test_static_client_has_no_choice_index_or_dom_answer_buttons():
    with TestClient(create_app(SETTINGS)) as client:
        html = client.get("/").text
        script = client.get("/static/app.js").text
        assert "data-choice" not in html
        assert "choice_index" not in html
        assert "choice_index" not in script
        assert "pointerup" in script
        assert (
            "status.textContent = 'Time expired.';\n        start.disabled = false;"
            in script
        )
