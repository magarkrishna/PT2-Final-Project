# SpeakerScore ML Service

FastAPI service that analyses one uploaded recording and returns the
contract JSON (`duration`, `audio`, `scores`) for the Django backend.
Implements `SpeakerScore-Contract.docx` / `Emmanuel-ML-Brief.docx`,
including the trained vocal-confidence model (`model-a-v1`).

## Folder structure

```text
ml/
├── app/
│   ├── __init__.py
│   ├── main.py            FastAPI app: schemas, /health, /analyze,
│   │                      error handler, lifespan (model loading)
│   └── analyzer.py        Inference pipeline: extraction, features,
│                          Whisper, vocal model, scoring rules
├── trained/
│   ├── audio_classifier.joblib   Trained scaler+MLP head (+ classes/weights)
│   └── model_metadata.json       Model card: embedding model, split, weights, metrics
├── results/
│   ├── metrics.json              Accuracy/UAR/macro-F1, per-class report, split counts
│   ├── confusion_matrix.png
│   ├── learning_curve.png        MLP training loss per epoch
│   ├── evaluation_metrics.png    Validation selection + test comparison charts
│   └── per_class_metrics.png
├── tests/
│   └── test_api.py               Health, error cases, TTS-clip end-to-end (5 tests)
├── .gitignore             Ignores local-only data/, cache/, .venv/ and media files
├── README.md              This file
├── requirements.txt       Runtime + training dependencies (Python 3.11)
└── train_audio.py         Offline training/evaluation script (not used at runtime)
```

## Run locally

Requirements: Python 3.11, `ffmpeg` on PATH.

```powershell
cd ml
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 5000
```

Endpoints (no auth):

- `GET /health` → `{"status": "ok"}`
- `POST /analyze` — multipart field `file` → 200 contract JSON.
  Missing file → 422 `{"detail": "Missing or empty file."}`;
  empty file → 400; unreadable/corrupt media → 422 (ffmpeg message).

Smoke test:

```powershell
curl.exe -F "file=@tests/fixtures/clip01_tts.mp3" http://localhost:5000/analyze
python -m pytest tests -q
```

The TTS fixture is gitignored (media); the analyze test skips if absent.
On first startup, the service loads faster-whisper `tiny.en` (~75 MB)
and wav2vec2-base (~360 MB) from the Hugging Face cache — pre-download
both in Docker (see DevOps note below). Measured locally on CPU with
warm caches: startup ~30 s, a 47.5 s clip analyses in ~25 s
(target: well under 90 s in Docker).

## Pipeline (`app/analyzer.py`)

```text
POST /analyze (multipart "file")
  │
  ▼
save temp upload (suffix kept) ──► ffmpeg ──► 16 kHz mono WAV ──► librosa.load
  │                                                              y, sr, duration
  ├─► speech/pauses   RMS VAD gate (dBFS floor + noise floor)  → speech_ratio, pause_*
  ├─► loudness/pitch  RMS→dB (voiced frames)                  → energy_std
  │                   librosa.pyin 60–400 Hz (voiced frames)  → pitch_std
  ├─► transcript      faster-whisper tiny.en (WAV)            → transcript
  │                   tokenise + filler scan                  → wpm, filler_count/rate
  └─► vocal model     wav2vec2 embeddings per 3 s chunk       → class probabilities
                      (trained MLP head; heuristic fallback)  → vocal_confidence
  │
  ▼
build_scores: pace (anchors) · clarity (filler/pause rules) · energy = 100 × vocal_confidence
  → overall = 0.35·pace + 0.30·clarity + 0.35·energy
  → 4 explanations + 1–5 tips + model_version
  │
  ▼
AnalyzeResponse JSON  {duration, audio{...}, scores{...}}  → backend
```

1. Upload saved to a temp file (suffix kept), ffmpeg converts to
   16 kHz mono WAV, loaded with librosa; `duration = samples / 16000`.
2. Voice-activity gate (`_voiced_intervals`): 32 ms frame RMS in dBFS,
   voiced only above `max(-50, p10 + 12)` dBFS (ceiling −25) — an absolute
   floor plus the recording's own noise floor, so constant room tone and
   digital silence yield no voiced intervals (the previous
   `librosa.effects.split(top_db=30)` was relative to the file's peak and
   classified silence as 100% speech). `speech_ratio` is voiced time /
   duration; pauses are gaps ≥ 0.4 s between voiced intervals.
   Recordings with < 0.5 s voiced or < 5% speech ratio take a no-speech
   path: Whisper and the emotion model are skipped and every subscore
   is returned as 0 with a "no speech detected" explanation (HTTP 200).
   The same zeroing applies to loud non-speech sound (clapping, footsteps,
   chair noise) that passes the VAD — at any volume or speech ratio — when
   it yields no credible transcribed words. Volume/activity/pitch/emotion
   are properties of *sound*, not proof of *speech*, and the emotion model
   (no silence/no-speech class) is skipped too. Fail-closed: speech must be
   proven by words before any subscore is awarded.
3. Loudness: RMS → dB over voiced frames → `energy_std`.
   Pitch: `librosa.pyin` 60–400 Hz → `pitch_std` over voiced frames.
4. Transcript: faster-whisper `tiny.en` (CPU int8, loaded once at
   startup; failure → empty transcript, pipeline continues). Segments
   whose `no_speech_prob` exceeds 0.6 are discarded as hallucinations
   before words are counted (real speech measures ~0.02–0.11).
   Words = letter/apostrophe sequences; `wpm`,
   `filler_count`/`filler_rate` from the brief's filler list.
5. `vocal_confidence`: trained model if `trained/audio_classifier.joblib`
   loads — wav2vec2 embeddings over 3-second chunks, averaged class
   probabilities mapped by the brief's emotion weights
   (`model_version: "model-a-v1"`). Only chunks containing ≥ 0.5 s of
   voiced audio are fed to the model (it has no silence class and scored
   pure silence as 0.85 before this gate). If the artifact/model is
   missing or fails to load, the brief's heuristic formula is used
   instead (`"rules-v1"`), capped 0–1.
6. Scores (brief formulas): pace by anchor interpolation,
   clarity from filler/pause rates,
   energy = 100 × vocal_confidence,
   overall = 0.35·pace + 0.30·clarity + 0.35·energy — except on the
   no-speech path (step 2), where all subscores and overall are 0.
   Four explanation items and 1–5 tips are generated by rule.

## Team model: vocal confidence (`model-a-v1`, trained)

### Model architecture

```text
TRAINING (train_audio.py, offline):
  RAVDESS clip (16 kHz mono waveform)
    → Wav2Vec2FeatureExtractor (per-clip zero-mean / unit-variance normalisation)
    → facebook/wav2vec2-base                    [FROZEN — pretrained on LibriSpeech,
                                                 weights never updated]
         conv feature encoder → Transformer encoder → last_hidden_state (T × 768)
    → mean-pool over time                       → one 768-d embedding per clip
    → StandardScaler (fit on train actors)
    → MLPClassifier(hidden=128, Adam lr=0.001)  [TRAINED — selected on validation]
    → softmax probabilities over 7 classes

INFERENCE (analyzer.predict_vocal_confidence):
  recording y (16 kHz) → split into 3-second chunks (48,000 samples)
    → same frozen encoder + mean-pool + scaler + MLP per chunk
    → average class probabilities over chunks
    → vocal_confidence = Σ p(class) × weight(class)
         happy 1.0 · surprised 0.9 · angry 0.6 · neutral 0.5
         fearful 0.3 · disgust 0.2 · sad 0.1
    → energy subscore = 100 × vocal_confidence
  (artifact missing/unloadable → heuristic formula, "rules-v1")
```

- **Dataset:** RAVDESS speech (`data/ravdess/`, gitignored; Zenodo
  1188976, `Audio_Speech_Actors_01-24.zip`, 1,440 clips).
  Calm (emotion code 02) is merged into neutral → 7 classes matching
  the brief's weights.
- **Split (speaker-independent):** actors 1–16 train (960 clips),
  17–20 validation (240), 21–24 test (240). No actor appears in two sets.
- **Method:** frozen `facebook/wav2vec2-base` embeddings (mean-pooled
  last hidden state, 768-d) + classifier head. Candidates
  (logistic regression C∈{0.1,1,10}, MLP-128) were selected on
  validation macro-F1; **MLP-128 won**.
- **Held-out test results** (`results/metrics.json`,
  `results/confusion_matrix.png`): accuracy **0.583**, UAR **0.577**,
  macro-F1 **0.573** (MFCC+logreg baseline: 0.363 / 0.372 / 0.366).
  Weakest classes: happy (F1 0.43) and disgust (F1 0.47);
  strongest: angry (0.73) and neutral (0.71).
- **Artifacts:** `trained/audio_classifier.joblib` (1.6 MB pipeline +
  classes/weights) and `trained/model_metadata.json`.
- **Plots:** `results/learning_curve.png` (MLP training loss per epoch,
  from the artifact's `loss_curve_`; Adam lr=0.001 constant, 111 epochs,
  loss 2.018 → 0.004), `results/evaluation_metrics.png` (validation
  selection + test comparison vs MFCC baseline),
  `results/per_class_metrics.png`.
- **Reproduce:** `python train_audio.py --ravdess data/ravdess --out trained --results results --cache-dir cache/huggingface`

Notes for DevOps (Krishna): the Docker image needs `ffmpeg`, the
`--extra-index-url` CPU torch index already in `requirements.txt`,
and a pre-populated Hugging Face cache. Exact downloads:

```python
from faster_whisper import WhisperModel
from transformers import AutoFeatureExtractor, AutoModel
WhisperModel("tiny.en", device="cpu", compute_type="int8")  # Systran/faster-whisper-tiny.en
AutoFeatureExtractor.from_pretrained("facebook/wav2vec2-base", cache_dir="/app/cache/huggingface")
AutoModel.from_pretrained("facebook/wav2vec2-base", cache_dir="/app/cache/huggingface")
```

Set `HF_HOME=/app/cache/huggingface` in the ml container so runtime
lookups hit the baked/mounted cache and no network is needed at
startup. Extra pip packages beyond the original pipeline deps are
exactly the new sections of `requirements.txt` (`torch` CPU,
`transformers`, `scikit-learn`, `joblib`, `matplotlib`,
`huggingface-hub`). No `Dockerfile` lives in `ml/` per the brief.

## Known limitations

- `tiny.en` is the fastest Whisper variant; accented/code-switched
  speech will increase word errors (WPM/fillers degrade with it).
- Pause detection depends on the RMS VAD gate; noisy rooms blur
  speech/silence boundaries.
- The trained model is evaluated only on acted RAVDESS emotions;
  spontaneous presentation speech is a different domain (on the TTS
  test clip the model gives 0.521 vs the heuristic's saturated 0.965,
  and one held-out "sad strong" spot-check clip was scored 0.744,
  i.e. misread as a higher-energy emotion).
- Startup loads two models (Whisper + wav2vec2); with warm caches this
  took ~30 s locally — health checks should allow for it.
- Scores are rule-based anchors from the brief, not validated
  against human raters.
