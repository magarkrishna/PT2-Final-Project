# SpeakerScore

SpeakerScore is a web app that listens to a short talk and returns a simple speaking
report card: **pace, clarity and vocal energy**, plus words per minute, filler words,
pauses, explanation and tips, and playback of your saved recording.

**Course:** Professional Training – Intermediate Level (YN3012170034) — Final Project

## Team and roles

| Member | Student ID | Role | Branch | Owns |
|---|---|---|---|---|
| Magar Krishna | 20243120001 | DevOps & Integration Developer | `feature/devops-krishna` | root files, `docs/`, `docker-compose.yml`, Dockerfiles, `nginx.conf`, `entrypoint.sh`, `.dockerignore` files |
| Hosen Sakhawat | 20243120015 | Backend Developer | `feature/backend-sakhawat` | `backend/` (except `Dockerfile`, `entrypoint.sh`) |
| Islam MD Jiarul | 20243120027 | Frontend Developer | `feature/frontend-jiarul` | `frontend/` (except `Dockerfile`, `nginx.conf`) |
| Ngoyi Ilunga Herve Emmanuel | 20243120090 | Machine Learning Developer | `feature/ml-emmanuel` | `ml/` (except `Dockerfile`) |

## Architecture

```
Browser pages (frontend, nginx :3000)
   |  /api/...
   v
Django backend (:8000)  --->  PostgreSQL (:5432)
   |
   |  POST /analyze (multipart field "file")
   v
FastAPI ml-service (:5000)  —  ffmpeg + librosa + faster-whisper + vocal model
```

| Service | Tech | Host port | Folder |
|---|---|---|---|
| `frontend` | nginx + HTML/CSS/JS | 3000 | `frontend/` |
| `backend` | Django + DRF | 8000 | `backend/` |
| `ml-service` | FastAPI | 5000 | `ml/` |
| `db` | PostgreSQL 16 | 5432 | — |

Inside Docker: `frontend` proxies `/api/` to `http://backend:8000`; the backend calls
`http://ml-service:5000`; PostgreSQL is at `db:5432` (user `app_user`, password
`change_me`, database `app_db`; named volume `postgres_data`). Stored recordings live in
`/app/media` (named volume `media_data`).

## Request flow

1. A user registers or logs in; the frontend stores the returned token and user.
2. On `record.html` the user picks one of two tabs — **Record** (the browser records
   camera + microphone with `MediaRecorder`, up to 60 seconds) or **Upload file** (an
   existing audio/video file) — and sends it as multipart field `video` to
   `POST /api/sessions`.
3. Django saves the recording to `MEDIA_ROOT` (`/app/media`, volume `media_data`) and
   forwards the bytes to `{ML_SERVICE_URL}/analyze` as multipart field `file`.
4. FastAPI extracts the audio with `ffmpeg`, measures pauses/pitch/loudness with `librosa`,
   transcribes with `faster-whisper`, runs the vocal-energy model, and returns `duration`,
   `audio` and `scores`.
5. Django saves the session/report in PostgreSQL and returns the Session detail including
   `media_url` (`/api/sessions/<id>/media`).
6. The browser opens `report.html?id=<id>`, which calls `GET /api/sessions/<id>` for the
   report and `GET /api/sessions/<id>/media` (with the token, as a blob) to play the saved
   recording next to it.

If the ML call fails, the backend still returns `201` with `status: "failed"` and a
readable `error`; the recording is kept and the report page shows the error and the player.

## Simple scope

- Audio-only report: pace, clarity, vocal energy. No gesture or eye-contact detection.
- One team vocal-energy model. `faster-whisper`, `librosa` and `ffmpeg` are helper tools.
- Django REST Framework token authentication (header `Authorization: Token <token>`).
- The uploaded recording is stored per user (volume `media_data`) and played back on the
  report page; it is only reachable through the protected `GET /api/sessions/<id>/media`
  endpoint (no public `/media/` route).
- Four Docker containers: frontend, backend, ml-service, db.

## Repository layout

```
backend/                 Django project `speakerscore` + app `api` (Sakhawat)
  Dockerfile entrypoint.sh .dockerignore   (Krishna)
frontend/                static pages, css, js (Jiarul)
  Dockerfile nginx.conf  (Krishna)
ml/                      FastAPI service at app/main.py, training script, small model + results (Emmanuel)
  Dockerfile .dockerignore (Krishna)
docs/contract.md         shared API, JSON, ports and auth contract (everyone reads this)
docker-compose.yml       four services with healthchecks, PostgreSQL volume `postgres_data`
                         and recordings volume `media_data`
.env.example             environment variable template
```

## How to run

### Docker (full app)

1. Optional: copy `.env.example` to `.env` if you want to override defaults.
2. From the repository root run `docker compose up --build`.
3. Open `http://localhost:3000` in Chrome or Edge. Use `localhost` so the camera works.
   `record.html` has two tabs: **Record** (camera) and **Upload file**. The "See a sample
   report" link on the landing page is shown only when logged out.
4. Health URLs: `http://localhost:8000/api/health` and `http://localhost:5000/health`.

Stop with `docker compose down` (keeps the database and stored recordings);
`docker compose down -v` removes both volumes (users, sessions and recordings).

### Local development (without Docker)

- Backend: inside `backend/`, install `requirements.txt`, run `python manage.py migrate`,
  then `python manage.py runserver 8000`. SQLite is used when `DATABASE_URL` is unset.
- ML: inside `ml/`, install `requirements.txt`, then
  `uvicorn app.main:app --port 5000` (with models running on CPU).
- Frontend: inside `frontend/`, run `python -m http.server 3000`; for live API calls set
  `window.API_BASE = "http://localhost:8000"` and make sure the backend allows that origin.

## API summary

Full shapes are in [`docs/contract.md`](docs/contract.md).

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/health` | no | backend health |
| POST | `/api/auth/register` | no | create account → `{token, user}` |
| POST | `/api/auth/login` | no | sign in → `{token, user}` |
| POST | `/api/sessions` | Token | upload `video` (camera recording or audio/video file) and analyse it |
| GET | `/api/sessions` | Token | list own sessions |
| GET | `/api/sessions/<id>` | Token | session report detail (includes `media_url`) |
| GET | `/api/sessions/<id>/media` | Token | stored recording bytes (binary; owner only) |
| GET | `/api/dashboard/stats` | Token | total/average/best and subscore averages |
| GET | `/health` | no | ML service health |
| POST | `/analyze` | no | multipart `file` → `{duration, audio, scores}` |

## ML model and training

The ML service uses one team model for `vocal_confidence`: frozen `facebook/wav2vec2-base`
embeddings (mean-pooled, 768-d) feed a small MLP-128 classifier head trained on the RAVDESS
speech clips with a speaker-independent split (actors 1–16 train, 17–20 validation, 21–24
test; calm merged into neutral, 7 classes). On the held-out test actors it reaches accuracy
0.583, UAR 0.577 and macro-F1 0.573 (MFCC + logistic-regression baseline: 0.363 / 0.372 /
0.366). Metrics and plots are in `ml/results/` (`metrics.json`, `confusion_matrix.png`, ...);
the small classifier artifact and model card are in `ml/trained/`
(`audio_classifier.joblib`, 1.6 MB, and `model_metadata.json`). See `ml/README.md` for the
full pipeline, formulas and limitations.

Recordings with no speech are failed closed rather than scored optimistically:
near-silence, constant room tone or loud non-speech noise (clapping, music, footsteps)
with no credible transcript (Whisper `no_speech_prob` above 0.6 is discarded) get
`overall` and every subscore `0.0`, `rules-v1`, and an explanation that no speech was
detected; the session is still `done` and the recording stays playable.

Two pretrained models are helpers, not our trained artifact: `Systran/faster-whisper-tiny.en`
(transcript) and `facebook/wav2vec2-base` (vocal-confidence embeddings). They are not
committed; `ml/Dockerfile` downloads both into the Hugging Face cache
(`HF_HOME=/app/cache/huggingface`) at image build time so the container needs no network at
runtime. That makes the first `ml-service` build take a few minutes and adds roughly 450 MB
of model weights to the image.

To retrain the head (RAVDESS from Zenodo record 1188976, extracted to `ml/data/ravdess/`,
ignored by Git):

```bash
cd ml
python train_audio.py --ravdess data/ravdess --out trained --results results --cache-dir cache/huggingface
```

The service also works without the model file using a loudness/pitch heuristic and
`model_version: "rules-v1"`. Datasets, caches and raw recordings are ignored by Git.

## Troubleshooting

- **A port is already in use** (`ports are not available` / `address already in use`): another
  program is using 3000, 8000, 5000 or 5432. Copy `.env.example` to `.env`, change the host port
  (for example `FRONTEND_PORT=3001`), run `docker compose up -d` again and open
  `http://localhost:3001`. On Windows, `netstat -ano | findstr :3000` shows which process holds
  a port.
- **The camera or microphone does not work**: browsers only allow camera access on
  `http://localhost` or HTTPS. Open `http://localhost:3000`, not `http://<ip-address>:3000`.
  Allow camera and microphone for the site in the browser (icon in the address bar) and close
  other apps that are using the camera.
- **The ML service is still starting**: the first start loads Torch, Whisper and the vocal
  model, so `ml-service` can take about a minute before `docker compose ps` shows it healthy.
  The backend and frontend wait for it; `docker compose logs -f ml-service` shows progress.
  The first `ml-service` build also downloads Whisper `tiny.en` and `wav2vec2-base`
  (~450 MB) into the image cache, so it takes a few minutes longer than the other images.
- **Rebuild after changing dependencies**: when `backend/requirements.txt` or
  `ml/requirements.txt` changes, rebuild with `docker compose up -d --build backend ml-service`.
  The frontend files are copied into the image as well, so rebuild `frontend` after changing
  them.
- **A report says "failed"**: the backend could not reach the ML service. Check
  `docker compose ps` and `docker compose logs --tail 50 ml-service backend`, make sure
  `http://localhost:5000/health` answers, then record again.
- **A report shows 0 / "No speech was detected"**: silent clips, a muted microphone,
  constant room tone or loud non-speech noise (clapping, music, footsteps) are
  deliberately scored `0.0` on every subscore instead of an inflated score, and the
  session is saved as `done` (so it counts in dashboard totals and averages). If you did
  speak, check that the browser uses the right microphone, keep background noise down and
  record or upload a clear 5–60 s talk.
- **Recordings use disk space**: every upload is stored in the `media_data` volume (kept on
  `done` and `failed` sessions alike). Check them with
  `docker compose exec backend ls -lh /app/media` or `docker volume ls`; a `video/webm`
  recording of 40 s can be tens of MB. To wipe them (and the database):
  `docker compose down -v`.
- **The report page can't play the recording**: `GET /api/sessions/<id>/media` returns
  `404 {"detail": ...}` when the session has no stored file (for example sessions created
  before recordings were kept) or when the database and the `media_data` volume are out of
  sync (e.g. the volume was removed without resetting the database). `401` means the token
  is missing — the player fetches the file with the `Authorization: Token` header, not a
  plain URL.
- **Uploading a file instead of recording**: open the **Upload file** tab on `record.html`;
  it accepts mp3, wav, m4a, mp4, mov or webm (audio or video) files up to 200 MB.
  Recordings longer than 60 s are accepted; they just take longer to analyse.
- **Start from a clean state**: `docker compose down -v` deletes both the `postgres_data`
  and `media_data` volumes, so all users, sessions and stored recordings are removed.

## Working rules

- Each member writes only their own folder/files, commits from their own GitHub account on
  their branch, and never pushes directly to `main`.
- `Dockerfile`, `nginx.conf`, `entrypoint.sh`, root files and `docs/` belong to Krishna.
- `docs/contract.md` is shared: if a path, field name, port or header must change, tell the
  group first so the contract and all affected modules change together.
