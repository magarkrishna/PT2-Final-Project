/*
 * Dashboard page (dashboard.html).
 * Loads GET /api/dashboard/stats and GET /api/sessions, fills the four summary
 * cards, draws a small score-trend chart from the sessions list, and shows the
 * recent sessions list (or the friendly empty state) with All / Done / Failed
 * filters. Everything is computed from the data those two endpoints already
 * return, so no extra requests or backend fields are needed.
 */
(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";

  document.addEventListener("DOMContentLoaded", function () {
    var errorBox = document.getElementById("dashboard-error");
    var retryButton = document.getElementById("dashboard-retry");
    var loading = document.getElementById("dashboard-loading");
    var content = document.getElementById("dashboard-content");
    var greeting = document.getElementById("dashboard-greeting");

    var statTotal = document.getElementById("stat-total");
    var statAverage = document.getElementById("stat-average");
    var statBest = document.getElementById("stat-best");

    var categories = {
      pace: document.getElementById("stat-pace"),
      clarity: document.getElementById("stat-clarity"),
      energy: document.getElementById("stat-energy")
    };
    var categoryBars = {
      pace: document.getElementById("stat-pace-bar"),
      clarity: document.getElementById("stat-clarity-bar"),
      energy: document.getElementById("stat-energy-bar")
    };

    var trendCard = document.getElementById("trend-card");
    var trendChart = document.getElementById("trend-chart");
    var trendMeta = document.getElementById("trend-meta");

    var sessionsList = document.getElementById("sessions-list");
    var sessionsEmpty = document.getElementById("sessions-empty");
    var sessionsCols = document.getElementById("sessions-cols");
    var sessionsFilterEmpty = document.getElementById("sessions-filter-empty");
    var sessionFilters = document.getElementById("session-filters");
    var sessionSearch = document.getElementById("session-search");
    var sessionsPagination = document.getElementById("sessions-pagination");
    var sessionsPrev = document.getElementById("sessions-prev");
    var sessionsNext = document.getElementById("sessions-next");
    var sessionsPageInfo = document.getElementById("sessions-page-info");
    var filterButtons = Array.prototype.slice.call(document.querySelectorAll(".filter-chip"));
    var filterCounts = {
      all: document.querySelector('[data-count="all"]'),
      done: document.querySelector('[data-count="done"]'),
      failed: document.querySelector('[data-count="failed"]')
    };

    var allSessions = [];
    var currentFilter = "all";
    var currentSearch = "";
    var currentPage = 1;
    var PAGE_SIZE = 10;
    var pendingBars = [];

    /* ---- greeting ------------------------------------------------------ */
    function showGreeting() {
      var user = API.getUser();
      if (!greeting || !user || !user.name) return;
      var firstName = String(user.name).trim().split(/\s+/)[0];
      if (firstName) greeting.textContent = "Welcome back, " + firstName;
    }

    /* ---- summary cards ------------------------------------------------ */
    function renderStats(stats) {
      var total = UI.toNumber(stats.total_sessions);
      statTotal.textContent = total === null ? "0" : String(Math.round(total));
      statAverage.textContent = UI.fixed(stats.average_score, 1);
      statBest.textContent = UI.fixed(stats.best_score, 1);

      var averages = stats.subscore_averages && typeof stats.subscore_averages === "object"
        ? stats.subscore_averages
        : {};

      pendingBars = [];
      ["pace", "clarity", "energy"].forEach(function (key) {
        var value = UI.toNumber(averages[key]);
        var bar = categoryBars[key];
        categories[key].textContent = value === null ? "–" : value.toFixed(1);
        bar.className = value === null ? "bar-fill" : "bar-fill " + UI.scoreBand(value);
        bar.style.width = "0%";
        if (value !== null) {
          pendingBars.push({ node: bar, width: Math.max(0, Math.min(100, value)) + "%" });
        }
      });
    }

    function applyBarWidths() {
      pendingBars.forEach(function (item) {
        item.node.style.width = item.width;
      });
    }

    /* ---- score trend chart (inline SVG, plain DOM, no library) ---------- */
    function svgEl(tag, attributes, text) {
      var node = document.createElementNS(SVG_NS, tag);
      if (attributes) {
        Object.keys(attributes).forEach(function (name) {
          node.setAttribute(name, String(attributes[name]));
        });
      }
      if (text !== undefined && text !== null) node.textContent = String(text);
      return node;
    }

    function shortDate(iso) {
      if (!iso) return "";
      var date = new Date(iso);
      if (isNaN(date.getTime())) return "";
      return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
    }

    function renderTrend(sessions) {
      trendChart.textContent = "";

      /* Oldest -> newest by created_at (the API list is newest first), last 8. */
      var done = sessions.filter(function (session) {
        return session && session.status === "done" && UI.toNumber(session.overall_score) !== null;
      }).sort(function (a, b) {
        var timeA = new Date(a.created_at).getTime();
        var timeB = new Date(b.created_at).getTime();
        if (isNaN(timeA) || isNaN(timeB)) return 0;
        return timeA - timeB;
      });
      var points = done.slice(-8);

      if (points.length < 2) {
        trendCard.hidden = true;
        return;
      }

      trendCard.hidden = false;

      /* Build the chart at the container's real pixel width so the labels stay
         readable on phones and the chart uses the full desktop width. */
      var width = Math.max(280, Math.round(trendChart.clientWidth || 640));
      var height = width < 480 ? 150 : 170;
      var padLeft = 36;
      var padRight = 22;
      var padTop = 18;
      var padBottom = 26;
      var plotWidth = width - padLeft - padRight;
      var plotHeight = height - padTop - padBottom;

      function xAt(index) {
        return padLeft + (index * plotWidth) / (points.length - 1);
      }

      function yAt(score) {
        var clamped = Math.max(0, Math.min(100, score));
        return padTop + ((100 - clamped) / 100) * plotHeight;
      }

      var svg = svgEl("svg", {
        viewBox: "0 0 " + width + " " + height,
        role: "img",
        "aria-label": "Score trend for your last " + points.length + " analysed talks"
      });

      /* guides: 100 and 0 solid, 80 and 60 dashed (the score band thresholds) */
      [100, 80, 60, 0].forEach(function (value) {
        var y = yAt(value);
        svg.appendChild(svgEl("line", {
          x1: padLeft,
          x2: width - padRight,
          y1: y,
          y2: y,
          "class": value === 100 || value === 0 ? "trend-grid" : "trend-threshold"
        }));
        svg.appendChild(svgEl("text", {
          x: padLeft - 10,
          y: y + 3.5,
          "text-anchor": "end",
          "class": "trend-axis"
        }, value));
      });

      var coords = points.map(function (session, index) {
        return {
          x: xAt(index),
          y: yAt(UI.toNumber(session.overall_score)),
          score: UI.toNumber(session.overall_score),
          session: session
        };
      });

      svg.appendChild(svgEl("polyline", {
        "class": "trend-line",
        points: coords.map(function (point) {
          return point.x.toFixed(1) + "," + point.y.toFixed(1);
        }).join(" ")
      }));

      var tooltip = UI.el("div", "trend-tooltip");
      tooltip.hidden = true;
      tooltip.setAttribute("role", "tooltip");
      function showTooltip(point) {
        tooltip.textContent = "";
        tooltip.appendChild(UI.el("strong", null, UI.formatDate(point.session.created_at)));
        tooltip.appendChild(UI.el("span", null, "Status: " + (point.session.status === "done" ? "Done" : "Failed")));
        tooltip.appendChild(UI.el("span", null, "Score: " + point.score.toFixed(1) + " / 100"));
        tooltip.appendChild(UI.el("small", null, "Select to open report"));
        tooltip.hidden = false;
        var factor = (svg.getBoundingClientRect().width || width) / width;
        var tooltipWidth = 214;
        tooltip.style.left = Math.max(4, Math.min(trendChart.clientWidth - tooltipWidth - 4, point.x * factor - tooltipWidth / 2)) + "px";
        tooltip.style.top = Math.max(2, point.y * factor - 92) + "px";
      }

      coords.forEach(function (point, index) {
        var latest = index === coords.length - 1;
        var link = svgEl("a", {
          href: "report.html?id=" + encodeURIComponent(point.session.id),
          "class": "trend-point-link",
          "aria-label": "Open report from " + UI.formatDate(point.session.created_at) +
            ", status " + point.session.status + ", score " + point.score.toFixed(1) + " out of 100"
        });
        link.appendChild(svgEl("circle", {
          cx: point.x.toFixed(1), cy: point.y.toFixed(1), r: 13,
          "class": "trend-hit-area"
        }));
        link.appendChild(svgEl("circle", {
          cx: point.x.toFixed(1), cy: point.y.toFixed(1),
          r: latest ? 5 : 3.5,
          "class": "trend-dot" + (latest ? " is-latest" : "")
        }));
        link.addEventListener("pointerenter", function () { showTooltip(point); });
        link.addEventListener("pointerleave", function () { tooltip.hidden = true; });
        link.addEventListener("focus", function () { showTooltip(point); });
        link.addEventListener("blur", function () { tooltip.hidden = true; });
        svg.appendChild(link);
      });

      /* first and last dates under the axis */
      svg.appendChild(svgEl("text", {
        x: padLeft,
        y: height - 6,
        "class": "trend-axis"
      }, shortDate(points[0].created_at)));
      svg.appendChild(svgEl("text", {
        x: width - padRight,
        y: height - 6,
        "text-anchor": "end",
        "class": "trend-axis"
      }, shortDate(points[points.length - 1].created_at)));

      /* call out the latest score next to its dot */
      var last = coords[coords.length - 1];
      var labelX = last.x + 8;
      var labelAnchor = "start";
      if (last.x > width - 70) {
        labelX = last.x - 8;
        labelAnchor = "end";
      }
      svg.appendChild(svgEl("text", {
        x: labelX,
        y: Math.max(last.y - 9, 12),
        "text-anchor": labelAnchor,
        "class": "trend-label"
      }, last.score.toFixed(1)));

      trendChart.appendChild(svg);
      trendChart.appendChild(tooltip);
      trendMeta.textContent = "Last " + points.length + " analysed talks";
      trendCard.hidden = false;
    }

    /* ---- recent sessions + filter chips --------------------------------- */
    function updateFilterCounts() {
      var done = allSessions.filter(function (session) {
        return session && session.status === "done";
      }).length;
      filterCounts.all.textContent = String(allSessions.length);
      filterCounts.done.textContent = String(done);
      filterCounts.failed.textContent = String(allSessions.length - done);
    }

    function setFilter(filter) {
      currentFilter = filter;
      currentPage = 1;
      filterButtons.forEach(function (button) {
        var active = button.getAttribute("data-filter") === filter;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
      });
      renderSessions();
    }

    function renderSessions() {
      sessionsList.textContent = "";

      if (!allSessions.length) {
        sessionsList.hidden = true;
        sessionsCols.hidden = true;
        sessionsFilterEmpty.hidden = true;
        sessionFilters.hidden = true;
        sessionsEmpty.hidden = false;
        sessionsPagination.hidden = true;
        sessionSearch.hidden = true;
        return;
      }

      sessionsEmpty.hidden = true;
      sessionSearch.hidden = false;
      sessionFilters.hidden = false;
      updateFilterCounts();

      var visible = allSessions.filter(function (session) {
        if (currentFilter === "done" && session.status !== "done") return false;
        if (currentFilter === "failed" && session.status === "done") return false;
        if (!currentSearch) return true;
        var searchable = String(session.id) + " " + UI.formatDate(session.created_at) + " " +
          String(session.created_at || "");
        return searchable.toLowerCase().indexOf(currentSearch) !== -1;
      });

      if (!visible.length) {
        sessionsList.hidden = true;
        sessionsCols.hidden = true;
        sessionsFilterEmpty.textContent = currentSearch
          ? "No recordings match your search."
          : currentFilter === "failed"
            ? "No failed sessions. Every session so far has been analysed."
            : "No finished sessions yet.";
        sessionsFilterEmpty.hidden = false;
        sessionsPagination.hidden = true;
        return;
      }

      sessionsFilterEmpty.hidden = true;
      sessionsCols.hidden = false;
      sessionsList.hidden = false;
      var totalPages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
      currentPage = Math.min(currentPage, totalPages);
      sessionsPagination.hidden = totalPages <= 1;
      sessionsPrev.disabled = currentPage <= 1;
      sessionsNext.disabled = currentPage >= totalPages;
      sessionsPageInfo.textContent = "Page " + currentPage + " of " + totalPages +
        " (" + visible.length + " recordings)";

      visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE).forEach(function (session) {
        var status = session && session.status === "done" ? "done" : "failed";
        var scoreValue = UI.toNumber(session ? session.overall_score : null);

        var link = UI.el("a", "session-row");
        link.href = "report.html?id=" + encodeURIComponent(session.id);

        link.appendChild(UI.el("span", "session-date", UI.formatDate(session.created_at)));
        link.appendChild(UI.el("span", "pill pill-" + status, status));

        var score = UI.el("span", "session-score");
        if (scoreValue === null) {
          score.appendChild(UI.el("strong", null, "–"));
        } else {
          score.appendChild(UI.el("strong", null, scoreValue.toFixed(1)));
          score.appendChild(UI.el("span", "session-score-max", "/ 100"));
        }
        link.appendChild(score);

        var chevron = UI.el("span", "session-chevron", "→");
        chevron.setAttribute("aria-hidden", "true");
        link.appendChild(chevron);

        var item = UI.el("li", "session-item");
        item.appendChild(link);
        sessionsList.appendChild(item);
      });
    }

    sessionSearch.addEventListener("input", function () {
      currentSearch = sessionSearch.value.trim().toLowerCase();
      currentPage = 1;
      renderSessions();
    });
    sessionsPrev.addEventListener("click", function () {
      if (currentPage > 1) { currentPage -= 1; renderSessions(); }
    });
    sessionsNext.addEventListener("click", function () {
      currentPage += 1;
      renderSessions();
    });

    filterButtons.forEach(function (button) {
      button.addEventListener("click", function () {
        setFilter(button.getAttribute("data-filter") || "all");
      });
    });

    /* ---- load --------------------------------------------------------- */
    async function loadDashboard() {
      UI.hideError(errorBox);
      retryButton.hidden = true;
      loading.hidden = false;
      content.hidden = true;

      try {
        var results = await Promise.all([API.getDashboardStats(), API.getSessions()]);
        var stats = results[0] && typeof results[0] === "object" ? results[0] : {};
        allSessions = Array.isArray(results[1]) ? results[1] : [];

        renderStats(stats);
        setFilter("all");

        /* Show the content first so the trend chart can measure its real width. */
        content.hidden = false;
        renderTrend(allSessions);

        /* Wait one frame so the bars animate from 0 to their value. */
        window.requestAnimationFrame(function () {
          window.requestAnimationFrame(applyBarWidths);
        });
      } catch (error) {
        UI.showError(
          errorBox,
          error && error.message ? error.message : "Could not load your dashboard. Please try again."
        );
        retryButton.hidden = false;
      } finally {
        loading.hidden = true;
      }
    }

    retryButton.addEventListener("click", loadDashboard);

    showGreeting();
    loadDashboard();
  });
})();
