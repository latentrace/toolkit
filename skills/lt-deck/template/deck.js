/* Deck runtime: navigation with click reveals, scaling, hash routes, notes, index,
   overview, reading mode, full screen. Plain JS, no dependencies, no network. */
(function () {
  "use strict";
  var STAGE_W = 1280, STAGE_H = 720;
  var app = document.querySelector(".app");
  var viewport = document.querySelector(".viewport");
  var stage = document.querySelector(".stage");
  var slides = Array.prototype.slice.call(stage.querySelectorAll(".slide"));
  var countEl = document.getElementById("count");
  var dotsEl = document.getElementById("stepdots");
  var chapterEl = document.getElementById("chapter");
  var progressEl = document.getElementById("progress");
  var notesPanel = document.getElementById("notes");
  var notesBody = document.getElementById("notes-content");
  var indexPanel = document.getElementById("index");
  var indexList = document.getElementById("index-list");
  var btnPrev = document.getElementById("prev");
  var btnNext = document.getElementById("next");
  var btnNotes = document.getElementById("notes-toggle");
  var btnIndex = document.getElementById("index-toggle");
  var btnFull = document.getElementById("fullscreen");
  var btnOverview = document.getElementById("overview");
  var btnRead = document.getElementById("read-toggle");
  var current = 0, last = -1, overview = false, reading = false;

  slides.forEach(function (s, i) {
    var cell = document.createElement("div");
    cell.className = "slide-cell"; cell.setAttribute("data-index", String(i));
    s.parentNode.insertBefore(cell, s); cell.appendChild(s);
    var n = document.createElement("span"); n.className = "n";
    n.textContent = (s.getAttribute("data-label") || pad(i + 1)) + " " + (s.getAttribute("data-chapter") || "");
    cell.appendChild(n);
    s.setAttribute("aria-hidden", "true");
    s.classList.add("step-0"); s.setAttribute("data-step", "0");
    var li = document.createElement("li");
    if (s.hasAttribute("data-section")) {
      var sep = document.createElement("li"); sep.className = "sep"; sep.textContent = s.getAttribute("data-section"); indexList.appendChild(sep);
    }
    var a = document.createElement("a"); a.href = "#" + (i + 1);
    var sp = document.createElement("span"); sp.textContent = s.getAttribute("data-label") || pad(i + 1);
    a.appendChild(sp); a.appendChild(document.createTextNode(s.getAttribute("data-chapter") || ""));
    li.appendChild(a); indexList.appendChild(li);
  });

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function stepsOf(s) { return parseInt(s.getAttribute("data-steps") || "0", 10); }
  function stepOf(s) { return parseInt(s.getAttribute("data-step") || "0", 10); }
  function setStep(s, k) {
    var max = stepsOf(s); if (k < 0) k = 0; if (k > max) k = max;
    for (var i = 0; i <= 3; i++) s.classList.remove("step-" + i);
    s.classList.add("step-" + k); s.setAttribute("data-step", String(k));
  }
  function fit() {
    var pad = 32, w = viewport.clientWidth - pad, h = viewport.clientHeight - pad;
    if (w <= 0 || h <= 0) return;
    document.documentElement.style.setProperty("--scale", String(Math.min(w / STAGE_W, h / STAGE_H)));
    document.documentElement.style.setProperty("--read-scale", String(Math.min(1, (viewport.clientWidth - 48) / STAGE_W)));
  }
  function render() {
    if (last !== -1 && last !== current && !overview && !reading) {
      var prevSlide = slides[last]; prevSlide.classList.add("leaving");
      setTimeout(function () { prevSlide.classList.remove("leaving"); }, 200);
    }
    last = current;
    slides.forEach(function (s, i) { var on = i === current; s.classList.toggle("active", on); s.setAttribute("aria-hidden", on ? "false" : "true"); });
    Array.prototype.forEach.call(stage.querySelectorAll(".slide-cell"), function (c, i) { c.classList.toggle("current", i === current); });
    Array.prototype.forEach.call(indexList.querySelectorAll("li"), function (li) { var a = li.querySelector("a"); li.classList.toggle("current", !!a && a.getAttribute("href") === "#" + (current + 1)); });
    var s = slides[current];
    countEl.textContent = (s.getAttribute("data-label") || pad(current + 1)) + " / " + slides.length;
    var max = stepsOf(s), k = stepOf(s), dots = "";
    for (var i = 1; i <= max; i++) dots += '<i class="' + (i <= k ? "on" : "") + '"></i>';
    dotsEl.innerHTML = dots;
    chapterEl.textContent = s.getAttribute("data-chapter") || "";
    progressEl.style.width = (((current + 1) / slides.length) * 100) + "%";
    btnPrev.disabled = current === 0 && k === 0;
    btnNext.disabled = current === slides.length - 1 && k >= max;
    var notes = s.querySelector(".notes");
    notesBody.innerHTML = notes ? notes.innerHTML : "<p>No notes for this slide.</p>";
    var hash = "#" + (current + 1);
    if (location.hash !== hash) { try { history.replaceState(null, "", hash); } catch (e) { location.hash = hash; } }
  }
  function goTo(i, keepStep) {
    if (i < 0) i = 0; if (i > slides.length - 1) i = slides.length - 1;
    current = i; if (!keepStep) setStep(slides[current], 0); render();
  }
  function next() {
    var s = slides[current];
    if (stepOf(s) < stepsOf(s)) { setStep(s, stepOf(s) + 1); render(); return; }
    if (current < slides.length - 1) goTo(current + 1);
  }
  function prev() {
    var s = slides[current];
    if (stepOf(s) > 0) { setStep(s, stepOf(s) - 1); render(); return; }
    if (current > 0) { current -= 1; setStep(slides[current], stepsOf(slides[current])); render(); }
  }
  function readHash() {
    var m = /^#(\d{1,2})$/.exec(location.hash || "");
    if (m) { var n = parseInt(m[1], 10) - 1; if (n >= 0 && n < slides.length) return n; }
    return 0;
  }
  function togglePanel(name, force) {
    var open = typeof force === "boolean" ? force : !app.classList.contains(name + "-open");
    app.classList.remove("notes-open", "index-open");
    if (open) app.classList.add(name + "-open");
    btnNotes.setAttribute("aria-pressed", app.classList.contains("notes-open") ? "true" : "false");
    btnIndex.setAttribute("aria-pressed", app.classList.contains("index-open") ? "true" : "false");
    notesPanel.setAttribute("aria-hidden", app.classList.contains("notes-open") ? "false" : "true");
    indexPanel.setAttribute("aria-hidden", app.classList.contains("index-open") ? "false" : "true");
    fit();
  }
  function setMode(mode) {
    overview = mode === "overview"; reading = mode === "reading";
    app.classList.toggle("overview", overview); app.classList.toggle("reading", reading);
    btnOverview.setAttribute("aria-pressed", overview ? "true" : "false");
    btnRead.setAttribute("aria-pressed", reading ? "true" : "false");
    if (overview || reading) {
      slides.forEach(function (s) { s.classList.add("active"); s.classList.remove("leaving"); if (reading) setStep(s, stepsOf(s)); });
      if (reading) { var cell = stage.querySelectorAll(".slide-cell")[current]; if (cell && cell.scrollIntoView) cell.scrollIntoView({ block: "start" }); }
    } else { slides.forEach(function (s) { if (reading === false && overview === false) setStep(s, stepOf(s)); }); render(); }
    fit();
  }
  function toggleFullscreen() {
    var doc = document, el = doc.documentElement;
    if (doc.fullscreenElement) { if (doc.exitFullscreen) doc.exitFullscreen().catch(function () {}); return; }
    if (el.requestFullscreen) el.requestFullscreen().catch(function () { btnFull.textContent = "Full screen unavailable"; });
    else btnFull.textContent = "Full screen unavailable";
  }

  document.addEventListener("keydown", function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var t = e.target; if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
    switch (e.key) {
      case "ArrowRight": case "ArrowDown": case "PageDown": case " ":
        if (overview || reading) setMode("present"); next(); e.preventDefault(); break;
      case "ArrowLeft": case "ArrowUp": case "PageUp":
        if (overview || reading) setMode("present"); prev(); e.preventDefault(); break;
      case "Home": goTo(0); e.preventDefault(); break;
      case "End": goTo(slides.length - 1); e.preventDefault(); break;
      case "f": case "F": toggleFullscreen(); break;
      case "n": case "N": togglePanel("notes"); break;
      case "i": case "I": togglePanel("index"); break;
      case "o": case "O": setMode(overview ? "present" : "overview"); break;
      case "r": case "R": setMode(reading ? "present" : "reading"); break;
      case "Escape":
        if (overview || reading) setMode("present");
        else if (app.classList.contains("notes-open") || app.classList.contains("index-open")) togglePanel("notes", false);
        break;
      default: return;
    }
  });
  stage.addEventListener("click", function (e) {
    var t = e.target; if (t.closest("a, button, .notes")) return;
    if (overview) { var cell = t.closest(".slide-cell"); if (cell) { setMode("present"); goTo(parseInt(cell.getAttribute("data-index"), 10)); } return; }
    if (reading) return;
    var rect = stage.getBoundingClientRect(); var x = (e.clientX - rect.left) / rect.width;
    if (x < 0.25) prev(); else next();
  });
  btnPrev.addEventListener("click", prev); btnNext.addEventListener("click", next);
  btnNotes.addEventListener("click", function () { togglePanel("notes"); });
  btnIndex.addEventListener("click", function () { togglePanel("index"); });
  btnFull.addEventListener("click", toggleFullscreen);
  btnOverview.addEventListener("click", function () { setMode(overview ? "present" : "overview"); });
  btnRead.addEventListener("click", function () { setMode(reading ? "present" : "reading"); });
  document.getElementById("close-notes").addEventListener("click", function () { togglePanel("notes", false); });
  document.getElementById("close-index").addEventListener("click", function () { togglePanel("index", false); });
  indexList.addEventListener("click", function (e) { var a = e.target.closest("a"); if (!a) return; e.preventDefault(); if (overview || reading) setMode("present"); goTo(parseInt(a.getAttribute("href").slice(1), 10) - 1); });
  window.addEventListener("resize", fit);
  window.addEventListener("hashchange", function () { var n = readHash(); if (n !== current) { if (overview || reading) setMode("present"); goTo(n); } });
  document.addEventListener("fullscreenchange", function () { btnFull.textContent = document.fullscreenElement ? "Exit full screen" : "Full screen"; fit(); });

  /* Keep the last two words of each text block together so no line ends on a single word. */
  (function frameSelect() {
    var big = document.getElementById("bigframe"), cap = document.getElementById("bigcap");
    if (!big || !cap) return;
    Array.prototype.forEach.call(document.querySelectorAll(".strip .thumb"), function (b) {
      b.addEventListener("click", function (e) {
        e.stopPropagation();
        big.src = b.getAttribute("data-src"); big.alt = b.getAttribute("data-alt"); cap.textContent = b.getAttribute("data-cap");
        Array.prototype.forEach.call(b.parentNode.querySelectorAll(".thumb"), function (x) { x.classList.toggle("current", x === b); });
      });
    });
  })();
  (function fixWidows() {
    var sel = "p, li, td, .x, .did, .res, .t, .v, .r, .sub, .find, .tr, .og, .ev, .nm";
    Array.prototype.forEach.call(stage.querySelectorAll(sel), function (el) {
      var node = el.lastChild;
      while (node && node.nodeType === 3 && !node.nodeValue.trim()) node = node.previousSibling;
      if (!node || node.nodeType !== 3) return;
      var text = node.nodeValue.replace(/\s+$/, ""); var idx = text.lastIndexOf(" ");
      if (idx < 1 || text.trim().split(/\s+/).length < 3) return;
      var idx2 = text.slice(0, idx).lastIndexOf(" "); var cut = idx2 > 0 ? idx2 : idx;
      var tail = document.createElement("span"); tail.style.whiteSpace = "nowrap"; tail.textContent = text.slice(cut + 1);
      node.nodeValue = text.slice(0, cut + 1); el.insertBefore(tail, node.nextSibling);
    });
  })();

  goTo(readHash()); fit(); setTimeout(fit, 120);
})();
