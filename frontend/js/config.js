/*
 * SpeakerScore frontend configuration.
 *
 * API_BASE is the origin the frontend sends every API request to.
 *   - Docker / nginx: leave it empty (""). The pages and /api/ share one origin
 *     and nginx proxies /api/ to the backend container.
 *   - Local testing: uncomment the line below to talk to Django on port 8000
 *     (the backend must allow the http://localhost:3000 origin).
 */
// window.API_BASE = "http://localhost:8000";

window.API_BASE = window.API_BASE || "";
