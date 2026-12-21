# SpeakerScore — Simple Contract

This is the shared interface agreement. It fixes only the names and shapes that one module
needs from another. Anything not written here is the owner's own choice. If a path,
field name, port or header must change, tell the group first so all four modules change
together.

---

## 1. Services, folders, ports

| Service (Compose name) | Folder | Host port | What runs |
|---|---|---|---|
| `frontend` | `frontend/` | 3000 | nginx serving static pages; proxies `/api/` to `http://backend:8000` |
| `backend` | `backend/` | 8000 | Django 5 + DRF, project name `speakerscore` |
| `ml-service` | `ml/` | 5000 | FastAPI, `ml/app/main.py` exposes `app` |
| `db` | — | 5432 | `postgres:16-alpine`, user `app_user`, password `change_me`, database `app_db`, volume `postgres_data` |

Addresses and environment:

- Backend reads `DATABASE_URL`:
  `postgresql://app_user:change_me@db:5432/app_db` in Docker. When unset for local tests,
  SQLite may be used.
- Backend reads `ML_SERVICE_URL`: `http://ml-service:5000` in Docker; default
  `http://localhost:5000` when unset for local tests.
- Backend also accepts `DJANGO_SECRET_KEY` and `DJANGO_DEBUG` (defaults are fine).
- Backend reads `MEDIA_ROOT` for stored recordings: `/app/media` in Docker (mounted from the
  named volume `media_data`); local default `backend/media/`.
- Backend startup: `python manage.py migrate --noinput` then
  `gunicorn speakerscore.wsgi:application --bind 0.0.0.0:8000`.
- ML startup: `uvicorn app.main:app --host 0.0.0.0 --port 5000`.
- Frontend API base: `window.API_BASE || ""`; requests go to
  `${window.API_BASE || ""}/api/...`. In Docker it is empty because nginx proxies `/api/`
  on the same origin. For local testing set it to `http://localhost:8000`.
- Uploaded recordings are stored by the backend under `MEDIA_ROOT` (Docker: `/app/media`,
  named volume `media_data` mounted on `backend`). They are never served directly by nginx
  and there is no `/media/` route; a recording is only read back through the protected
  endpoint `GET /api/sessions/<id>/media`.
- Volumes: `postgres_data` (PostgreSQL data) and `media_data` (stored recordings).
  `docker compose down` keeps both; `docker compose down -v` deletes both.

Health endpoints (public, no login): backend `GET /api/health` → `{"status":"ok"}`;
ML `GET /health` → `{"status":"ok"}`.

---

## 2. Authentication

Simple Django REST Framework token authentication.

- After register/login the frontend stores `token` and `user` in `localStorage`.
- Every protected request sends the header `Authorization: Token <token>`.
- Token does not expire.
- A protected endpoint only reads/writes rows owned by the logged-in user.

### `POST /api/auth/register` — public

Request JSON: `{ "name": "...", "email": "...", "password": "..." }`

- `201 Created`: `{ "token": "...", "user": { "id": 1, "name": "...", "email": "..." } }`
- Missing field, invalid email or password under 6 characters → `400`.
- Email already exists → `400`.

### `POST /api/auth/login` — public

Request JSON: `{ "email": "...", "password": "..." }`

- `200 OK`: same shape as register (`token` + `user`).
- Wrong email or password → `401`.

All error responses (any endpoint) are JSON: `{ "detail": "readable message" }`.

---

## 3. Backend API

Base path: `/api`. Protected endpoints need `Authorization: Token <token>`.

| Method | Path | Auth | Returns |
|---|---|---|---|
| GET | `/api/health` | no | `{"status":"ok"}` |
| POST | `/api/auth/register` | no | `{token, user}` |
| POST | `/api/auth/login` | no | `{token, user}` |
| POST | `/api/sessions` | yes | Session detail (201) |
| GET | `/api/sessions` | yes | list of `{id, status, overall_score, created_at}` |
| GET | `/api/sessions/<id>` | yes | Session detail |
| GET | `/api/sessions/<id>/media` | yes | stored recording bytes (binary, not JSON) |
| GET | `/api/dashboard/stats` | yes | totals and averages |

### `POST /api/sessions` — protected

- Request: `multipart/form-data` with the recording in field **`video`**. Maximum 200 MB.
  The field accepts a camera recording (`video/webm`, `video/mp4`) or any browser-uploaded
  audio/video file (`mp3`, `wav`, `m4a`, `mp4`, `mov`, `webm` audio or video). Recordings
  longer than 60 s are accepted too; analysis just takes longer.
- Missing or empty file → `400`.
- **Recording storage (new):** the uploaded bytes are saved first to `MEDIA_ROOT` (Docker:
  `/app/media`, volume `media_data`) with a safe unique filename that keeps the original
  extension (sanitised; unknown suffix → `.webm`). The file is stored **before** the ML call
  and is **kept on `done` and `failed` sessions alike** — it is never deleted when analysis
  fails. Only the session owner can read it back, through `GET /api/sessions/<id>/media`.
- Backend creates a `Session` for the logged-in user, sends the saved bytes to
  `{ML_SERVICE_URL}/analyze` as `multipart/form-data` field **`file`** with timeout 300 s,
  stores the returned data, and returns `201` with Session detail.
- If the ML service fails or times out, return `201` with `status: "failed"` and the
  fields shown in section 5 — the recording is still stored and its `media_url` is set.

### `GET /api/sessions` — protected

Newest first, logged-in user's sessions only:

```json
[ { "id": 7, "status": "done", "overall_score": 78.4, "created_at": "2026-12-18T10:15:00Z" } ]
```

### `GET /api/sessions/<id>` — protected

Returns one Session detail. Another user's session or an unknown id → `404`.

### `GET /api/sessions/<id>/media` — protected

Returns the recording stored for the session as raw bytes (not JSON).

- `200 OK`: the stored file with `Content-Type` from the stored file (for example
  `video/webm`, `audio/mpeg`, `audio/wav`) and
  `Content-Disposition: inline; filename="<stored filename>"`.
- Unknown id or another user's session → `404 {"detail": "..."}`.
- The session exists but has no stored file (for example sessions created before
  recordings were kept) → `404 {"detail": "..."}`.
- No or invalid token → `401 {"detail": "..."}` (same as every protected endpoint).
- The route is never public: the frontend fetches it with `Authorization: Token <token>`
  (for example as a blob) and plays the result; there is no `/media/` route in nginx.

### `GET /api/dashboard/stats` — protected

```json
{
  "total_sessions": 3,
  "average_score": 75.2,
  "best_score": 82.1,
  "subscore_averages": { "pace": 81.0, "clarity": 70.5, "energy": 74.0 }
}
```

- `total_sessions`: count of all the logged-in user's sessions.
- `average_score`, `best_score`: over that user's `done` sessions; `null` if none.
- `subscore_averages`: mean of each subscore over `done` sessions; `{}` if none; otherwise
  keys `pace`, `clarity`, `energy`.

---

## 4. Session detail (shared shape)

Returned by `POST /api/sessions` and `GET /api/sessions/<id>`.

```json
{
  "id": 7,
  "status": "done",
  "created_at": "2026-12-18T10:15:00Z",
  "duration": 58.4,
  "overall_score": 78.4,
  "subscores": { "pace": 86.0, "clarity": 74.2, "energy": 81.0 },
  "explanation": [
    { "factor": "Pace", "value": "142 words/min", "score": 86.0,
      "impact": "positive", "text": "Comfortable pace for a talk." }
  ],
  "tips": ["Replace filler words with a short pause."],
  "model_version": "model-a-v1",
  "media_url": "/api/sessions/7/media",
  "audio": {
    "transcript": "Hello everyone, today I will show...",
    "wpm": 142.0,
    "filler_count": 3,
    "filler_rate": 2.1,
    "pause_count_per_min": 4.1,
    "mean_pause_sec": 0.8,
    "max_pause_sec": 1.6,
    "speech_ratio": 0.81,
    "pitch_std": 31.0,
    "energy_std": 6.1,
    "vocal_confidence": 0.64
  },
  "error": ""
}
```

Rules:

- `id`: integer session id.
- `status`: `"done"` or `"failed"`.
- `created_at`: ISO-8601 timestamp.
- `duration`: seconds or `null`.
- `overall_score`: 0–100 or `null` when failed.
- `subscores`: keys `pace`, `clarity`, `energy`, each 0–100; `{}` when failed.
- A `done` session can have a zero score: when no speech is detected (silent or
  non-speech audio) `overall_score` and all three subscores are `0.0` (see section 5).
  It stays `done` (not `failed`) and counts in dashboard totals and averages.
- `explanation`: list of items with exactly `factor` (string), `value` (string), `score`
  (0–100), `impact` (`positive` | `neutral` | `negative`), `text` (string).
- `tips`: list of strings.
- `model_version`: `"rules-v1"` when using the rule-based fallback, or `"model-a-v1"`
  when the team model is loaded.
- `media_url`: string, always present. Relative URL `"/api/sessions/<id>/media"` when a
  recording is stored for the session, `""` when no file is stored (for example sessions
  created before recordings were kept). The recording is saved before analysis, so `failed`
  sessions keep it and their `media_url` is set too.
- When `status` is `"failed"`: `overall_score` null, `duration` null, `subscores` `{}`,
  `explanation` `[]`, `tips` `[]`, `audio` `{}`, `model_version` `""`, `error` readable;
  `media_url` follows the storage rule above (URL when the recording was saved, `""`
  otherwise).

### Required `audio` keys

| Key | Type | Meaning |
|---|---|---|
| `transcript` | string | transcript (may be `""`) |
| `wpm` | number or `null` | words per minute (`null` if no transcript) |
| `filler_count` | integer | filler word count |
| `filler_rate` | number | fillers per 100 words |
| `pause_count_per_min` | number | pauses of 0.4 s or more per minute |
| `mean_pause_sec` | number | average pause length in seconds |
| `max_pause_sec` | number | longest pause in seconds |
| `speech_ratio` | number 0–1 | fraction of recording that is speech |
| `pitch_std` | number | pitch variation (Hz) |
| `energy_std` | number | loudness variation (dB) |
| `vocal_confidence` | number 0–1 | vocal-energy index from model or heuristic |

Numbers are JSON numbers, not strings. Extra keys in `audio` are allowed.

---

## 5. ML service API

Base URL `http://localhost:5000` from the host; `http://ml-service:5000` inside Docker.
No authentication. JSON only.

### `GET /health`

Returns `{"status":"ok"}`.

### `POST /analyze`

- Request: `multipart/form-data`, recording in field **`file`**.
- `200 OK`:

```json
{
  "duration": 58.4,
  "audio": {
    "transcript": "...", "wpm": 142.0, "filler_count": 3, "filler_rate": 2.1,
    "pause_count_per_min": 4.1, "mean_pause_sec": 0.8, "max_pause_sec": 1.6,
    "speech_ratio": 0.81, "pitch_std": 31.0, "energy_std": 6.1, "vocal_confidence": 0.64
  },
  "scores": {
    "overall": 78.4,
    "subscores": { "pace": 86.0, "clarity": 74.2, "energy": 81.0 },
    "explanation": [
      { "factor": "Pace", "value": "142 words/min", "score": 86.0,
        "impact": "positive", "text": "Comfortable pace for a talk." }
    ],
    "tips": ["Replace filler words with a short pause."],
    "model_version": "model-a-v1"
  }
}
```

- Missing or empty file → `400` or `422` with `{"detail":"..."}`.
- The backend always forwards the bytes in field **`file`** with a filename ending in
  `.webm` and the original content type, whatever the upload was (`mp3`, `wav`, `m4a`,
  `mp4`, `mov`, `webm`). The ML service must decode the audio by content (ffmpeg), not by
  file extension.
- If the model file is absent, `/analyze` still returns this full shape using the
  loudness/pitch heuristic for `vocal_confidence` and `"model_version": "rules-v1"`.
- **No speech (silence or non-speech audio) → `200 OK` with zero scores.** When the
  recording has no voiced speech (near-silence or constant room tone) or no credible
  transcribed words at any volume or speech activity (loud clapping, footsteps, music or
  other non-speech noise), `/analyze` returns the normal shape with:
  `audio.transcript: ""`, `audio.wpm: null`, `audio.vocal_confidence: 0.0`,
  `audio.energy_std: 0.0`, `audio.pitch_std: 0.0`, `audio.filler_count: 0`,
  `audio.filler_rate: 0.0`; `scores.overall: 0.0`,
  `scores.subscores: { "pace": 0.0, "clarity": 0.0, "energy": 0.0 }`; four explanation
  items saying no speech was detected (each `score: 0.0`, `impact: "negative"`); 1–5
  tips; and `scores.model_version: "rules-v1"`. Whisper and the vocal model are skipped on
  this path; Whisper segments with `no_speech_prob` above 0.6 are discarded so
  hallucinations over noise do not count as words. The backend stores the result as a
  `done` session with `overall_score: 0.0` (not `failed`). Other `audio` values
  (`speech_ratio`, pause metrics) may be non-zero when voiced activity was detected but
  no words were transcribed.
- All required `audio` keys from section 4 must always be present.

Backend copies the ML result into Session detail as follows:
`duration` → `duration`; `audio` → `audio`; `scores.overall` → `overall_score`;
`scores.subscores` → `subscores`; `scores.explanation` → `explanation`;
`scores.tips` → `tips`; `scores.model_version` → `model_version`.

A 60-second recording should finish well under 90 seconds on CPU inside Docker.
