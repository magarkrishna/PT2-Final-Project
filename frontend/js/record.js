/*
 * Record page (record.html).
 *
 * Flow:
 *   0. The camera is off when the page opens. "Turn on camera" asks for camera
 *      and microphone access with getUserMedia and shows the live preview.
 *   1. "Record" starts a MediaRecorder and a timer; recording stops on "Stop",
 *      on the Space key, or automatically after 60 seconds.
 *   2. The finished blob is shown in a playback preview with "Start over" and
 *      "Analyse my talk" (disabled when the recording is shorter than 5 s).
 *   3. "Analyse my talk" sends the blob as FormData field "video" to
 *      POST /api/sessions and opens report.html?id=<session.id> when done.
 *      A session with status "failed" shows its error and lets the user retry.
 *
 * Extras: a small microphone level meter (Web Audio, purely local), a progress
 * line with a tick at the 5 second minimum, and a quiet-mic hint.
 *
 * The camera tracks are stopped when the page is left (pagehide).
 */
(function (window, document, navigator) {
  "use strict";

  var MAX_SECONDS = 60;
  var MIN_SECONDS = 5;
  var MAX_FILE_BYTES = 200 * 1024 * 1024;
  var UPLOAD_EXTENSIONS = /\.(mp3|wav|m4a|mp4|mov|webm)$/i;

  document.addEventListener("DOMContentLoaded", function () {
    /* ---- element references ------------------------------------------- */
    var cameraError = document.getElementById("camera-error");
    var cameraErrorText = document.getElementById("camera-error-text");
    var cameraRetry = document.getElementById("camera-retry");
    var stage = document.getElementById("camera-stage");
    var placeholder = document.getElementById("camera-placeholder");
    var placeholderSpinner = document.getElementById("placeholder-spinner");
    var placeholderText = document.getElementById("camera-placeholder-text");
    var livePreview = document.getElementById("live-preview");
    var playbackPreview = document.getElementById("playback-preview");
    var recBadge = document.getElementById("rec-badge");

    var micMeter = document.getElementById("mic-meter");
    var micMeterFill = document.getElementById("mic-meter-fill");
    var micWarning = document.getElementById("mic-warning");

    var controlsStart = document.getElementById("controls-start");
    var startCameraButton = document.getElementById("start-camera-btn");
    var controlsIdle = document.getElementById("controls-idle");
    var recordButton = document.getElementById("record-btn");
    var controlsRecording = document.getElementById("controls-recording");
    var timer = document.getElementById("timer");
    var progressFill = document.getElementById("record-progress-fill");
    var stopButton = document.getElementById("stop-btn");
    var controlsReview = document.getElementById("controls-review");
    var recordedSummary = document.getElementById("recorded-summary");
    var startOverButton = document.getElementById("start-over-btn");
    var analyseButton = document.getElementById("analyse-btn");
    var minDurationHint = document.getElementById("min-duration-hint");

    var analysingPanel = document.getElementById("analysing-panel");
    var uploadError = document.getElementById("upload-error");
    var fileInput = document.getElementById("recording-file");
    var fileInfo = document.getElementById("selected-file-info");
    var uploadAnalyseButton = document.getElementById("upload-analyse-btn");
    var uploadClearButton = document.getElementById("upload-clear-btn");
    var externalUploadStatus = document.getElementById("external-upload-status");
    var externalUploadError = document.getElementById("external-upload-error");
    var liveTab = document.getElementById("live-tab");
    var uploadTab = document.getElementById("upload-tab");
    var livePanel = document.getElementById("live-panel");
    var uploadPanel = document.getElementById("upload-panel");
    var activeTab = "live";
    var cameraRequest = 0;
    var cameraPending = false;
    var selectedFile = null;

    /* ---- recording state ------------------------------------------------ */
    var stream = null;           /* active MediaStream (camera + microphone) */
    var recorder = null;         /* MediaRecorder while recording */
    var chunks = [];             /* recorded Blob parts */
    var recordingStart = 0;      /* Date.now() when recording began */
    var timerInterval = null;    /* setInterval id for the timer */
    var autoStopTimeout = null;  /* setTimeout id for the 60 second limit */
    var recordedBlob = null;     /* finished recording */
    var recordedDuration = 0;    /* seconds */
    var playbackUrl = "";        /* object URL for the playback preview */
    var state = "off";           /* off | idle | recording | review | uploading */
    var uploading = false;
    var leaving = false;         /* true while the page is being left/unloaded */

    /* microphone level meter (optional: only used when Web Audio is available) */
    var audioContext = null;
    var analyser = null;
    var meterData = null;
    var meterFrame = null;
    var meterSource = null;
    var loudestLevel = 0;

    /* ---- camera error helpers ------------------------------------------ */
    function showCameraError(message) {
      cameraErrorText.textContent = message;
      cameraError.hidden = false;
    }

    function hideCameraError() {
      cameraError.hidden = true;
      cameraErrorText.textContent = "";
    }

    /* Friendly text for every getUserMedia failure we care about. */
    function cameraErrorMessage(error) {
      var name = error && error.name ? error.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") {
        return "Camera and microphone access was denied. Allow access for this site in your browser " +
          "(click the icon in the address bar), then try again.";
      }
      if (name === "NotFoundError" || name === "DevicesNotFoundError") {
        return "No camera or microphone was found. Connect a camera and microphone, then try again.";
      }
      if (name === "NotReadableError" || name === "TrackStartError") {
        return "Your camera or microphone is busy in another app. Close the other app that is using it, then try again.";
      }
      if (name === "OverconstrainedError" || name === "ConstraintNotSatisfiedError") {
        return "Your camera does not support the requested video settings. Try a different camera.";
      }
      if (name === "AbortError") {
        return "Camera access was interrupted. Please try again.";
      }
      return "We could not start your camera or microphone. Check your devices and browser settings, then try again.";
    }

    /* Reasons the browser cannot record at all. */
    function supportProblem() {
      if (window.isSecureContext === false) {
        return "Camera access only works on http://localhost or HTTPS. " +
          "Open SpeakerScore at http://localhost:3000 (or an HTTPS address), then try again.";
      }
      if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
        return "This browser does not support camera recording. Please use a recent version of Chrome or Edge.";
      }
      if (typeof window.MediaRecorder === "undefined") {
        return "This browser does not support recording video. Please use a recent version of Chrome or Edge.";
      }
      return "";
    }

    /* ---- microphone level meter ----------------------------------------- */
    function setupMeter(activeStream) {
      teardownMeter();
      var AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtor) return;

      try {
        audioContext = new AudioCtor();
        meterSource = audioContext.createMediaStreamSource(activeStream);
        analyser = audioContext.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.6;
        meterSource.connect(analyser);
        meterData = new Uint8Array(analyser.fftSize);
        if (audioContext.state === "suspended" && audioContext.resume) {
          audioContext.resume().catch(function () {});
        }
        micMeterFill.style.width = "0%";
        micMeter.hidden = !(state === "idle" || state === "recording");
        meterLoop();
      } catch (error) {
        /* No meter then; recording still works. */
        teardownMeter();
      }
    }

    function meterLoop() {
      if (!analyser || !meterData) return;
      analyser.getByteTimeDomainData(meterData);
      var sum = 0;
      for (var i = 0; i < meterData.length; i += 1) {
        var sample = (meterData[i] - 128) / 128;
        sum += sample * sample;
      }
      var rms = Math.sqrt(sum / meterData.length);
      var level = Math.max(0, Math.min(100, Math.round(rms * 380)));
      micMeterFill.style.width = level + "%";
      if (state === "recording" && level > loudestLevel) loudestLevel = level;
      meterFrame = window.requestAnimationFrame(meterLoop);
    }

    function teardownMeter() {
      if (meterFrame !== null) {
        window.cancelAnimationFrame(meterFrame);
        meterFrame = null;
      }
      if (meterSource) {
        try {
          meterSource.disconnect();
        } catch (error) {
          /* ignore */
        }
        meterSource = null;
      }
      analyser = null;
      meterData = null;
      if (audioContext) {
        try {
          audioContext.close();
        } catch (error) {
          /* ignore */
        }
        audioContext = null;
      }
      micMeter.hidden = true;
      micMeterFill.style.width = "0%";
      micWarning.hidden = true;
    }

    /* ---- screen state --------------------------------------------------- */
    /* state: "off" | "idle" | "recording" | "review" | "uploading" */
    function setState(next) {
      state = next;
      fileInput.disabled = next === "recording" || uploading;
      updateTabLock();
      controlsStart.hidden = next !== "off";
      controlsIdle.hidden = next !== "idle";
      controlsRecording.hidden = next !== "recording";
      controlsReview.hidden = next !== "review" && next !== "uploading";
      analysingPanel.hidden = next !== "uploading";
      recBadge.hidden = next !== "recording";
      stage.classList.toggle("is-recording", next === "recording");

      if (next === "idle") {
        livePreview.hidden = !stream;
        playbackPreview.hidden = true;
      } else if (next === "recording") {
        livePreview.hidden = false;
        playbackPreview.hidden = true;
      } else if (next === "off") {
        livePreview.hidden = true;
        playbackPreview.hidden = true;
      } else {
        livePreview.hidden = true;
        playbackPreview.hidden = false;
      }

      var showMic = Boolean(stream) && analyser !== null && (next === "idle" || next === "recording");
      micMeter.hidden = !showMic;
      if (!showMic) micWarning.hidden = true;
    }

    /* ---- recording method tabs ------------------------------------------ */
    function tabsLocked() {
      return state === "recording" || state === "uploading" || uploading;
    }

    function updateTabLock() {
      liveTab.disabled = tabsLocked();
      uploadTab.disabled = tabsLocked();
    }

    function releaseCamera() {
      cameraRequest += 1;
      cameraPending = false;
      var activeStream = stream;
      stream = null;
      if (activeStream) {
        activeStream.getTracks().forEach(function (track) {
          track.removeEventListener("ended", onTrackEnded);
          track.stop();
        });
      }
      livePreview.srcObject = null;
      teardownMeter();
    }

    function resetLive() {
      releaseCamera();
      clearTimers();
      discardRecording();
      hideCameraError();
      UI.hideError(uploadError);
      timer.textContent = "00:00";
      progressFill.style.width = "0%";
      placeholderText.textContent = "Camera is off";
      placeholder.hidden = false;
      placeholderSpinner.hidden = true;
      recordButton.disabled = true;
      setState("off");
    }

    function switchTab(next) {
      if (leaving || tabsLocked() || next === activeTab) return false;
      if (activeTab === "live") {
        if (recordedBlob && !window.confirm("Discard your unsubmitted recording and switch to Upload file?")) {
          return false;
        }
        resetLive();
      }
      activeTab = next;
      var liveActive = next === "live";
      livePanel.hidden = !liveActive;
      uploadPanel.hidden = liveActive;
      liveTab.setAttribute("aria-selected", String(liveActive));
      uploadTab.setAttribute("aria-selected", String(!liveActive));
      liveTab.tabIndex = liveActive ? 0 : -1;
      uploadTab.tabIndex = liveActive ? -1 : 0;
      if (liveActive) resetLive();
      return true;
    }

    liveTab.addEventListener("click", function () { switchTab("live"); });
    uploadTab.addEventListener("click", function () { switchTab("upload"); });
    [liveTab, uploadTab].forEach(function (tab) {
      tab.addEventListener("keydown", function (event) {
        if (tabsLocked()) return;
        var next;
        if (event.key === "Home") next = "live";
        else if (event.key === "End") next = "upload";
        else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          next = activeTab === "live" ? "upload" : "live";
        } else return;
        event.preventDefault();
        if (switchTab(next)) (next === "live" ? liveTab : uploadTab).focus();
      });
    });

    /* ---- camera --------------------------------------------------------- */
    async function startCamera() {
      if (activeTab !== "live" || tabsLocked() || cameraPending || leaving) return;
      hideCameraError();

      if (stream && stream.active) {
        recordButton.disabled = false;
        if (state === "off") setState("idle");
        return;
      }

      var problem = supportProblem();
      if (problem) {
        placeholder.hidden = true;
        placeholderSpinner.hidden = true;
        livePreview.hidden = true;
        controlsStart.hidden = true;
        recordButton.disabled = true;
        showCameraError(problem);
        return;
      }

      placeholder.hidden = false;
      placeholderSpinner.hidden = false;
      placeholderText.textContent = "Requesting camera and microphone access…";
      livePreview.hidden = true;
      controlsStart.hidden = true;
      recordButton.disabled = true;

      var request = ++cameraRequest;
      cameraPending = true;
      var candidate;
      try {
        candidate = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: true
        });
      } catch (error) {
        if (request !== cameraRequest || leaving || activeTab !== "live") return;
        cameraPending = false;
        stream = null;
        placeholder.hidden = false;
        placeholderText.textContent = "Camera is off";
        placeholderSpinner.hidden = true;
        setState("off");
        recordButton.disabled = true;
        showCameraError(cameraErrorMessage(error));
        return;
      }

      // A permission answer may arrive after the user switches tabs or leaves.
      if (request !== cameraRequest || leaving || activeTab !== "live") {
        candidate.getTracks().forEach(function (track) { track.stop(); });
        return;
      }
      stream = candidate;

      /* If the camera or microphone ends on its own (unplugged, permission
         revoked, ...), show a friendly message instead of freezing silently. */
      stream.getTracks().forEach(function (track) {
        track.addEventListener("ended", onTrackEnded);
      });

      livePreview.srcObject = stream;
      try {
        await livePreview.play();
      } catch (error) {
        /* Muted previews normally autoplay; if not, the user can still record. */
      }

      if (request !== cameraRequest || leaving || activeTab !== "live" || !stream) return;
      cameraPending = false;
      placeholder.hidden = true;
      placeholderSpinner.hidden = true;
      setState("idle");
      recordButton.disabled = false;
      setupMeter(stream);
    }

    function onTrackEnded() {
      /* cleanup() clears "stream" before stopping tracks, so reaching here means
         the camera or microphone stopped by itself. */
      if (!stream) return;
      releaseCamera();

      if (recorder && recorder.state === "recording") {
        stopRecording(); /* keep what was recorded and show the review screen */
      } else if (state === "idle" || state === "off") {
        setState("off");
        recordButton.disabled = true;
        livePreview.hidden = true;
        placeholder.hidden = false;
        placeholderSpinner.hidden = true;
        placeholderText.textContent = "Camera is off";
        showCameraError("Your camera or microphone stopped working. Check that it is still connected, then try again.");
      }
    }

    /* ---- MediaRecorder helpers ------------------------------------------ */
    function pickMimeType() {
      if (typeof window.MediaRecorder.isTypeSupported !== "function") return "";
      var candidates = [
        "video/webm;codecs=vp9,opus",
        "video/webm;codecs=vp8,opus",
        "video/webm",
        "video/mp4"
      ];
      for (var i = 0; i < candidates.length; i += 1) {
        if (window.MediaRecorder.isTypeSupported(candidates[i])) return candidates[i];
      }
      return "";
    }

    function clearTimers() {
      if (timerInterval !== null) {
        window.clearInterval(timerInterval);
        timerInterval = null;
      }
      if (autoStopTimeout !== null) {
        window.clearTimeout(autoStopTimeout);
        autoStopTimeout = null;
      }
    }

    /* Timer display: "00:00" -> "01:00" (minutes:seconds), plus the progress line. */
    function updateTimer() {
      if (!recorder || state !== "recording") return;
      var elapsedMs = Date.now() - recordingStart;
      if (elapsedMs >= MAX_SECONDS * 1000) {
        timer.textContent = UI.formatClock(MAX_SECONDS);
        progressFill.style.width = "100%";
        stopRecording();
        return;
      }
      timer.textContent = UI.formatClock(Math.floor(elapsedMs / 1000));
      progressFill.style.width = Math.min(100, (elapsedMs / (MAX_SECONDS * 1000)) * 100) + "%";
      /* Gently warn when the microphone has been quiet for the first few seconds. */
      if (elapsedMs > 3500 && analyser && loudestLevel < 8) {
        micWarning.hidden = false;
      }
    }

    function startRecording() {
      if (activeTab !== "live" || uploading || state !== "idle" || !stream) return;

      hideCameraError();
      UI.hideError(uploadError);
      discardRecording();

      var mimeType = pickMimeType();
      try {
        recorder = mimeType
          ? new window.MediaRecorder(stream, { mimeType: mimeType })
          : new window.MediaRecorder(stream);
      } catch (error) {
        try {
          recorder = new window.MediaRecorder(stream);
        } catch (fallbackError) {
          recorder = null;
          showCameraError("Recording could not start in this browser. Please use a recent version of Chrome or Edge.");
          return;
        }
      }

      chunks = [];
      recorder.addEventListener("dataavailable", function (event) {
        if (event.data && event.data.size > 0) chunks.push(event.data);
      });
      recorder.addEventListener("stop", onRecorderStop);
      recorder.addEventListener("error", function () {
        showCameraError("Something went wrong while recording. Please try again.");
      });

      recordingStart = Date.now();
      timer.textContent = "00:00";
      progressFill.style.width = "0%";
      loudestLevel = 0;
      micWarning.hidden = true;

      try {
        recorder.start();
      } catch (error) {
        recorder = null;
        showCameraError("Recording could not start. Close other apps that use the camera, then try again.");
        return;
      }

      setState("recording");

      /* Update the timer display a few times a second and stop at 60 seconds. */
      timerInterval = window.setInterval(updateTimer, 200);
      autoStopTimeout = window.setTimeout(stopRecording, MAX_SECONDS * 1000);
    }

    function stopRecording() {
      if (!recorder || recorder.state !== "recording") return;
      recordedDuration = Math.min((Date.now() - recordingStart) / 1000, MAX_SECONDS);
      clearTimers();
      timer.textContent = UI.formatClock(recordedDuration);
      recorder.stop(); /* fires dataavailable, then "stop" -> onRecorderStop */
    }

    function onRecorderStop(event) {
      if (event && event.currentTarget !== recorder) return;
      clearTimers();

      var mimeType = (recorder && recorder.mimeType) || (chunks[0] && chunks[0].type) || "video/webm";
      recorder = null;

      if (leaving) {
        /* The page is closing; do not build a preview or object URL. */
        chunks = [];
        return;
      }

      var blob = new Blob(chunks, { type: mimeType });
      chunks = [];

      if (!blob || blob.size === 0) {
        recordedBlob = null;
        setState("idle");
        recordButton.disabled = !stream;
        showCameraError("Something went wrong while saving your recording. Please try again.");
        return;
      }

      recordedBlob = blob;
      showReview();
    }

    /* ---- review (playback) screen ---------------------------------------- */
    function discardPlaybackUrl() {
      if (playbackUrl) {
        window.URL.revokeObjectURL(playbackUrl);
        playbackUrl = "";
      }
    }

    function discardRecording() {
      playbackPreview.pause();
      playbackPreview.removeAttribute("src");
      try {
        playbackPreview.load();
      } catch (error) {
        /* Ignore: the element is reset for the next recording. */
      }
      discardPlaybackUrl();
      recordedBlob = null;
      recordedDuration = 0;
      chunks = [];
      minDurationHint.hidden = true;
    }

    function showReview() {
      discardPlaybackUrl();
      playbackUrl = window.URL.createObjectURL(recordedBlob);
      playbackPreview.src = playbackUrl;

      recordedSummary.textContent =
        "Recorded " + UI.formatClock(recordedDuration) + " (" + recordedDuration.toFixed(1) + " seconds)";

      var longEnough = recordedDuration >= MIN_SECONDS;
      analyseButton.disabled = !longEnough;
      startOverButton.disabled = false;
      minDurationHint.hidden = longEnough;
      UI.hideError(uploadError);

      setState("review");
    }

    function startOver() {
      if (state === "uploading") return;

      UI.hideError(uploadError);
      discardRecording();
      timer.textContent = "00:00";
      hideCameraError();

      if (stream && stream.active) {
        setState("idle");
        recordButton.disabled = false;
      } else {
        /* The camera stopped earlier (for example the device was unplugged). */
        stream = null;
        setState("idle");
        recordButton.disabled = true;
        startCamera();
      }
    }

    /* ---- upload & analysis ------------------------------------------------ */
    function sizeLabel(bytes) {
      return (bytes / (1024 * 1024)).toFixed(2) + " MB";
    }

    function fileProblem(file) {
      if (!file || !file.size) return "Choose a non-empty audio or video file.";
      if (file.size > MAX_FILE_BYTES) return "That recording is too large. The maximum size is 200 MB.";
      if (!UPLOAD_EXTENSIONS.test(file.name || "")) {
        return "Use an MP3, WAV, M4A, MP4, MOV or WebM recording.";
      }
      return "";
    }

    function showSelectedFile() {
      var error = selectedFile ? fileProblem(selectedFile) : "";
      fileInfo.textContent = selectedFile
        ? selectedFile.name + " (" + sizeLabel(selectedFile.size) + ")"
        : "No file selected";
      uploadAnalyseButton.disabled = !selectedFile || Boolean(error) || uploading;
      uploadClearButton.disabled = !selectedFile || uploading;
      if (error) UI.showError(externalUploadError, error);
      else UI.hideError(externalUploadError);
    }

    function setExternalBusy(busy, message) {
      uploading = busy;
      fileInput.disabled = busy || state === "recording";
      uploadAnalyseButton.disabled = busy || !selectedFile || Boolean(selectedFile && fileProblem(selectedFile));
      uploadClearButton.disabled = busy || !selectedFile;
      updateTabLock();
      externalUploadStatus.hidden = !busy;
      externalUploadStatus.textContent = busy ? (message || "Uploading and analysing your recording…") : "";
    }

    async function submitFile(file, filename) {
      var error = fileProblem({ name: filename, size: file.size });
      if (error) throw new Error(error);
      var formData = new window.FormData();
      formData.append("video", file, filename);
      var session = await API.createSession(formData);
      if (!session || session.id === undefined || session.id === null) {
        throw new Error("The server returned an unexpected response. Please try again.");
      }
      /* A failed analysis still stores the recording: the report explains why
         and provides protected playback when media_url is available. */
      window.location.href = "report.html?id=" + encodeURIComponent(session.id);
    }

    async function analyseSelectedFile() {
      if (activeTab !== "upload" || uploading || state === "recording" || !selectedFile) return;
      UI.hideError(externalUploadError);
      var problem = fileProblem(selectedFile);
      if (problem) return UI.showError(externalUploadError, problem);
      setExternalBusy(true, "Uploading " + selectedFile.name + " for analysis…");
      try {
        await submitFile(selectedFile, selectedFile.name);
      } catch (error) {
        UI.showError(externalUploadError, error.message || "Could not upload your recording.");
        setExternalBusy(false);
      }
    }

    fileInput.addEventListener("change", function () {
      selectedFile = fileInput.files && fileInput.files.length ? fileInput.files[0] : null;
      showSelectedFile();
    });
    uploadClearButton.addEventListener("click", function () {
      if (uploading) return;
      fileInput.value = "";
      selectedFile = null;
      showSelectedFile();
    });
    uploadAnalyseButton.addEventListener("click", analyseSelectedFile);

    async function analyse() {
      if (activeTab !== "live" || uploading || state !== "review" || !recordedBlob) return;
      if (recordedDuration < MIN_SECONDS) return;

      uploading = true;
      UI.hideError(uploadError);
      playbackPreview.pause();
      analyseButton.disabled = true;
      startOverButton.disabled = true;
      setState("uploading");

      var extension = recordedBlob.type.indexOf("mp4") !== -1 ? "mp4" : "webm";
      try {
        await submitFile(recordedBlob, "talk-" + Date.now() + "." + extension);
      } catch (error) {
        /* Upload/network failure: keep the recorded blob so the user can retry. */
        uploading = false;
        setState("review");
        analyseButton.disabled = false;
        startOverButton.disabled = false;
        UI.showError(
          uploadError,
          error && error.message ? error.message : "Could not upload your recording. Please try again."
        );
      }
    }

    /* ---- leaving the page: always release the camera ---------------------- */
    function cleanup() {
      leaving = true;
      clearTimers();
      teardownMeter();

      if (recorder && recorder.state === "recording") {
        try {
          recorder.stop();
        } catch (error) {
          /* Ignore: the page is going away. */
        }
      }
      recorder = null;

      releaseCamera();

      playbackPreview.pause();
      discardPlaybackUrl();
    }

    window.addEventListener("pagehide", cleanup);

    /* If the browser restores this page from the back/forward cache after the
       camera was stopped, reset it and ask for the camera again. */
    window.addEventListener("pageshow", function (event) {
      if (!event.persisted) return;
      leaving = false;
      setExternalBusy(false);
      resetLive();
      showSelectedFile();
    });

    /* Space starts or stops recording when the focus is not on a control. */
    document.addEventListener("keydown", function (event) {
      if (activeTab !== "live" || uploading || leaving) return;
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key !== " " && event.key !== "Spacebar") return;

      var target = event.target || {};
      var tag = target.tagName ? String(target.tagName).toLowerCase() : "";
      if (tag === "button" || tag === "a" || tag === "input" || tag === "textarea" || tag === "select" || target.isContentEditable) {
        return;
      }

      if (state === "idle" && stream) {
        event.preventDefault();
        startRecording();
      } else if (state === "recording") {
        event.preventDefault();
        stopRecording();
      }
    });

    /* Ask before closing the tab in the middle of a recording. */
    window.addEventListener("beforeunload", function (event) {
      if (state === "recording") {
        event.preventDefault();
        event.returnValue = "";
      }
    });

    /* ---- wire up buttons and start ---------------------------------------- */
    recordButton.addEventListener("click", startRecording);
    stopButton.addEventListener("click", stopRecording);
    startOverButton.addEventListener("click", startOver);
    analyseButton.addEventListener("click", analyse);
    cameraRetry.addEventListener("click", startCamera);
    startCameraButton.addEventListener("click", startCamera);

    setState("off");
  });
})(window, document, navigator);
