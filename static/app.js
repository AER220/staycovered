/**
 * app.js — StayCovered frontend logic.
 * Tabs: Chat, Exemption Checker, Hours Tracker.
 * Day 1 scaffold: wires up tab switching, language toggle, and backup-badge.
 * Business logic (API calls, hours tracker, .ics export) added Day 3–6.
 */

/* global window, document, I18N */

(function () {
  "use strict";

  // ------------------------------------------------------------------ //
  // State                                                               //
  // ------------------------------------------------------------------ //
  let currentLang = localStorage.getItem("lang") || "en";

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
  // Backup-badge helper (called by chat code on Day 3)                  //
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
  // Boot                                                                //
  // ------------------------------------------------------------------ //
  renderUI();
  activateTab("chat");
})();
