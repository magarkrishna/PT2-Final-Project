import os
import re
import subprocess
import tempfile
from pathlib import Path

import joblib
import librosa
import numpy as np
import torch
from faster_whisper import WhisperModel
from transformers import AutoFeatureExtractor, AutoModel

_WHISPER_MODEL = None
_WHISPER_TRIED = False

ML_ROOT = Path(__file__).resolve().parents[1]
_EMOTION_MODEL_ID = "facebook/wav2vec2-base"
_EMOTION_ARTIFACT = ML_ROOT / "trained" / "audio_classifier.joblib"
_HF_CACHE = Path(os.environ.get("HF_HOME", ML_ROOT / "cache" / "huggingface"))
_DEFAULT_WEIGHTS = {
    "angry": 0.6,
    "disgust": 0.2,
    "fearful": 0.3,
    "happy": 1.0,
    "neutral": 0.5,
    "sad": 0.1,
    "surprised": 0.9,
}
_EMOTION_BUNDLE = None
_EMOTION_EXTRACTOR = None
_EMOTION_MODEL = None
_EMOTION_TRIED = False

# Voice-activity gate: a frame is voiced only if its RMS level (dBFS) clears
# an absolute floor and sits above the recording's own noise floor. This
# replaces librosa.effects.split(top_db=30), whose threshold is relative to
# the loudest sample in the file, so constant room tone (or even digital
# silence) was classified as 100% speech.
_VAD_FRAME_LENGTH = 512
_VAD_HOP_LENGTH = 256
_VAD_DB_FLOOR = -50.0
_VAD_DB_CEILING = -25.0
_VAD_NOISE_MARGIN_DB = 12.0
_VAD_MERGE_GAP_SEC = 0.2
_VAD_MIN_INTERVAL_SEC = 0.05
_NO_SPEECH_MIN_VOICED_SEC = 0.5
_NO_SPEECH_MAX_SPEECH_RATIO = 0.05
# Fail-closed speech evidence: loud non-speech (clapping, footsteps, chair
# noise) can exceed every energy/activity threshold, so the transcript is
# the arbiter -- no credible words means no speech, at any volume. Whisper
# segments Whisper itself believes are not speech (no_speech_prob above
# this) are discarded as hallucinations before words are counted. Real
# speech segments measure ~0.02-0.11 on the TTS fixture.
_WHISPER_MAX_NO_SPEECH_PROB = 0.6


def init_whisper_model() -> None:
    global _WHISPER_MODEL, _WHISPER_TRIED
    if _WHISPER_TRIED:
        return
    _WHISPER_TRIED = True
    try:
        _WHISPER_MODEL = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    except Exception:
        _WHISPER_MODEL = None


def _get_whisper_model():
    if not _WHISPER_TRIED:
        init_whisper_model()
    return _WHISPER_MODEL


def init_emotion_model() -> None:
    """Load wav2vec2 + trained classifier once, only if the artifact exists."""
    global _EMOTION_BUNDLE, _EMOTION_EXTRACTOR, _EMOTION_MODEL, _EMOTION_TRIED
    if _EMOTION_TRIED:
        return
    _EMOTION_TRIED = True
    if not _EMOTION_ARTIFACT.exists():
        return
    try:
        _EMOTION_BUNDLE = joblib.load(_EMOTION_ARTIFACT)
        _EMOTION_EXTRACTOR = AutoFeatureExtractor.from_pretrained(
            _EMOTION_MODEL_ID, cache_dir=str(_HF_CACHE)
        )
        _EMOTION_MODEL = AutoModel.from_pretrained(
            _EMOTION_MODEL_ID, cache_dir=str(_HF_CACHE)
        ).eval()
    except Exception:
        _EMOTION_BUNDLE = None
        _EMOTION_EXTRACTOR = None
        _EMOTION_MODEL = None


def predict_vocal_confidence(y: np.ndarray, sr: int) -> tuple[float, str] | None:
    """Return (vocal_confidence, model_version) from the trained model, or None."""
    if not _EMOTION_TRIED:
        init_emotion_model()
    if _EMOTION_BUNDLE is None or _EMOTION_MODEL is None or _EMOTION_EXTRACTOR is None:
        return None
    try:
        # The emotion classifier has no silence class, so only feed it chunks
        # that actually contain voiced audio; silent chunks would otherwise
        # be classified as a (weighted-high) emotion.
        intervals = _voiced_intervals(y, sr)
        if not intervals:
            return None
        chunk_len = 3 * sr
        chunks = []
        for start in range(0, len(y), chunk_len):
            chunk = y[start:start + chunk_len]
            if len(chunk) < sr:
                continue
            voiced = _overlap_samples(intervals, start, start + len(chunk))
            if voiced >= 0.5 * sr:
                chunks.append(chunk)
        if not chunks:
            return None

        inputs = _EMOTION_EXTRACTOR(
            chunks, sampling_rate=sr, return_tensors="pt", padding=True
        )
        lengths = _EMOTION_MODEL._get_feat_extract_output_lengths(
            torch.tensor([len(c) for c in chunks])
        )
        with torch.no_grad():
            hidden = _EMOTION_MODEL(**inputs).last_hidden_state
        embeddings = np.stack(
            [hidden[i, : int(length)].mean(dim=0).cpu().numpy()
             for i, length in enumerate(lengths)]
        ).astype(np.float32)

        probabilities = _EMOTION_BUNDLE["model"].predict_proba(embeddings)
        classes = _EMOTION_BUNDLE["classes"]
        weights = _EMOTION_BUNDLE.get("weights", _DEFAULT_WEIGHTS)
        mean_probabilities = probabilities.mean(axis=0)
        vocal = sum(
            float(prob) * float(weights.get(cls, 0.5))
            for cls, prob in zip(classes, mean_probabilities)
        )
        return float(min(1.0, max(0.0, vocal))), "model-a-v1"
    except Exception:
        return None


def _convert_to_wav(input_path: Path, wav_path: Path) -> None:
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", str(input_path),
             "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
            capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Audio conversion timed out.") from exc
    if result.returncode != 0:
        raise ValueError(
            f"ffmpeg could not read the uploaded file: {result.stderr[-500:]}"
        )


def load_audio(input_path: Path) -> tuple[np.ndarray, int, float]:
    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "audio.wav"
        _convert_to_wav(input_path, wav_path)
        y, sr = librosa.load(str(wav_path), sr=16000, mono=True)
    duration = len(y) / sr if sr else 0.0
    return y, sr, duration


def _voiced_intervals(y: np.ndarray, sr: int) -> list[tuple[int, int]]:
    """Sample ranges whose frame RMS clears the absolute/adaptive VAD gate.

    The threshold is the recording's 10th-percentile frame level + 12 dB,
    clipped to [-50, -25] dBFS: constant room tone sits at its own noise
    floor and never clears it, while real speech (with pauses and quiet
    syllables dragging the percentile down) does.
    """
    if len(y) == 0 or sr <= 0:
        return []
    rms = librosa.feature.rms(
        y=y, frame_length=_VAD_FRAME_LENGTH, hop_length=_VAD_HOP_LENGTH
    )[0]
    if len(rms) == 0:
        return []
    db = 20 * np.log10(rms + 1e-12)
    if float(np.max(db)) <= _VAD_DB_FLOOR:
        return []
    threshold = float(
        np.clip(np.percentile(db, 10) + _VAD_NOISE_MARGIN_DB, _VAD_DB_FLOOR, _VAD_DB_CEILING)
    )

    intervals: list[tuple[int, int]] = []
    start: int | None = None
    for i, voiced in enumerate(db > threshold):
        if voiced and start is None:
            start = i * _VAD_HOP_LENGTH
        if start is not None and (not voiced or i == len(db) - 1):
            end = i * _VAD_HOP_LENGTH + _VAD_FRAME_LENGTH if voiced else i * _VAD_HOP_LENGTH
            intervals.append((start, min(end, len(y))))
            start = None

    merged: list[tuple[int, int]] = []
    for a, b in intervals:
        if merged and a - merged[-1][1] < _VAD_MERGE_GAP_SEC * sr:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [(a, b) for a, b in merged if b - a >= _VAD_MIN_INTERVAL_SEC * sr]


def _overlap_samples(intervals: list[tuple[int, int]], start: int, end: int) -> int:
    return sum(max(0, min(b, end) - max(a, start)) for a, b in intervals)


def speech_pause_features(
    y: np.ndarray, sr: int, duration: float, intervals: list[tuple[int, int]] | None = None
) -> dict:
    if duration <= 0 or len(y) == 0:
        return {
            "speech_ratio": 0.0,
            "pause_count_per_min": 0.0,
            "mean_pause_sec": 0.0,
            "max_pause_sec": 0.0,
        }

    if intervals is None:
        intervals = _voiced_intervals(y, sr)
    speech_seconds = float(sum(int(end) - int(start) for start, end in intervals) / sr)
    speech_ratio = min(1.0, speech_seconds / duration)

    pauses = []
    for prev, curr in zip(intervals, intervals[1:]):
        gap = (int(curr[0]) - int(prev[1])) / sr
        if gap >= 0.4:
            pauses.append(gap)

    return {
        "speech_ratio": float(speech_ratio),
        "pause_count_per_min": float(len(pauses) / (duration / 60)),
        "mean_pause_sec": float(np.mean(pauses)) if pauses else 0.0,
        "max_pause_sec": float(np.max(pauses)) if pauses else 0.0,
    }


def loudness_pitch_features(
    y: np.ndarray, sr: int, intervals: list[tuple[int, int]] | None = None
) -> dict:
    if len(y) == 0:
        return {"energy_std": 0.0, "pitch_std": 0.0}

    if intervals is None:
        intervals = _voiced_intervals(y, sr)
    if not intervals:
        return {"energy_std": 0.0, "pitch_std": 0.0}

    # Loudness variation (dB) over voiced frames only.
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0]
    centers = np.minimum(np.arange(len(rms)) * 512 + 1024, len(y) - 1)
    voiced_samples = np.zeros(len(y), dtype=bool)
    for start, end in intervals:
        voiced_samples[int(start):int(end)] = True
    voiced_rms = rms[voiced_samples[centers]]
    if len(voiced_rms) > 1:
        db = 20 * np.log10(voiced_rms + 1e-8)
        energy_std = float(np.std(db))
    else:
        energy_std = 0.0

    # Pitch variation (Hz) over voiced frames.
    try:
        f0, voiced_flag, _ = librosa.pyin(y, fmin=60, fmax=400, sr=sr)
    except Exception:
        f0, voiced_flag = None, None
    if f0 is not None and voiced_flag is not None:
        pitch_values = f0[voiced_flag & np.isfinite(f0)]
    else:
        pitch_values = np.array([])
    pitch_std = float(np.std(pitch_values)) if len(pitch_values) > 1 else 0.0

    return {"energy_std": energy_std, "pitch_std": pitch_std}


def _whisper_segments(wav_path: Path) -> list:
    model = _get_whisper_model()
    if model is None:
        return []
    try:
        segments, _info = model.transcribe(str(wav_path))
        return list(segments)
    except Exception:
        return []


def transcribe_wav(wav_path: Path) -> str:
    return "".join(segment.text for segment in _whisper_segments(wav_path)).strip()


def _credible_transcript(segments: list) -> str:
    """Transcript from segments Whisper believes are actually speech.

    Segments with no_speech_prob above the threshold are hallucinations
    over noise/music and their words must not count as speech evidence.
    """
    return "".join(
        segment.text
        for segment in segments
        if getattr(segment, "no_speech_prob", 0.0) <= _WHISPER_MAX_NO_SPEECH_PROB
    ).strip()


_FILLER_PHRASES = [
    ["you", "know"],
    ["sort", "of"],
    ["kind", "of"],
    ["um"],
    ["uh"],
    ["er"],
    ["erm"],
    ["hmm"],
    ["like"],
    ["actually"],
    ["basically"],
]


def text_features(transcript: str, duration: float) -> dict:
    words = re.findall(r"[A-Za-z']+", transcript)
    tokens = [word.lower() for word in words]

    filler_count = 0
    i = 0
    while i < len(tokens):
        matched = False
        for phrase in _FILLER_PHRASES:
            n = len(phrase)
            if tokens[i:i + n] == phrase:
                filler_count += 1
                i += n
                matched = True
                break
        if not matched:
            i += 1

    word_count = len(words)
    wpm = float(word_count / (duration / 60)) if word_count and duration > 0 else None
    filler_rate = float(filler_count / word_count * 100) if word_count else 0.0
    return {"wpm": wpm, "filler_count": filler_count, "filler_rate": filler_rate}


def vocal_confidence_heuristic(energy_std: float, pitch_std: float, speech_ratio: float) -> float:
    score = 0.30
    score += 0.30 * min(1.0, max(0.0, energy_std) / 8)
    score += 0.25 * min(1.0, max(0.0, pitch_std) / 45)
    score += 0.15 * min(1.0, max(0.0, speech_ratio) / 0.75)
    return float(min(1.0, max(0.0, score)))


_PACE_ANCHORS = [(60, 35), (90, 55), (110, 72), (130, 90), (150, 95), (170, 85), (200, 60), (240, 35)]


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return float(min(high, max(low, value)))


def _pace_score(wpm: float | None) -> float:
    if wpm is None:
        return 70.0
    if wpm <= _PACE_ANCHORS[0][0]:
        return float(_PACE_ANCHORS[0][1])
    if wpm >= _PACE_ANCHORS[-1][0]:
        return float(_PACE_ANCHORS[-1][1])
    for (x0, y0), (x1, y1) in zip(_PACE_ANCHORS, _PACE_ANCHORS[1:]):
        if x0 <= wpm <= x1:
            return float(y0 + (wpm - x0) * (y1 - y0) / (x1 - x0))
    return 70.0


def _impact(score: float) -> str:
    if score >= 80:
        return "positive"
    if score >= 60:
        return "neutral"
    return "negative"


def build_scores(audio: dict, model_version: str = "rules-v1") -> dict:
    wpm = audio["wpm"]
    filler_rate = audio["filler_rate"]
    pause_rate = audio["pause_count_per_min"]
    vocal = audio["vocal_confidence"]

    # No-speech recordings score zero across the board instead of the
    # vacuous clarity=100 / pace-floor the formulas would otherwise give.
    # Tier A: (near-)silence. Tier B: no credible transcribed words at ANY
    # volume/activity -- loud non-speech (clapping measured 73% "speech
    # ratio", footsteps, chair noise) must score 0, and the emotion model's
    # guess or the pace-70/clarity-100 defaults must not override that.
    speech_ratio = audio.get("speech_ratio", 1.0)
    word_count = len(re.findall(r"[A-Za-z']+", audio.get("transcript") or ""))
    no_speech = speech_ratio <= _NO_SPEECH_MAX_SPEECH_RATIO or word_count == 0
    if no_speech:
        explanation = [
            {"factor": "Pace", "value": "No transcript", "score": 0.0,
             "impact": "negative", "text": "No speech was detected in the recording."},
            {"factor": "Filler words", "value": f"{audio.get('filler_count', 0)} (0.0 per 100 words)",
             "score": 0.0, "impact": "negative", "text": "No speech was detected in the recording."},
            {"factor": "Pauses", "value": f"{pause_rate:.1f} per minute",
             "score": 0.0, "impact": "negative", "text": "No speech was detected in the recording."},
            {"factor": "Vocal energy", "value": "0.00 out of 1",
             "score": 0.0, "impact": "negative", "text": "No speech was detected in the recording."},
        ]
        return {
            "overall": 0.0,
            "subscores": {"pace": 0.0, "clarity": 0.0, "energy": 0.0},
            "explanation": explanation,
            "tips": [
                "Speak a few sentences so your talk can be assessed.",
                "If you did speak, check your microphone and recording volume.",
            ],
            "model_version": model_version,
        }

    pace = round(_pace_score(wpm), 1)
    clarity = round(_clamp(100 - 8 * filler_rate - 4 * max(0.0, pause_rate - 8)), 1)
    energy = round(100 * vocal, 1)
    overall = round(0.35 * pace + 0.30 * clarity + 0.35 * energy, 1)

    filler_score = round(_clamp(100 - 8 * filler_rate), 1)
    pause_score = round(
        _clamp(100 - 4 * max(0.0, pause_rate - 8) - 15 * max(0.0, 2 - pause_rate)), 1
    )

    if wpm is None:
        pace_value, pace_text = "No transcript", "No speech was detected in the recording."
    elif wpm > 175:
        pace_value, pace_text = f"{wpm:.0f} words/min", "Your pace is quite fast; consider slowing down."
    elif wpm < 110:
        pace_value, pace_text = f"{wpm:.0f} words/min", "Your pace is quite slow; consider speaking a little faster."
    else:
        pace_value, pace_text = f"{wpm:.0f} words/min", "Comfortable pace for a talk."

    if audio["filler_count"] == 0:
        filler_text = "No filler words detected."
    elif filler_rate > 5:
        filler_text = "Filler words are frequent; replace them with a short pause."
    else:
        filler_text = "Filler word use is under control."

    if pause_rate < 2:
        pause_text = "Add short pauses between ideas."
    elif pause_rate > 8:
        pause_text = "Pauses are very frequent; check that they are intentional."
    else:
        pause_text = "Pauses are well distributed."

    if vocal < 0.5:
        vocal_text = "Vary your volume and emphasis to sound more energetic."
    else:
        vocal_text = "Good vocal energy."

    explanation = [
        {"factor": "Pace", "value": pace_value, "score": pace, "impact": _impact(pace), "text": pace_text},
        {"factor": "Filler words", "value": f"{audio['filler_count']} ({filler_rate:.1f} per 100 words)",
         "score": filler_score, "impact": _impact(filler_score), "text": filler_text},
        {"factor": "Pauses", "value": f"{pause_rate:.1f} per minute",
         "score": pause_score, "impact": _impact(pause_score), "text": pause_text},
        {"factor": "Vocal energy", "value": f"{vocal:.2f} out of 1",
         "score": energy, "impact": _impact(energy), "text": vocal_text},
    ]

    tips = []
    if wpm is None:
        tips.append("Speak a few sentences so your talk can be assessed.")
    if wpm is not None and wpm > 175:
        tips.append("Slow down a little so the audience can follow you.")
    if wpm is not None and wpm < 110:
        tips.append("Pick up the pace a little; aim for a steadier rhythm.")
    if filler_rate > 5:
        tips.append("Replace filler words with a short pause.")
    if pause_rate < 2:
        tips.append("Add short pauses between ideas.")
    if vocal < 0.5:
        tips.append("Vary your volume and emphasis to sound more confident.")
    if not tips:
        tips.append("Good balance of pace and clarity.")
    tips = tips[:5]

    return {
        "overall": overall,
        "subscores": {"pace": pace, "clarity": clarity, "energy": energy},
        "explanation": explanation,
        "tips": tips,
        "model_version": model_version,
    }


def analyze_audio_file(input_path: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "audio.wav"
        _convert_to_wav(input_path, wav_path)
        y, sr = librosa.load(str(wav_path), sr=16000, mono=True)
        duration = len(y) / sr if sr else 0.0
        if duration <= 0 or len(y) == 0:
            raise ValueError("The uploaded file does not contain readable audio.")

        audio: dict = {}
        intervals = _voiced_intervals(y, sr)
        audio.update(speech_pause_features(y, sr, duration, intervals=intervals))
        voiced_seconds = sum(b - a for a, b in intervals) / sr if sr else 0.0
        no_speech = (
            voiced_seconds < _NO_SPEECH_MIN_VOICED_SEC
            or audio["speech_ratio"] < _NO_SPEECH_MAX_SPEECH_RATIO
        )
        if no_speech:
            # Skip Whisper and the emotion model: both hallucinate/classify
            # confidently on silence. build_scores() zeroes every subscore.
            audio.update({"energy_std": 0.0, "pitch_std": 0.0, "transcript": ""})
            audio.update(text_features("", duration))
            audio["vocal_confidence"] = 0.0
            model_version = "rules-v1"
        else:
            audio.update(loudness_pitch_features(y, sr, intervals=intervals))
            transcript = _credible_transcript(_whisper_segments(wav_path))
            audio["transcript"] = transcript
            audio.update(text_features(transcript, duration))
            if not re.findall(r"[A-Za-z']+", transcript):
                # Tier B (see build_scores): no credible words at any volume
                # or activity level is not speech -- clapping/chair noise
                # passes the VAD easily. Skip the emotion model and zero
                # the audio fields so the reported key numbers match the
                # zeroed scores.
                audio.update({"energy_std": 0.0, "pitch_std": 0.0, "vocal_confidence": 0.0})
                model_version = "rules-v1"
            else:
                model_prediction = predict_vocal_confidence(y, sr)
                if model_prediction is not None:
                    audio["vocal_confidence"], model_version = model_prediction
                else:
                    audio["vocal_confidence"] = vocal_confidence_heuristic(
                        audio["energy_std"], audio["pitch_std"], audio["speech_ratio"]
                    )
                    model_version = "rules-v1"

    scores = build_scores(audio, model_version=model_version)
    return {"duration": float(duration), "audio": audio, "scores": scores}


def analyze_upload(data: bytes, filename: str) -> dict:
    suffix = Path(filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix or ""):
        suffix = ".bin"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(data)
        input_path = Path(tmp.name)
    try:
        return analyze_audio_file(input_path)
    finally:
        input_path.unlink(missing_ok=True)
