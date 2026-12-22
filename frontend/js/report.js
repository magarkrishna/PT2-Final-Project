/*
 * Report page (report.html?id=<session id>).
 *
 * - No id in the URL             -> "No report selected" card with a dashboard link.
 * - GET /api/sessions/<id> fails -> error card with the server's detail message.
 * - status === "failed"          -> error card using session.error + "Record again" link.
 * - status === "done"            -> the full report: overall ring, subscore bars,
 *                                   key numbers, "What we noticed", numbered tips,
 *                                   transcript and the model_version label.
 * - report.html?demo=1           -> a static sample report for visitors who are not
 *                                   signed in (no API call, no token needed).
 *
 * Extras on a done report: "Copy summary" (plain text to the clipboard) and
 * "Print / Save PDF" (window.print, styled by the print rules in style.css).
 *
 * All server text (transcript, tips, error messages) is inserted with
 * textContent, never innerHTML.
 */
(function (window, document) {
  "use strict";

  var RING_RADIUS = 52;
  var RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;
  var IMPACT_LABELS = { positive: "Positive", neutral: "Neutral", negative: "Negative" };
  var BAND_LABELS = { positive: "Strong", neutral: "Fair", negative: "Needs work" };

  /* Example report for report.html?demo=1. Purely static: no request is made. */
  var SAMPLE_SESSION = {
    id: null,
    status: "done",
    created_at: "2026-12-15T09:30:00Z",
    duration: 42.5,
    overall_score: 78.4,
    subscores: { pace: 86.0, clarity: 74.2, energy: 81.0 },
    explanation: [
      { factor: "Pace", value: "142 words/min", score: 86.0, impact: "positive",
        text: "Comfortable pace for a talk." },
      { factor: "Filler words", value: "3 (2.1 per 100 words)", score: 83.0, impact: "positive",
        text: "Only a few filler words slipped in." },
      { factor: "Pauses", value: "4.1 per minute", score: 72.0, impact: "neutral",
        text: "Your pauses were reasonable, though a couple were long." },
      { factor: "Vocal energy", value: "0.64 out of 1", score: 64.0, impact: "neutral",
        text: "Your loudness and pitch varied a little. Try adding more emphasis." }
    ],
    tips: [
      "Replace filler words with a short pause.",
      "Slow down slightly on your key points.",
      "Vary your volume to emphasise important ideas."
    ],
    model_version: "model-a-v1",
    audio: {
      transcript: "Hello everyone. Today I want to show you three simple habits that make a talk easier to follow. " +
        "Start with the one point you want people to remember, give them one clear reason to care, and finish with a single next step.",
      wpm: 142.0, filler_count: 3, filler_rate: 2.1, pause_count_per_min: 4.1,
      mean_pause_sec: 0.8, max_pause_sec: 1.6, speech_ratio: 0.81,
      pitch_std: 31.0, energy_std: 6.1, vocal_confidence: 0.64
    },
    error: ""
  };

  document.addEventListener("DOMContentLoaded", function () {
    /* ---- state panels -------------------------------------------------- */
    var loading = document.getElementById("report-loading");
    var emptyState = document.getElementById("report-empty");
    var errorState = document.getElementById("report-error");
    var errorText = document.getElementById("report-error-text");
    var failedState = document.getElementById("report-failed");
    var failedMessage = document.getElementById("failed-message");
    var failedDate = document.getElementById("failed-date");
    var content = document.getElementById("report-content");
    var states = [loading, emptyState, errorState, failedState, content];

    var copyButton = document.getElementById("copy-summary");
    var printButton = document.getElementById("print-report");
    var currentSession = null;
    var copyTimer = null;
    var mediaSection = document.getElementById("session-media");
    var mediaPlayer = document.getElementById("session-media-player");
    var mediaStatus = document.getElementById("session-media-status");
    var mediaObjectUrl = "";
    var mediaLoadId = 0;
    var lastMediaSession = null;

    function releaseMedia() {
      mediaLoadId += 1;
      mediaPlayer.pause();
      mediaPlayer.removeAttribute("src");
      mediaPlayer.load();
      if (mediaObjectUrl) {
        window.URL.revokeObjectURL(mediaObjectUrl);
        mediaObjectUrl = "";
      }
    }

    async function showSavedRecording(session) {
      lastMediaSession = session;
      releaseMedia();
      mediaSection.hidden = true;
      mediaPlayer.hidden = true;
      mediaStatus.hidden = true;
      if (!session || !session.media_url || session.id === null || session.id === undefined) return;

      var requestId = ++mediaLoadId;
      mediaSection.hidden = false;
      mediaStatus.textContent = "Loading your saved recording…";
      mediaStatus.hidden = false;
      try {
        var blob = await API.getSessionMedia(session.id);
        if (requestId !== mediaLoadId) return;
        if (!blob || !blob.size) throw new Error("The saved recording was empty.");
        mediaObjectUrl = window.URL.createObjectURL(blob);
        mediaPlayer.src = mediaObjectUrl;
        mediaPlayer.hidden = false;
        mediaStatus.hidden = true;
      } catch (error) {
        if (requestId !== mediaLoadId) return;
        mediaStatus.textContent = (error && error.message) || "Could not load your saved recording.";
        mediaStatus.hidden = false;
      }
    }

    window.addEventListener("pagehide", releaseMedia);
    /* A bfcache restore follows pagehide, so fetch a fresh private Blob URL. */
    window.addEventListener("pageshow", function (event) {
      if (event.persisted && lastMediaSession) showSavedRecording(lastMediaSession);
    });

    function showOnly(target) {
      states.forEach(function (node) {
        if (node) node.hidden = node !== target;
      });
    }

    copyButton.addEventListener("click", copySummary);
    printButton.addEventListener("click", function () {
      window.print();
    });

    /* ---- demo mode: static sample, no login and no API call -------------- */
    var params = new URLSearchParams(window.location.search);
    var isDemo = params.get("demo") === "1";
    var sessionId = (params.get("id") || "").trim();

    if (isDemo) {
      setupDemoMode();
      renderReport(SAMPLE_SESSION);
      document.title = "Sample report · SpeakerScore";
      return;
    }

    /* ---- which session? ------------------------------------------------ */
    if (!sessionId) {
      showOnly(emptyState);
      document.title = "No report selected · SpeakerScore";
      return;
    }

    showOnly(loading);
    loadSession(sessionId);

    function setupDemoMode() {
      var back = document.getElementById("report-back");
      back.href = "index.html";
      back.textContent = "← Back to home";

      var eyebrow = document.getElementById("report-eyebrow");
      if (eyebrow) eyebrow.textContent = "Sample report";

      var cta = document.getElementById("report-cta");
      cta.href = "register.html";
      cta.textContent = "Create a free account";
    }

    /* ---- load ------------------------------------------------------------ */
    async function loadSession(id) {
      var session;
      try {
        session = await API.getSession(id);
      } catch (error) {
        errorText.textContent = error && error.message
          ? error.message
          : "Could not load this report. Please try again.";
        showOnly(errorState);
        document.title = "Report not available · SpeakerScore";
        return;
      }

      if (!session || typeof session !== "object") {
        errorText.textContent = "The server returned an unexpected response. Please try again.";
        showOnly(errorState);
        document.title = "Report not available · SpeakerScore";
        return;
      }

      if (session.status === "failed") {
        renderFailed(session);
      } else {
        renderReport(session);
      }
    }

    /* ---- failed session -------------------------------------------------- */
    function renderFailed(session) {
      var message = session.error && String(session.error).trim()
        ? String(session.error).trim()
        : "The analysis service could not process this recording. Please try again.";
      failedMessage.textContent = message;

      if (session.created_at) {
        failedDate.textContent = "Session from " + UI.formatDate(session.created_at);
        failedDate.hidden = false;
      } else {
        failedDate.hidden = true;
      }

      showOnly(failedState);
      showSavedRecording(session);
      document.title = "Report unavailable · SpeakerScore";
    }

    /* ---- helpers ----------------------------------------------------------- */
    function audioValue(value, digits, suffix, multiplier) {
      var number = UI.toNumber(value);
      if (number === null) return "–";
      return UI.compact(number * (multiplier || 1), digits) + (suffix || "");
    }

    function bandLabel(score) {
      var number = UI.toNumber(score);
      if (number === null) return "";
      return BAND_LABELS[UI.scoreBand(number)];
    }

    /* ---- done session ------------------------------------------------------ */
    function renderReport(session) {
      currentSession = session;
      showSavedRecording(session);

      var audio = session.audio && typeof session.audio === "object" ? session.audio : {};
      var subscores = session.subscores && typeof session.subscores === "object" ? session.subscores : {};
      var explanation = Array.isArray(session.explanation) ? session.explanation : [];
      var tips = Array.isArray(session.tips) ? session.tips : [];

      document.title = "Talk report · SpeakerScore";

      /* --- date + duration --- */
      var meta = document.getElementById("report-meta");
      meta.textContent = "";
      meta.appendChild(UI.el("span", "meta-chip", "Recorded " + UI.formatDate(session.created_at)));
      var duration = UI.toNumber(session.duration);
      meta.appendChild(UI.el("span", "meta-chip",
        "Duration " + (duration === null ? "–" : UI.compact(duration, 1) + " seconds")));

      /* --- overall score ring --- */
      var overall = UI.toNumber(session.overall_score);
      var ring = document.getElementById("score-ring");
      var ringValue = document.getElementById("ring-value");
      var ringBand = document.getElementById("ring-band");
      var overallScore = document.getElementById("overall-score");
      var overallNote = document.getElementById("overall-note");
      var clamped = overall === null ? 0 : Math.max(0, Math.min(100, overall));
      var targetOffset = RING_CIRCUMFERENCE * (1 - clamped / 100);

      ring.classList.remove("positive", "neutral", "negative", "is-empty");
      if (overall === null) ring.classList.add("is-empty");
      else ring.classList.add(UI.scoreBand(overall));

      ringValue.style.strokeDasharray = String(RING_CIRCUMFERENCE);
      ringValue.style.strokeDashoffset = String(RING_CIRCUMFERENCE);
      ringBand.textContent = bandLabel(overall);
      overallScore.textContent = overall === null ? "–" : overall.toFixed(1);
      ring.setAttribute("aria-label", overall === null
        ? "Overall score not available"
        : "Overall score " + overall.toFixed(1) + " out of 100, " + bandLabel(overall));

      overallNote.textContent = overall === null
        ? "No overall score was returned for this talk."
        : overall >= 80
          ? "Strong talk. Keep up the good habits."
          : overall >= 60
            ? "A solid talk. A few small changes will lift your score."
            : "A good starting point. Practise and your score will climb.";

      /* --- subscores: text coloured by band, bar width applied after paint --- */
      var pendingBars = [];

      function renderSubscore(key, rawValue) {
        var valueNode = document.getElementById("sub-" + key + "-value");
        var barNode = document.getElementById("sub-" + key + "-bar");
        var value = UI.toNumber(rawValue);

        if (value === null) {
          valueNode.textContent = "–";
          valueNode.className = "subscore-value";
          barNode.className = "bar-fill";
          barNode.style.width = "0%";
          return;
        }

        var band = UI.scoreBand(value);
        valueNode.textContent = value.toFixed(1);
        valueNode.className = "subscore-value " + band;
        barNode.className = "bar-fill " + band;
        barNode.style.width = "0%";
        pendingBars.push({ node: barNode, width: Math.max(0, Math.min(100, value)) + "%" });
      }

      renderSubscore("pace", subscores.pace);
      renderSubscore("clarity", subscores.clarity);
      renderSubscore("energy", subscores.energy);

      /* --- key numbers from the audio object --- */
      renderKeyNumbers(audio);

      /* --- explanation, tips, transcript, model label --- */
      renderNoticed(explanation);
      renderTips(tips);
      renderTranscript(audio);

      var modelVersion = session.model_version ? String(session.model_version) : "";
      document.getElementById("model-version").textContent = modelVersion || "unknown";

      showOnly(content);

      /* Let the browser paint once, then animate the ring and bars to their values. */
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(function () {
          ringValue.style.strokeDashoffset = String(targetOffset);
          pendingBars.forEach(function (item) {
            item.node.style.width = item.width;
          });
        });
      });
    }

    /* ---- key numbers grid --------------------------------------------------- */
    function renderKeyNumbers(audio) {
      var container = document.getElementById("key-numbers");
      container.textContent = "";

      var tiles = [
        { label: "Words per minute", value: audioValue(audio.wpm, 1, "") },
        { label: "Filler words", value: audioValue(audio.filler_count, 0, "") },
        { label: "Filler rate", value: audioValue(audio.filler_rate, 1, "%") },
        { label: "Pauses per minute", value: audioValue(audio.pause_count_per_min, 1, "") },
        { label: "Mean pause", value: audioValue(audio.mean_pause_sec, 2, " s") },
        { label: "Speech ratio", value: audioValue(audio.speech_ratio, 1, "%", 100) },
        { label: "Pitch variation", value: audioValue(audio.pitch_std, 1, " Hz") },
        { label: "Loudness variation", value: audioValue(audio.energy_std, 1, " dB") },
        { label: "Vocal confidence", value: audioValue(audio.vocal_confidence, 1, "%", 100) }
      ];

      tiles.forEach(function (tile) {
        var node = UI.el("div", "stat-tile");
        node.appendChild(UI.el("span", "stat-tile-label", tile.label));
        node.appendChild(UI.el("span", "stat-tile-value", tile.value));
        container.appendChild(node);
      });
    }

    /* ---- "What we noticed" --------------------------------------------------- */
    function renderNoticed(items) {
      var list = document.getElementById("noticed-list");
      list.textContent = "";

      if (!items.length) {
        list.appendChild(UI.el("li", "empty-inline", "No detailed feedback was returned for this talk."));
        return;
      }

      items.forEach(function (item) {
        var data = item && typeof item === "object" ? item : {};
        var impact = data.impact === "positive" || data.impact === "neutral" || data.impact === "negative"
          ? data.impact
          : "neutral";
        var score = UI.toNumber(data.score);

        var row = UI.el("li", "notice " + impact);

        var head = UI.el("div", "notice-head");
        head.appendChild(UI.el("span", "notice-factor", data.factor || "Note"));
        if (data.value !== undefined && data.value !== null && String(data.value).trim()) {
          head.appendChild(UI.el("span", "notice-value", String(data.value)));
        }

        var badges = UI.el("span", "notice-badges");
        badges.appendChild(UI.el("span", "impact-chip impact-" + impact, IMPACT_LABELS[impact]));
        badges.appendChild(UI.el("span", "notice-score",
          (score === null ? "–" : UI.compact(score, 1)) + " / 100"));
        head.appendChild(badges);

        row.appendChild(head);
        row.appendChild(UI.el("p", "notice-text", data.text || ""));
        list.appendChild(row);
      });
    }

    /* ---- "How to improve" ------------------------------------------------------ */
    function renderTips(tips) {
      var list = document.getElementById("tips-list");
      list.textContent = "";

      var clean = tips.filter(function (tip) {
        return tip !== null && tip !== undefined && String(tip).trim() !== "";
      });

      if (!clean.length) {
        list.appendChild(UI.el("li", "empty-inline", "No tips for this talk yet."));
        return;
      }

      clean.forEach(function (tip) {
        list.appendChild(UI.el("li", null, String(tip)));
      });
    }

    /* ---- transcript -------------------------------------------------------------- */
    function renderTranscript(audio) {
      var node = document.getElementById("transcript-text");
      var transcript = audio.transcript ? String(audio.transcript).trim() : "";

      if (transcript) {
        node.textContent = transcript;
        node.classList.remove("is-empty");
      } else {
        node.textContent = "No transcript available.";
        node.classList.add("is-empty");
      }
    }

    /* ---- copy summary: plain-text version of everything on the page ---------- */
    function buildSummary(session) {
      var audio = session.audio && typeof session.audio === "object" ? session.audio : {};
      var subscores = session.subscores && typeof session.subscores === "object" ? session.subscores : {};
      var explanation = Array.isArray(session.explanation) ? session.explanation : [];
      var tips = Array.isArray(session.tips) ? session.tips : [];
      var overall = UI.toNumber(session.overall_score);
      var band = bandLabel(overall);
      var lines = [];

      lines.push("SpeakerScore talk report");
      var meta = [];
      if (session.created_at) meta.push("Recorded " + UI.formatDate(session.created_at));
      var duration = UI.toNumber(session.duration);
      if (duration !== null) meta.push("Duration " + UI.compact(duration, 1) + " seconds");
      if (meta.length) lines.push(meta.join(", "));
      lines.push("Overall: " + (overall === null ? "–" : overall.toFixed(1) + " / 100" + (band ? " (" + band + ")" : "")));
      lines.push("");

      lines.push("Subscores");
      lines.push("- Pace: " + UI.fixed(subscores.pace, 1));
      lines.push("- Clarity: " + UI.fixed(subscores.clarity, 1));
      lines.push("- Vocal energy: " + UI.fixed(subscores.energy, 1));

      if (explanation.length) {
        lines.push("");
        lines.push("What we noticed");
        explanation.forEach(function (item) {
          var data = item && typeof item === "object" ? item : {};
          var score = UI.toNumber(data.score);
          var head = String(data.factor || "Note");
          if (data.value !== undefined && data.value !== null && String(data.value).trim()) {
            head += " (" + String(data.value).trim() + ")";
          }
          if (score !== null) head += " " + UI.compact(score, 1) + "/100";
          lines.push("- " + head + ": " + String(data.text || ""));
        });
      }

      if (tips.length) {
        lines.push("");
        lines.push("How to improve");
        tips.forEach(function (tip, index) {
          lines.push((index + 1) + ". " + String(tip));
        });
      }

      var transcript = audio.transcript ? String(audio.transcript).trim() : "";
      lines.push("");
      lines.push("Transcript");
      lines.push(transcript || "No transcript available.");

      if (session.model_version) {
        lines.push("");
        lines.push("Analysis model: " + String(session.model_version));
      }

      return lines.join("\n");
    }

    async function copySummary() {
      if (!currentSession) return;
      var text = buildSummary(currentSession);
      var copied = false;

      if (navigator.clipboard && window.isSecureContext) {
        try {
          await navigator.clipboard.writeText(text);
          copied = true;
        } catch (error) {
          copied = false;
        }
      }

      if (!copied) {
        /* Fallback for contexts without the async clipboard API. */
        var area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.left = "-9999px";
        document.body.appendChild(area);
        area.select();
        try {
          copied = document.execCommand("copy");
        } catch (error) {
          copied = false;
        }
        document.body.removeChild(area);
      }

      if (copyTimer !== null) window.clearTimeout(copyTimer);
      copyButton.textContent = copied ? "Copied" : "Could not copy";
      copyTimer = window.setTimeout(function () {
        copyButton.textContent = "Copy summary";
        copyTimer = null;
      }, 2000);
    }
  });
})(window, document);
