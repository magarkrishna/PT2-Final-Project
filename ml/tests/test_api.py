import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import analyzer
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


def _write_wav(path: Path, samples: np.ndarray, sr: int = 16000) -> None:
    pcm = np.clip(samples, -1.0, 1.0)
    pcm16 = (pcm * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())


def test_voiced_intervals_silence_and_room_tone():
    sr = 16000
    rng = np.random.default_rng(0)
    assert analyzer._voiced_intervals(np.zeros(sr * 5), sr) == []
    # Constant room tone at -50/-40 dBFS must not read as speech (the old
    # librosa.effects.split(top_db=30) returned the whole file).
    for dbfs in (-50, -40):
        noise = rng.normal(0, 10 ** (dbfs / 20), sr * 5)
        feats = analyzer.speech_pause_features(noise, sr, 5.0)
        assert feats["speech_ratio"] == 0.0
        assert analyzer.predict_vocal_confidence(noise, sr) is None


def test_voiced_intervals_speech_like_bursts():
    sr = 16000
    t = np.arange(sr * 4) / sr
    env = ((t % 0.75) < 0.5).astype(float)
    y = 0.02 * env * np.sin(2 * np.pi * 220 * t)  # quiet, ~-37 dBFS bursts
    feats = analyzer.speech_pause_features(y, sr, 4.0)
    assert feats["speech_ratio"] > 0.3


def test_build_scores_no_speech_zeroed():
    audio = {
        "speech_ratio": 0.0, "wpm": None, "filler_rate": 0.0,
        "pause_count_per_min": 0.0, "vocal_confidence": 0.0,
        "filler_count": 0, "transcript": "",
    }
    scores = analyzer.build_scores(audio)
    assert scores["overall"] == 0.0
    assert scores["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}
    assert any("assessed" in tip for tip in scores["tips"])


def test_build_scores_noisy_no_speech_zeroed():
    # Roommate-walking case: bursts pass the VAD (ratio 9.2%) and the emotion
    # model guesses 0.26, but no words were transcribed -> direct zero.
    audio = {
        "speech_ratio": 0.092, "wpm": None, "filler_rate": 0.0,
        "pause_count_per_min": 6.3, "vocal_confidence": 0.26,
        "filler_count": 0, "transcript": "",
    }
    scores = analyzer.build_scores(audio)
    assert scores["overall"] == 0.0
    assert scores["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}
    assert any("assessed" in tip for tip in scores["tips"])


def test_build_scores_clapping_no_speech_zeroed():
    # Clapping/chair/walking case: loud, high-activity (73.2%), pitch-rich
    # noise with a 0.776 emotion guess, but zero words -> direct zero at
    # ANY activity level (no ratio guard on the transcript rule).
    audio = {
        "speech_ratio": 0.732, "wpm": None, "filler_rate": 0.0,
        "pause_count_per_min": 7.6, "vocal_confidence": 0.776,
        "filler_count": 0, "transcript": "",
    }
    scores = analyzer.build_scores(audio)
    assert scores["overall"] == 0.0
    assert scores["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}


def test_credible_transcript_drops_high_no_speech_segments():
    from types import SimpleNamespace

    segments = [
        SimpleNamespace(text=" hallucinated words", no_speech_prob=0.92),
        SimpleNamespace(text=" real speech here", no_speech_prob=0.05),
        SimpleNamespace(text=" more speech", no_speech_prob=0.6),
    ]
    assert analyzer._credible_transcript(segments) == "real speech here more speech"


def test_analyze_silence_scores_zero(client, tmp_path):
    path = tmp_path / "silence.wav"
    _write_wav(path, np.zeros(16000 * 5))
    with open(path, "rb") as f:
        r = client.post("/analyze", files={"file": ("silence.wav", f, "audio/wav")})
    assert r.status_code == 200
    body = r.json()
    assert body["audio"]["speech_ratio"] == 0.0
    assert body["audio"]["wpm"] is None
    assert body["audio"]["transcript"] == ""
    assert body["audio"]["vocal_confidence"] == 0.0
    assert body["audio"]["pitch_std"] == 0.0
    assert body["audio"]["energy_std"] == 0.0
    assert body["scores"]["overall"] == 0.0
    assert body["scores"]["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}


def test_analyze_room_tone_scores_zero(client, tmp_path):
    rng = np.random.default_rng(1)
    path = tmp_path / "room_tone.wav"
    _write_wav(path, rng.normal(0, 10 ** (-50 / 20), 16000 * 8))
    with open(path, "rb") as f:
        r = client.post("/analyze", files={"file": ("room_tone.wav", f, "audio/wav")})
    assert r.status_code == 200
    body = r.json()
    assert body["audio"]["speech_ratio"] == 0.0
    assert body["scores"]["overall"] == 0.0


FIXTURES = Path(__file__).resolve().parent / "fixtures"
SILENCE_FIXTURE = FIXTURES / "silence.m4a"
NOISE_ONLY_FIXTURE = FIXTURES / "noise_only_no_speech.m4a"


@pytest.mark.skipif(not SILENCE_FIXTURE.exists(), reason="silence fixture not present")
def test_analyze_silence_fixture_scores_zero(client):
    with open(SILENCE_FIXTURE, "rb") as f:
        r = client.post("/analyze", files={"file": ("silence.m4a", f, "audio/mp4")})
    assert r.status_code == 200
    body = r.json()
    assert body["audio"]["transcript"] == ""
    assert body["audio"]["wpm"] is None
    assert body["audio"]["vocal_confidence"] == 0.0
    assert body["scores"]["overall"] == 0.0
    assert body["scores"]["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}


@pytest.mark.skipif(not NOISE_ONLY_FIXTURE.exists(), reason="noise-only fixture not present")
def test_analyze_noise_only_fixture_scores_zero(client):
    # Loud continuous non-speech (passes the VAD easily) with no words must
    # score a flat 0 -- volume/activity must not earn pace/clarity/energy.
    with open(NOISE_ONLY_FIXTURE, "rb") as f:
        r = client.post("/analyze", files={"file": ("noise_only_no_speech.m4a", f, "audio/mp4")})
    assert r.status_code == 200
    body = r.json()
    assert body["audio"]["transcript"].split() == []
    assert body["audio"]["wpm"] is None
    assert body["audio"]["pitch_std"] == 0.0
    assert body["audio"]["energy_std"] == 0.0
    assert body["audio"]["vocal_confidence"] == 0.0
    assert body["scores"]["overall"] == 0.0
    assert body["scores"]["subscores"] == {"pace": 0.0, "clarity": 0.0, "energy": 0.0}
    assert any("assessed" in tip for tip in body["scores"]["tips"])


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
