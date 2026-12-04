/**
 * app.js — StayCovered frontend logic.
 * Tabs: Chat, Exemption Checker, Hours Tracker.
 * Day 1 scaffold: wires up tab switching, language toggle, and backup-badge.
 * Day 5: Exemption Checker — one question per screen, Yes/No/I'm not sure,
 *         calls /api/exempt-questions and /api/check-exempt.
 */

/* global window, document, I18N */

(function () {
  "use strict";

  // ------------------------------------------------------------------ //
  // State                                                               //
  // ------------------------------------------------------------------ //
  let currentLang = localStorage.getItem("lang") || "en";

  // Exemption checker state
  var exemptQuestions = [];
  var exemptAnswers = {};
  var exemptStep = 0; // current question index; -1 = intro; questions.length = result

  // ------------------------------------------------------------------ //
  // i18n helpers                                                        //
  // ------------------------------------------------------------------ //
  function t(key) {
    return (I18N[currentLang] || I18N.en)[key] || key;
  }

  function renderUI() {
    // Update lang attribute on <html>
    document.documentElement.lang = currentLang;

    // Replace text for all data-i18n elements
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      el.textContent = t(key);
    });

    // Replace placeholder for all data-i18n-placeholder elements
    document.querySelectorAll("[data-i18n-placeholder]").forEach(function (el) {
      var key = el.getAttribute("data-i18n-placeholder");
      el.setAttribute("placeholder", t(key));
    });

    // Update toggle label to show the OTHER language
    document.getElementById("lang-label").textContent =
      currentLang === "en" ? "ES" : "EN";

    // Re-render the exemption checker if it has started
    if (exemptStep >= 0 && exemptQuestions.length > 0) {
      renderExemptStep();
    }
    // Re-render the tracker if it is currently visible
    var trackerPanel = document.getElementById("panel-tracker");
    if (trackerPanel && !trackerPanel.classList.contains("hidden")) {
      renderTracker();
    }
  }

  // ------------------------------------------------------------------ //
  // Tab switching                                                       //
  // ------------------------------------------------------------------ //
  function activateTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach(function (btn) {
      var active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".panel").forEach(function (panel) {
      panel.classList.toggle("hidden", !panel.id.endsWith(tabName));
    });

    // Load exemption questions when the tab is first opened
    if (tabName === "exempt" && exemptQuestions.length === 0) {
      loadExemptQuestions();
    }
    // Render (or re-render) the hours tracker when the tab is activated
    if (tabName === "tracker") {
      renderTracker();
    }
  }

  document.querySelectorAll(".tab-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      activateTab(btn.dataset.tab);
    });
  });

  // ------------------------------------------------------------------ //
  // Language toggle                                                     //
  // ------------------------------------------------------------------ //
  document.getElementById("lang-toggle").addEventListener("click", function () {
    currentLang = currentLang === "en" ? "es" : "en";
    localStorage.setItem("lang", currentLang);
    renderUI();
  });

  // ------------------------------------------------------------------ //
  // Backup-badge helper                                                 //
  // ------------------------------------------------------------------ //
  window.StayCovered = window.StayCovered || {};
  window.StayCovered.setBackupMode = function (active) {
    var badge = document.getElementById("backup-badge");
    if (active) {
      badge.removeAttribute("hidden");
    } else {
      badge.setAttribute("hidden", "");
    }
  };

  // ------------------------------------------------------------------ //
  // Chat                                                                //
  // ------------------------------------------------------------------ //
  (function () {
    var form    = document.getElementById("chat-form");
    var input   = document.getElementById("chat-input");
    var msgs    = document.getElementById("chat-messages");
    var sendBtn = form ? form.querySelector("button[type='submit'], .send-btn") : null;

    if (!form || !input || !msgs) { return; }

    form.addEventListener("submit", function (e) {
      e.preventDefault();

      var question = input.value.trim();
      if (!question) { return; }

      // Append user bubble
      var userDiv = document.createElement("div");
      userDiv.className = "chat-msg chat-msg--user";
      userDiv.textContent = question;
      msgs.appendChild(userDiv);

      // Loading line
      var loadDiv = document.createElement("div");
      loadDiv.className = "chat-msg chat-msg--loading";
      loadDiv.textContent = t("loading");
      msgs.appendChild(loadDiv);
      msgs.scrollTop = msgs.scrollHeight;

      // Disable send
      if (sendBtn) { sendBtn.disabled = true; }
      input.value = "";

      fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: question, lang: currentLang }),
      })
        .then(function (res) {
          return res.json().then(function (data) {
            if (!res.ok || typeof data.answer !== "string") {
              throw new Error("chat failed");
            }
            return data;
          });
        })
        .then(function (data) {
          msgs.removeChild(loadDiv);

          // Assistant answer bubble
          var ansDiv = document.createElement("div");
          ansDiv.className = "chat-msg chat-msg--assistant";

          // Answer text — preserve line breaks
          var answerText = data.answer || "";
          var lines = answerText.split("\n");
          lines.forEach(function (line, i) {
            var span = document.createElement("span");
            span.textContent = line;
            ansDiv.appendChild(span);
            if (i < lines.length - 1) {
              ansDiv.appendChild(document.createElement("br"));
            }
          });

          // Citations
          if (data.citations && data.citations.length > 0) {
            var citHead = document.createElement("p");
            citHead.className = "chat-citations-heading";
            citHead.textContent = t("exempt_sources");
            ansDiv.appendChild(citHead);

            var citList = document.createElement("ul");
            citList.className = "citations";
            data.citations.forEach(function (c) {
              var li = document.createElement("li");
              var title = c.title || c.source_id || "";
              if (c.url && /^https?:\/\//i.test(String(c.url))) {
                var a = document.createElement("a");
                a.href = c.url;
                a.textContent = title;
                a.target = "_blank";
                a.rel = "noopener noreferrer";
                li.appendChild(a);
              } else {
                li.appendChild(document.createTextNode(title));
              }
              if (c.page) {
                li.appendChild(document.createTextNode(", p. " + c.page));
              }
              if (c.section) {
                li.appendChild(document.createTextNode(", " + c.section));
              }
              citList.appendChild(li);
            });
            ansDiv.appendChild(citList);
          }

          // Relevance notice
          if (data.relevance_notice) {
            var notice = document.createElement("p");
            notice.className = "chat-relevance-notice";
            notice.textContent = t("chat_relevance_notice");
            ansDiv.appendChild(notice);
          }

          msgs.appendChild(ansDiv);
          msgs.scrollTop = msgs.scrollHeight;

          // Backup mode
          if (window.StayCovered && window.StayCovered.setBackupMode) {
            window.StayCovered.setBackupMode(data.backup_mode === true);
          }
        })
        .catch(function () {
          msgs.removeChild(loadDiv);
          var errDiv = document.createElement("div");
          errDiv.className = "chat-msg chat-msg--error";
          errDiv.textContent = t("error_generic");
          msgs.appendChild(errDiv);
          msgs.scrollTop = msgs.scrollHeight;
        })
        .finally(function () {
          if (sendBtn) { sendBtn.disabled = false; }
        });
    });
  }());

  // ------------------------------------------------------------------ //
  // Exemption Checker                                                   //
  // ------------------------------------------------------------------ //

  /**
   * Fetch questions from the API; on success, show the first question.
   */
  function loadExemptQuestions() {
    var container = document.getElementById("exempt-form-container");
    container.innerHTML = "<p>" + t("loading") + "</p>";

    fetch("/api/exempt-questions")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        exemptQuestions = data.questions || [];
        exemptAnswers = {};
        exemptStep = 0;
        renderExemptStep();
      })
      .catch(function () {
        container.innerHTML = "<p class='error'>" + t("error_generic") + "</p>";
      });
  }

  /**
   * Render the current question card or the result.
   */
  function renderExemptStep() {
    var container = document.getElementById("exempt-form-container");

    // All questions answered → submitted state is handled by submitExempt()
    if (exemptStep >= exemptQuestions.length) {
      return; // result is rendered by submitExempt
    }

    var q = exemptQuestions[exemptStep];
    var questionText = currentLang === "es" ? q.question_es : q.question_en;
    var progress = exemptStep + 1 + " / " + exemptQuestions.length;

    var html =
      '<div class="exempt-card">' +
      '  <p class="exempt-progress">' + progress + "</p>" +
      '  <p class="exempt-question">' + _esc(questionText) + "</p>" +
      '  <div class="exempt-buttons">' +
      '    <button class="exempt-btn" data-answer="yes">' + t("exempt_btn_yes") + "</button>" +
      '    <button class="exempt-btn" data-answer="no">' + t("exempt_btn_no") + "</button>" +
      '    <button class="exempt-btn exempt-btn--unsure" data-answer="not_sure">' +
        t("exempt_btn_not_sure") + "</button>" +
      "  </div>" +
      "</div>";

    container.innerHTML = html;

    container.querySelectorAll(".exempt-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        exemptAnswers[q.id] = btn.dataset.answer;
        exemptStep += 1;
        if (exemptStep >= exemptQuestions.length) {
          submitExempt();
        } else {
          renderExemptStep();
        }
      });
    });
  }

  /**
   * Submit all answers to /api/check-exempt and render the result.
   */
  function submitExempt() {
    var container = document.getElementById("exempt-form-container");
    container.innerHTML = "<p>" + t("exempt_checking") + "</p>";

    fetch("/api/check-exempt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: exemptAnswers, lang: currentLang }),
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        renderExemptResult(data);
      })
      .catch(function () {
        container.innerHTML =
          "<p class='error'>" + t("error_generic") + "</p>" +
          "<button class='exempt-restart-btn'>" + t("exempt_btn_restart") + "</button>";
        container
          .querySelector(".exempt-restart-btn")
          .addEventListener("click", restartExempt);
      });
  }

  /**
   * Render the result card from the /api/check-exempt response.
   */
  function renderExemptResult(data) {
    var container = document.getElementById("exempt-form-container");
    var titleKey = data.exempt
      ? "exempt_result_title_exempt"
      : "exempt_result_title_not_exempt";

    var html =
      '<div class="exempt-result ' + (data.exempt ? "exempt-result--yes" : "exempt-result--no") + '">' +
      "  <h3>" + t(titleKey) + "</h3>" +
      "  <div class='exempt-explanation'>" + _esc(data.explanation) + "</div>";

    // Not-sure notice
    if (data.not_sure_ids && data.not_sure_ids.length > 0) {
      html +=
        '<p class="exempt-not-sure-note">' + t("exempt_not_sure_note") + "</p>";
    }

    // What to bring
    if (data.what_to_bring && data.what_to_bring.length > 0) {
      html += "<h4>" + t("exempt_what_to_bring") + "</h4><ul>";
      data.what_to_bring.forEach(function (item) {
        html += "<li>" + _esc(item) + "</li>";
      });
      html += "</ul>";
    }

    // Citations
    if (data.citations && data.citations.length > 0) {
      html += "<h4>" + t("exempt_sources") + "</h4><ul class='citations'>";
      data.citations.forEach(function (c) {
        html +=
          "<li>" +
          _esc(c.source_id) +
          (c.section ? ", " + _esc(c.section) : "") +
          (c.page ? ", p. " + _esc(c.page) : "") +
          "</li>";
      });
      html += "</ul>";
    }

    // Disclaimer
    html +=
      '<p class="exempt-disclaimer"><strong>' + t("exempt_disclaimer_label") + ":</strong> " +
      _esc(data.disclaimer) + "</p>";

    // Phone
    html +=
      '<p class="exempt-phone">' + t("exempt_phone_label") + " <strong>" +
      _esc(data.phone) + "</strong></p>";

    // Restart button
    html +=
      "<button class='exempt-restart-btn'>" + t("exempt_btn_restart") + "</button>";

    html += "</div>";
    container.innerHTML = html;

    container
      .querySelector(".exempt-restart-btn")
      .addEventListener("click", restartExempt);
  }

  function restartExempt() {
    exemptAnswers = {};
    exemptStep = 0;
    renderExemptStep();
  }

  /** Minimal HTML escaping to prevent injection. */
  function _esc(str) {
    if (!str) { return ""; }
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ------------------------------------------------------------------ //
  // Hours Tracker                                                       //
  // ------------------------------------------------------------------ //

  // ---- Storage keys ----
  var HRS_ENTRIES_KEY = "hrs_entries";
  var HRS_SCHOOL_KEY  = "hrs_school";   // JSON object: {"YYYY-MM": true/false}
  var HRS_EARN_KEY    = "hrs_earnings"; // JSON object: {"YYYY-MM": number|null}

  // ---- Constants (mirror src/hours_logic.py) ----
  var REQUIRED_HOURS     = 80;
  var FEDERAL_MIN_WAGE   = 7.25;
  var EARNINGS_THRESHOLD = FEDERAL_MIN_WAGE * REQUIRED_HOURS; // 580.00
  var REMINDER_DAY       = 24;

  // ---- Tracker UI state ----
  var hrsEditingId = null; // null = adding, string = editing entry id

  // ---- Helpers ----

  function hrsToday() {
    return new Date();
  }

  function hrsCurrentYM() {
    var d = hrsToday();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0");
  }

  function hrsMonthKey(isoDate) {
    return isoDate.slice(0, 7);
  }

  function hrsUUID() {
    // Simple time + random id; no crypto needed
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }

  function hrsLoadEntries() {
    try {
      return JSON.parse(localStorage.getItem(HRS_ENTRIES_KEY) || "[]");
    } catch (_) {
      return [];
    }
  }

  function hrsSaveEntries(entries) {
    localStorage.setItem(HRS_ENTRIES_KEY, JSON.stringify(entries));
  }

  function hrsLoadSchool() {
    try {
      return JSON.parse(localStorage.getItem(HRS_SCHOOL_KEY) || "{}");
    } catch (_) {
      return {};
    }
  }

  function hrsSaveSchool(map) {
    localStorage.setItem(HRS_SCHOOL_KEY, JSON.stringify(map));
  }

  function hrsLoadEarnings() {
    try {
      return JSON.parse(localStorage.getItem(HRS_EARN_KEY) || "{}");
    } catch (_) {
      return {};
    }
  }

  function hrsSaveEarnings(map) {
    localStorage.setItem(HRS_EARN_KEY, JSON.stringify(map));
  }

  function hrsTotalForMonth(entries, ym) {
    return entries
      .filter(function (e) { return hrsMonthKey(e.date) === ym; })
      .reduce(function (s, e) { return s + Number(e.hours); }, 0);
  }

  function hrsShowReminder(today) {
    return today.getDate() >= REMINDER_DAY;
  }

  function hrsMetHours(total) {
    return total >= REQUIRED_HOURS;
  }

  function hrsMetEarnings(earnings) {
    return typeof earnings === "number" && earnings >= EARNINGS_THRESHOLD;
  }

  function hrsMonthMet(total, school, earnings) {
    return hrsMetHours(total) || school === true || hrsMetEarnings(earnings);
  }

  // ---- Render helpers ----

  function hrsTypeLabel(type) {
    if (type === "work")         { return t("hrs_type_work"); }
    if (type === "volunteer")    { return t("hrs_type_volunteer"); }
    if (type === "job_training") { return t("hrs_type_job_training"); }
    return type;
  }

  function hrsStatusText(total, school, earnings) {
    if (school && !hrsMetHours(total)) {
      return { key: "hrs_met_school", met: true };
    }
    if (hrsMetHours(total)) {
      return { key: "hrs_met_hours", met: true };
    }
    if (hrsMetEarnings(earnings)) {
      return { key: "hrs_met_earnings", met: true };
    }
    return { key: "hrs_not_met_detail", met: false };
  }

  // ---- Main render function ----

  function renderTracker() {
    var container = document.getElementById("tracker-container");
    if (!container) { return; }

    var today    = hrsToday();
    var ym       = hrsCurrentYM();
    var entries  = hrsLoadEntries();
    var schoolMap   = hrsLoadSchool();
    var earningsMap = hrsLoadEarnings();

    var school   = schoolMap[ym]   === true;
    var earnings = typeof earningsMap[ym] === "number" ? earningsMap[ym] : null;
    var total    = hrsTotalForMonth(entries, ym);
    var pct      = Math.min(100, (total / REQUIRED_HOURS) * 100);
    var met      = hrsMonthMet(total, school, earnings);
    var status   = hrsStatusText(total, school, earnings);

    // Past months: all months in entries that are NOT the current month
    var allMonths = [];
    var seen = {};
    entries.forEach(function (e) {
      var m = hrsMonthKey(e.date);
      if (!seen[m]) { seen[m] = true; allMonths.push(m); }
    });
    // Also include any month in school or earnings map
    Object.keys(schoolMap).forEach(function (m) {
      if (!seen[m]) { seen[m] = true; allMonths.push(m); }
    });
    Object.keys(earningsMap).forEach(function (m) {
      if (!seen[m]) { seen[m] = true; allMonths.push(m); }
    });
    allMonths.sort();
    var pastMonths = allMonths.filter(function (m) { return m !== ym; });

    // Current month entries (sorted by date desc)
    var curEntries = entries
      .filter(function (e) { return hrsMonthKey(e.date) === ym; })
      .sort(function (a, b) { return b.date.localeCompare(a.date); });

    var html = "";

    // -- Reminder banner --
    if (hrsShowReminder(today)) {
      html +=
        '<div class="hrs-reminder" role="alert">' +
        _esc(t("hrs_reminder_banner")) +
        "</div>";
    }

    // -- Progress bar --
    html +=
      '<div class="hrs-progress-wrap">' +
      '  <div class="hrs-progress-label">' +
      "    <span><strong>" + _esc(t("hrs_this_month")) + "</strong></span>" +
      "    <span>" + total.toFixed(1) + " " + _esc(t("hrs_of_80")) + "</span>" +
      "  </div>" +
      '  <div class="hrs-bar-track">' +
      '    <div class="hrs-bar-fill' + (met ? " hrs-bar-fill--met" : "") + '" style="width:' + pct + '%"></div>' +
      "  </div>" +
      '  <p class="hrs-status-line ' + (status.met ? "hrs-status-line--met" : "hrs-status-line--not") + '">' +
      _esc(t(status.key)) +
      "  </p>" +
      "</div>";

    // -- School / earnings controls --
    html +=
      '<div class="hrs-controls">' +
      '  <div class="hrs-control-row">' +
      '    <label for="hrs-school-sel">' + _esc(t("hrs_school_label")) + "</label>" +
      '    <select id="hrs-school-sel">' +
      '      <option value="no"'  + (school ? "" : " selected") + ">" + _esc(t("hrs_school_no"))  + "</option>" +
      '      <option value="yes"' + (school ? " selected" : "")  + ">" + _esc(t("hrs_school_yes")) + "</option>" +
      "    </select>" +
      "  </div>" +
      '  <div class="hrs-control-row">' +
      '    <label for="hrs-earn-inp">' + _esc(t("hrs_earnings_label")) + "</label>" +
      '    <input id="hrs-earn-inp" class="hrs-earnings-input" type="number" min="0" step="0.01"' +
      '      value="' + (earnings !== null ? earnings : "") + '" />' +
      "  </div>" +
      '  <p class="hrs-earnings-note">' + _esc(t("hrs_earnings_note")) + "</p>" +
      "</div>";

    // -- Download buttons --
    html +=
      '<div class="hrs-downloads">' +
      '  <button class="hrs-dl-btn" id="hrs-btn-csv-month">'  + _esc(t("hrs_download_csv_month"))  + "</button>" +
      '  <button class="hrs-dl-btn" id="hrs-btn-csv-all">'    + _esc(t("hrs_download_csv_all"))    + "</button>" +
      '  <button class="hrs-dl-btn" id="hrs-btn-print">'      + _esc(t("hrs_download_print"))      + "</button>" +
      '  <button class="hrs-dl-btn" id="hrs-btn-ics">'        + _esc(t("hrs_download_ics"))        + "</button>" +
      "</div>";

    // -- Add entry button --
    html +=
      '<button class="hrs-add-btn" id="hrs-add-btn">' + _esc(t("hrs_add_entry")) + "</button>";

    // -- Entry form (shown when adding / editing) --
    if (hrsEditingId !== null) {
      var editing = hrsEditingId === "new"
        ? { id: "", date: ym + "-01", hours: "", type: "work", notes: "" }
        : entries.find(function (e) { return e.id === hrsEditingId; }) || { id: "", date: ym + "-01", hours: "", type: "work", notes: "" };

      html +=
        '<div class="hrs-form" id="hrs-form">' +
        '  <div class="hrs-form-row">' +
        '    <label for="hrs-f-date">' + _esc(t("hrs_date")) + "</label>" +
        '    <input id="hrs-f-date" type="date" value="' + _esc(editing.date) + '" required />' +
        "  </div>" +
        '  <div class="hrs-form-row">' +
        '    <label for="hrs-f-hours">' + _esc(t("hrs_hours")) + "</label>" +
        '    <input id="hrs-f-hours" type="number" min="0.5" max="744" step="0.5" value="' + _esc(String(editing.hours)) + '" required />' +
        "  </div>" +
        '  <div class="hrs-form-row">' +
        '    <label for="hrs-f-type">' + _esc(t("hrs_type")) + "</label>" +
        '    <select id="hrs-f-type">' +
        '      <option value="work"'         + (editing.type === "work"         ? " selected" : "") + ">" + _esc(t("hrs_type_work"))         + "</option>" +
        '      <option value="volunteer"'    + (editing.type === "volunteer"    ? " selected" : "") + ">" + _esc(t("hrs_type_volunteer"))    + "</option>" +
        '      <option value="job_training"' + (editing.type === "job_training" ? " selected" : "") + ">" + _esc(t("hrs_type_job_training")) + "</option>" +
        "    </select>" +
        "  </div>" +
        '  <div class="hrs-form-row">' +
        '    <label for="hrs-f-notes">' + _esc(t("hrs_notes")) + "</label>" +
        '    <textarea id="hrs-f-notes">' + _esc(editing.notes || "") + "</textarea>" +
        "  </div>" +
        '  <div class="hrs-form-actions">' +
        '    <button class="hrs-save-btn" id="hrs-save-btn">'   + _esc(t("hrs_save"))   + "</button>" +
        '    <button class="hrs-cancel-btn" id="hrs-cancel-btn">' + _esc(t("hrs_cancel")) + "</button>" +
        "  </div>" +
        "</div>";
    }

    // -- Entry list --
    html += '<div class="hrs-entry-list">';
    if (curEntries.length === 0) {
      html += '<p class="hrs-no-entries">' + _esc(t("hrs_no_entries")) + "</p>";
    } else {
      curEntries.forEach(function (e) {
        html +=
          '<div class="hrs-entry">' +
          '  <div class="hrs-entry-info">' +
          "    <strong>" + _esc(e.hours) + " h</strong>, " + _esc(hrsTypeLabel(e.type)) +
          '    <div class="hrs-entry-meta">' + _esc(e.date) + (e.notes ? " &bull; " + _esc(e.notes) : "") + "</div>" +
          "  </div>" +
          '  <div class="hrs-entry-actions">' +
          '    <button class="hrs-entry-edit" data-id="' + _esc(e.id) + '">' + _esc(t("hrs_edit")) + "</button>" +
          '    <button class="hrs-entry-del"  data-id="' + _esc(e.id) + '">' + _esc(t("hrs_delete")) + "</button>" +
          "  </div>" +
          "</div>";
      });
    }
    html += "</div>";

    // -- Past months --
    html += '<div class="hrs-past-section">';
    html += "<h3>" + _esc(t("hrs_past_months")) + "</h3>";
    if (pastMonths.length === 0) {
      html += "<p>" + _esc(t("hrs_no_past")) + "</p>";
    } else {
      html +=
        '<table class="hrs-past-table">' +
        "<thead><tr>" +
        "<th>" + _esc(t("hrs_col_month"))    + "</th>" +
        "<th>" + _esc(t("hrs_col_hours"))    + "</th>" +
        "<th>" + _esc(t("hrs_col_school"))   + "</th>" +
        "<th>" + _esc(t("hrs_col_earnings")) + "</th>" +
        "<th>" + _esc(t("hrs_col_status"))   + "</th>" +
        "</tr></thead><tbody>";

      pastMonths.forEach(function (m) {
        var pt  = hrsTotalForMonth(entries, m);
        var ps  = schoolMap[m]   === true;
        var pe  = typeof earningsMap[m] === "number" ? earningsMap[m] : null;
        var pmt = hrsMonthMet(pt, ps, pe);
        var pst = hrsStatusText(pt, ps, pe);
        html +=
          "<tr>" +
          "<td>" + _esc(m) + "</td>" +
          "<td>" + pt.toFixed(1) + "</td>" +
          "<td>" + (ps ? _esc(t("hrs_school_yes")) : "") + "</td>" +
          "<td>" + (pe !== null ? "$" + pe.toFixed(2) : "") + "</td>" +
          '<td class="' + (pmt ? "hrs-past-met" : "hrs-past-not") + '">' + _esc(t(pst.key).split(".")[0]) + "</td>" +
          "</tr>";
      });

      html += "</tbody></table>";
    }
    html += "</div>"; // past-section

    container.innerHTML = html;

    // ---- Wire up events ----

    // School select
    var schoolSel = document.getElementById("hrs-school-sel");
    if (schoolSel) {
      schoolSel.addEventListener("change", function () {
        var map = hrsLoadSchool();
        map[ym] = schoolSel.value === "yes";
        hrsSaveSchool(map);
        renderTracker();
      });
    }

    // Earnings input
    var earnInp = document.getElementById("hrs-earn-inp");
    if (earnInp) {
      earnInp.addEventListener("change", function () {
        var map = hrsLoadEarnings();
        var v = parseFloat(earnInp.value);
        map[ym] = isNaN(v) ? null : v;
        hrsSaveEarnings(map);
        renderTracker();
      });
    }

    // Add button
    var addBtn = document.getElementById("hrs-add-btn");
    if (addBtn) {
      addBtn.addEventListener("click", function () {
        hrsEditingId = "new";
        renderTracker();
      });
    }

    // Save button
    var saveBtn = document.getElementById("hrs-save-btn");
    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        var dateVal  = document.getElementById("hrs-f-date").value;
        var hoursVal = parseFloat(document.getElementById("hrs-f-hours").value);
        var typeVal  = document.getElementById("hrs-f-type").value;
        var notesVal = document.getElementById("hrs-f-notes").value.trim();

        if (!dateVal || isNaN(hoursVal) || hoursVal <= 0) { return; }

        var allEnt = hrsLoadEntries();
        if (hrsEditingId === "new") {
          allEnt.push({ id: hrsUUID(), date: dateVal, hours: hoursVal, type: typeVal, notes: notesVal });
        } else {
          allEnt = allEnt.map(function (e) {
            if (e.id !== hrsEditingId) { return e; }
            return { id: e.id, date: dateVal, hours: hoursVal, type: typeVal, notes: notesVal };
          });
        }
        hrsSaveEntries(allEnt);
        hrsEditingId = null;
        renderTracker();
      });
    }

    // Cancel button
    var cancelBtn = document.getElementById("hrs-cancel-btn");
    if (cancelBtn) {
      cancelBtn.addEventListener("click", function () {
        hrsEditingId = null;
        renderTracker();
      });
    }

    // Edit / delete buttons
    container.querySelectorAll(".hrs-entry-edit").forEach(function (btn) {
      btn.addEventListener("click", function () {
        hrsEditingId = btn.dataset.id;
        renderTracker();
      });
    });
    container.querySelectorAll(".hrs-entry-del").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (!window.confirm(t("hrs_confirm_delete"))) { return; }
        var allEnt = hrsLoadEntries().filter(function (e) { return e.id !== btn.dataset.id; });
        hrsSaveEntries(allEnt);
        if (hrsEditingId === btn.dataset.id) { hrsEditingId = null; }
        renderTracker();
      });
    });

    // ---- Download buttons ----

    var dlCsvMonth = document.getElementById("hrs-btn-csv-month");
    if (dlCsvMonth) {
      dlCsvMonth.addEventListener("click", function () {
        hrsDownloadCSV(hrsLoadEntries(), ym, "hours-" + ym + ".csv");
      });
    }

    var dlCsvAll = document.getElementById("hrs-btn-csv-all");
    if (dlCsvAll) {
      dlCsvAll.addEventListener("click", function () {
        hrsDownloadCSV(hrsLoadEntries(), null, "hours-all.csv");
      });
    }

    var dlPrint = document.getElementById("hrs-btn-print");
    if (dlPrint) {
      dlPrint.addEventListener("click", function () {
        hrsPrintReport(hrsLoadEntries(), ym, school, earnings, total, met, status);
      });
    }

    var dlIcs = document.getElementById("hrs-btn-ics");
    if (dlIcs) {
      dlIcs.addEventListener("click", function () {
        hrsDownloadICS();
      });
    }
  }

  // ---- CSV download ----

  function hrsDownloadCSV(entries, ym, filename) {
    var rows = ym ? entries.filter(function (e) { return hrsMonthKey(e.date) === ym; }) : entries;
    var lines = ["id,date,hours,type,notes"];
    rows.forEach(function (e) {
      lines.push([
        e.id,
        e.date,
        e.hours,
        e.type,
        '"' + (e.notes || "").replace(/"/g, '""') + '"'
      ].join(","));
    });
    hrsTriggerDownload(lines.join("\r\n"), filename, "text/csv");
  }

  // ---- Printable report ----

  function hrsPrintReport(entries, ym, school, earnings, total, met, status) {
    var curEntries = entries
      .filter(function (e) { return hrsMonthKey(e.date) === ym; })
      .sort(function (a, b) { return a.date.localeCompare(b.date); });

    var title = t("hrs_print_title") + " " + ym;
    var rows = "";
    curEntries.forEach(function (e) {
      rows +=
        "<tr>" +
        "<td>" + _esc(e.date) + "</td>" +
        "<td>" + _esc(String(e.hours)) + "</td>" +
        "<td>" + _esc(hrsTypeLabel(e.type)) + "</td>" +
        "<td>" + _esc(e.notes || "") + "</td>" +
        "</tr>";
    });

    var html =
      "<!DOCTYPE html><html><head>" +
      '<meta charset="UTF-8"/>' +
      "<title>" + _esc(title) + "</title>" +
      "<style>" +
      "body{font-family:sans-serif;font-size:12pt;margin:2cm}" +
      "h1{font-size:16pt}" +
      "table{width:100%;border-collapse:collapse;margin:1em 0}" +
      "th,td{text-align:left;padding:4px 8px;border-bottom:1px solid #ccc}" +
      "th{background:#f0f0f0}" +
      ".status{margin:0.5em 0;font-weight:bold}" +
      ".note{font-size:10pt;color:#555;margin-top:1em}" +
      "</style></head><body>" +
      "<h1>" + _esc(title) + "</h1>" +
      "<p>" + _esc(t("hrs_this_month")) + ": <strong>" + total.toFixed(1) + " / 80</strong></p>" +
      '<p class="status">' + _esc(t(status.key)) + "</p>" +
      (school ? "<p>" + _esc(t("hrs_met_school")) + "</p>" : "") +
      (earnings !== null ? "<p>" + _esc(t("hrs_earnings_label")) + ": $" + Number(earnings).toFixed(2) + "</p>" : "") +
      "<table><thead><tr>" +
      "<th>" + _esc(t("hrs_date"))  + "</th>" +
      "<th>" + _esc(t("hrs_hours")) + "</th>" +
      "<th>" + _esc(t("hrs_type"))  + "</th>" +
      "<th>" + _esc(t("hrs_notes")) + "</th>" +
      "</tr></thead><tbody>" + rows + "</tbody></table>" +
      '<p class="note">' + _esc(t("hrs_print_self_note")) + "</p>" +
      '<p class="note">' + _esc(t("hrs_not_legal")) + "</p>" +
      '<p class="note">' + _esc(t("disclaimer")) + "</p>" +
      "</body></html>";

    var blob = new Blob([html], { type: "text/html" });
    var url  = URL.createObjectURL(blob);
    var win  = window.open(url, "_blank");
    if (win) {
      win.addEventListener("load", function () { win.print(); });
    }
  }

  // ---- ICS calendar reminder ----

  function hrsDownloadICS() {
    var now    = hrsToday();
    var year   = now.getFullYear();
    var month  = now.getMonth(); // 0-based
    // 24th of current month and next month
    var d1 = new Date(year, month, 24);
    var d2 = new Date(year, month + 1, 24);
    var e1 = new Date(year, month, 25);
    var e2 = new Date(year, month + 1, 25);

    function fmt(d) {
      return d.getFullYear() +
        String(d.getMonth() + 1).padStart(2, "0") +
        String(d.getDate()).padStart(2, "0");
    }

    var stamp = fmt(now) + "T000000Z";
    var summary = t("hrs_ics_summary");

    var ics =
      "BEGIN:VCALENDAR\r\n" +
      "VERSION:2.0\r\n" +
      "PRODID:-//StayCovered//HoursTracker//EN\r\n" +
      "BEGIN:VEVENT\r\n" +
      "UID:sc-hrs-reminder-1-" + fmt(d1) + "@staycovered\r\n" +
      "DTSTAMP:" + stamp + "\r\n" +
      "DTSTART;VALUE=DATE:" + fmt(d1) + "\r\n" +
      "DTEND;VALUE=DATE:"   + fmt(e1) + "\r\n" +
      "SUMMARY:" + summary + "\r\n" +
      "END:VEVENT\r\n" +
      "BEGIN:VEVENT\r\n" +
      "UID:sc-hrs-reminder-2-" + fmt(d2) + "@staycovered\r\n" +
      "DTSTAMP:" + stamp + "\r\n" +
      "DTSTART;VALUE=DATE:" + fmt(d2) + "\r\n" +
      "DTEND;VALUE=DATE:"   + fmt(e2) + "\r\n" +
      "SUMMARY:" + summary + "\r\n" +
      "END:VEVENT\r\n" +
      "END:VCALENDAR\r\n";

    hrsTriggerDownload(ics, "staycovered-reminder.ics", "text/calendar");
  }

  // ---- Generic download helper ----

  function hrsTriggerDownload(text, filename, mime) {
    var blob = new Blob([text], { type: mime });
    var url  = URL.createObjectURL(blob);
    var a    = document.createElement("a");
    a.href     = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  // ------------------------------------------------------------------ //
  // Boot                                                                //
  // ------------------------------------------------------------------ //
  renderUI();
  activateTab("chat");
})();
