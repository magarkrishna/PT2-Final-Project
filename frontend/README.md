# SpeakerScore - Frontend (Jiarul)

Plain HTML, CSS and JavaScript. No framework, no build step, no external CDN: the app works offline.
This folder contains everything for the browser side **except** `frontend/Dockerfile` and `frontend/nginx.conf` (owned by Krishna).

## Files

| File | Purpose |
| --- | --- |
| `index.html` | Landing page: short explanation, Sign in / Create account buttons and a "See a sample report" link |
| `register.html` | Create an account (full name, email, password, confirm password) |
| `login.html` | Sign in (email, password) |
| `dashboard.html` | Summary cards, score trend chart and recent sessions list with All / Done / Failed filters |
| `record.html` | Camera page: turn on camera, live preview, record up to 60 s, playback, start over, analyse and upload |
| `report.html` | Full report for one session (`report.html?id=<session id>`); `report.html?demo=1` shows a static sample report |
| `favicon.svg` | Small offline icon |
| `css/style.css` | One stylesheet for all pages (warm khaki theme, responsive down to about 390 px, print rules for the report) |
| `js/config.js` | Sets `window.API_BASE` (empty by default; see "Local testing") |
| `js/api.js` | **The only file that calls `fetch`**: base URL, token header, errors, 401 redirect, all six API calls |
| `js/ui.js` | Shared header/nav state, user name/email, Sign out, "already signed in" notice on auth pages, error boxes, busy buttons, number/date formatters |
| `js/index.js`, `register.js`, `login.js`, `dashboard.js`, `record.js`, `report.js` | One small script per page |

## Local testing

1. Start the static server from inside `frontend/`:

   ```bash
   python -m http.server 3000
   ```

2. Open `http://localhost:3000` in Chrome or Edge.

3. **Docker / nginx (default):** leave `window.API_BASE` empty. The pages and `/api/` share one origin and nginx proxies `/api/` to the backend container.

4. **Local dev against Django on port 8000:** uncomment this line in `js/config.js` (temporarily):

   ```js
   window.API_BASE = "http://localhost:8000";
   ```

   The backend must allow the `http://localhost:3000` origin (CORS).

Camera access only works on `http://localhost` or HTTPS. If the page is opened from another host over plain HTTP, `record.html` shows a readable message instead of asking for the camera.

## Pages and behaviour

### Shared header / navigation (`js/ui.js`)
- Logged out: **Sign in**, **Create account** (plain text links; the current page gets a khaki underline).
- Logged in: **Dashboard**, **Record**, the user's **name + email**, and **Sign out**.
- Sign out clears `localStorage` and goes to `login.html`.
- `dashboard.html`, `record.html` and `report.html` are protected: a small script in `<head>` checks for a saved token before anything renders and redirects to `login.html` when it is missing. `report.html?demo=1` is the one public exception.
- Opening `login.html` or `register.html` while a token is already saved shows a notice ("You're already signed in as ... Open your dashboard") so it is clear why the form is still there.

### Auth storage and API helper (`js/api.js`)
- `register` / `login` return `{ token, user }`; both are saved in `localStorage` under `speakerscore.token` and `speakerscore.user`.
- Every protected request sends `Authorization: Token <token>`.
- If a protected request returns **401**, the helper removes the saved token/user and goes to `login.html`.
- Errors are thrown as `Error` objects with the server's `detail` message (or a readable fallback if the server is unreachable). Pages show them as visible text in an alert box, never `alert()`.
- Submit/action buttons are disabled while their request is running.

### API calls

| Helper function | Method + path | Used by |
| --- | --- | --- |
| `API.register({name, email, password})` | `POST /api/auth/register` | `register.js` |
| `API.login({email, password})` | `POST /api/auth/login` | `login.js` |
| `API.getDashboardStats()` | `GET /api/dashboard/stats` | `dashboard.js` |
| `API.getSessions()` | `GET /api/sessions` | `dashboard.js` |
| `API.getSession(id)` | `GET /api/sessions/<id>` | `report.js` |
| `API.createSession(formData)` | `POST /api/sessions` (multipart field `video`) | `record.js` |

### `register.html` / `login.html`
- Both pages carry a **Sign in | Create account** tab switch at the top of the form card, so the current page is obvious and switching takes one click.
- Client checks first (all fields filled, email looks valid, password at least 6 characters, passwords match), then the request is sent. The server validates everything again and its `detail` message is shown if it rejects.
- On success the token + user are saved and the browser goes to `dashboard.html`.

### `dashboard.html`
- On load it calls `GET /api/dashboard/stats` and `GET /api/sessions` in parallel.
- Four summary cards: **Total sessions**, **Average score**, **Best score**, **Category averages** (Pace, Clarity, Vocal energy with small bars). Missing/null values show an en dash.
- **Score trend**: a small inline-SVG line chart of the overall scores of the last (up to) 8 analysed talks, drawn from the same sessions list. It appears once there are at least two analysed talks; dashed guides mark the 60 and 80 band thresholds.
- **Recent sessions**: newest first; each row shows the date, a done/failed label and the score (dash when null) and links to `report.html?id=<id>`. Filter chips **All / Done / Failed** with counts filter the list in the browser.
- No sessions yet: friendly empty state with a link to `record.html`.
- Load failure: visible error message + **Try again** button.

### `record.html` - recording and upload flow (`js/record.js`)
1. The camera is **off** when the page opens. **Turn on camera** calls `navigator.mediaDevices.getUserMedia({ video, audio })` and shows the live (mirrored, muted) preview plus a small microphone level meter.
2. **Record** starts a `MediaRecorder` (best supported WebM/MP4 codec), a `mm:ss` timer and a thin progress line with a tick at the 5 second minimum. **Stop** (or the Space key) ends the recording; a timeout/interval stops it automatically at **60 seconds**.
3. When the recorder stops, the blob is shown in a playback `<video controls>` with **Start over** and **Analyse my talk**.
   - **Start over** throws the recording away and returns to the live preview (the camera stays on).
   - **Analyse my talk** is disabled when the recording is shorter than **5 seconds**, with a hint explaining why.
4. Clicking **Analyse my talk**:
   - both buttons are disabled and the panel *"Analysing your talk. This can take 30 to 90 seconds."* appears;
   - the blob is sent as `FormData` with field name **`video`** (`talk-<timestamp>.webm`) to `POST /api/sessions`;
   - if the response has `status: "failed"`, its `error` message is shown in the alert box and the buttons are re-enabled so the user can retry or start over;
   - any HTTP/network error is shown the same way (retry possible);
   - otherwise the browser goes to `report.html?id=<session.id>`.
5. Leaving the page (`pagehide`) stops every camera/microphone track and revokes the playback URL. If the page is restored from the back/forward cache, it resets and asks for the camera again. Closing the tab mid-recording asks for confirmation.

Friendly camera messages: permission denied, no camera/microphone found, camera busy in another app, unsupported browser, insecure context (not `http://localhost` or HTTPS), plus a **Try again** button on the error box. If the device stops working mid-session the user is told and can retry.
While recording, a gentle hint appears if the microphone has been quiet for the first few seconds.

### `report.html` (`js/report.js`)
- Reads `?id=` from the URL. Missing: **"No report selected"** card with a link to `dashboard.html`.
- `?demo=1` renders a static **sample report** (no API call, no login) with "Create a free account" as the main button. The landing page links to it.
- `status === "failed"`: clear error card using `session.error`, with **Record again** and **Back to dashboard** links.
- Load error (404, another user's session, network): error card with the server's `detail` message.
- `status === "done"` shows:
  - date (`created_at`) and duration in seconds;
  - **overall score** in a coloured ring with a band word (Strong / Fair / Needs work) so meaning is not carried by colour alone (green 80+, ochre 60 to 79, terracotta below 60);
  - **three subscore bars**: Pace, Clarity, Vocal energy (value + bar, same colour bands);
  - **key numbers**: words per minute, filler words, filler rate %, pauses per minute, mean pause (s), speech ratio %, pitch variation (Hz), loudness variation (dB), vocal confidence %;
  - **What we noticed**: every explanation item with factor, value, score (`x / 100`), impact label and sentence, tinted green/ochre/terracotta by `impact`;
  - **How to improve**: numbered tips;
  - **Transcript** paragraph, or *"No transcript available."* when empty;
  - a small **Analysis model** label with `model_version`.
- **Copy summary** copies a plain-text version of the report (overall, subscores, notes, tips, transcript, model) to the clipboard, falling back to a hidden textarea when the async clipboard API is unavailable.
- **Print / Save PDF** calls `window.print()`. The `@media print` rules turn the report into a clean sheet on white paper without the site header, footer or buttons.
- All server text (transcript, tips, error messages) is inserted with `textContent`, never `innerHTML`.

## Notes / limitations
- Only Chrome and Edge are targeted (MediaRecorder + WebM).
- Missing values are shown with a single en dash; null scores stay null in the data, nothing is invented in the browser.
- Recordings are kept in memory as a `Blob` only until the upload finishes; nothing is stored in the browser.
- If `status` is done but some field is missing (for example `audio.wpm` is `null` because there was no speech), the report shows a dash for that number instead of crashing.
- Everything here uses only the data the contract endpoints already return, so backend, ML and Docker work is unaffected.
