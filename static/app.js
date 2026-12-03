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
  // Boot                                                                //
  // ------------------------------------------------------------------ //
  renderUI();
  activateTab("chat");
})();
