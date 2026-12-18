from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

CLIP = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "clip01_tts.mp3"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_missing_file(client):
    r = client.post("/analyze")
    assert r.status_code == 422
    assert r.json() == {"detail": "Missing or empty file."}


def test_empty_file(client):
    r = client.post("/analyze", files={"file": ("empty.mp3", b"", "audio/mpeg")})
    assert r.status_code == 400
    assert r.json()["detail"]


def test_bad_file(client):
    r = client.post("/analyze", files={"file": ("bad.mp4", b"not audio", "video/mp4")})
    assert r.status_code == 422
    assert r.json()["detail"]


@pytest.mark.skipif(not CLIP.exists(), reason="TTS test clip not present (gitignored fixture)")
def test_analyze_tts_clip(client):
    with open(CLIP, "rb") as f:
        r = client.post("/analyze", files={"file": ("clip01_tts.mp3", f, "audio/mpeg")})
    assert r.status_code == 200
    body = r.json()

    assert body["duration"] == pytest.approx(47.544, abs=0.5)
    audio = body["audio"]
    for key in ["transcript", "wpm", "filler_count", "filler_rate", "pause_count_per_min",
                "mean_pause_sec", "max_pause_sec", "speech_ratio", "pitch_std",
                "energy_std", "vocal_confidence"]:
        assert key in audio
    assert len(audio["transcript"].split()) == 105
    assert audio["filler_count"] == 0
    assert audio["wpm"] == pytest.approx(132.5, abs=2.0)

    scores = body["scores"]
    assert set(scores["subscores"]) == {"pace", "clarity", "energy"}
    assert len(scores["explanation"]) == 4
    assert 1 <= len(scores["tips"]) <= 5
    assert scores["model_version"] in {"model-a-v1", "rules-v1"}
