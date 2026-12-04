/* House check for a deck. Finds its test slides from the markup, so it runs on any deck in this format.
   Usage: NODE_PATH="$(npm root -g)" node tools/check_deck.js <deck_dir> [outdir]
   NOFONTS=1 blocks the Google Fonts requests so the walk runs on the wider local fallback fonts. Run both ways.
   Checks, at five viewports: every slide at its final reveal state for page overflow, clipping inside the slide, body overflow,
   and text sitting under an image; at 1280x720, justified text.
   Then: keys, click, hash, reveals forward and backward, notes, index, reading mode, overview, print media and a print PDF,
   single-word last lines, and that the bottom-bar counter holds one position on every slide and step. Exit 1 on failure. */
const path = require("path"); const fs = require("fs"); const { chromium } = require("playwright");
const ROOT = path.resolve(process.argv[2] || path.join(__dirname, "..")); const URL = "file://" + path.join(ROOT, "index.html");
const OUT = process.argv[3] || path.join(ROOT, "_shots");
const VIEWPORTS = [{ w: 1280, h: 720 }, { w: 1440, h: 900 }, { w: 1920, h: 1080 }, { w: 1024, h: 640 }, { w: 400, h: 800 }];
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch(); const failures = []; const note = (m) => console.log(m);
  const open = async (w, h, opts = {}) => {
    const page = await browser.newPage({ viewport: { width: w, height: h }, ...opts });
    if (process.env.NOFONTS) await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
    page.on("pageerror", (e) => failures.push(`console error at ${w}x${h}: ${e.message}`));
    return page;
  };
  const goSlide = async (page, i) => { await page.evaluate((k) => { location.hash = "#" + k; }, i); await page.waitForTimeout(80); };
  const steps = (page) => page.evaluate(() => parseInt(document.querySelector(".slide.active").getAttribute("data-steps") || "0", 10));
  for (const vp of VIEWPORTS) {
    const page = await open(vp.w, vp.h); await page.goto(URL + "#1"); await page.waitForTimeout(400);
    const n = await page.evaluate(() => document.querySelectorAll(".slide").length); const pos = new Set(); const barH = new Set(); const wraps = new Set();
    for (let i = 1; i <= n; i++) {
      await goSlide(page, i); const st = await steps(page);
      for (let s = 0; s <= st; s++) {
        pos.add(await page.evaluate(() => ["prev", "count", "next"].map((id) => Math.round(document.getElementById(id).getBoundingClientRect().left)).join(",")));
        const bar = await page.evaluate(() => { const c = document.getElementById("count"); const lh = parseFloat(getComputedStyle(c).lineHeight) || 16;
          return { h: Math.round(document.querySelector(".bottombar").getBoundingClientRect().height), wrapped: c.getBoundingClientRect().height > lh * 1.5, label: document.querySelector(".slide.active").getAttribute("data-label") }; });
        barH.add(bar.h); if (bar.wrapped) wraps.add(bar.label);
        if (s < st) { await page.keyboard.press("ArrowRight"); await page.waitForTimeout(40); }
      }
      await page.waitForTimeout(260);
      const r = await page.evaluate(() => { const de = document.documentElement; const s = document.querySelector(".slide.active"); const b = s.querySelector(".body");
        // Seen (visible at this reveal state): no hidden or transparent ancestor up to the slide.
        const seen = (el) => { for (let e = el; e && e !== s.parentElement; e = e.parentElement) { const cs = getComputedStyle(e);
          if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) < 0.05) return false; } return true; };
        // Text set over a picture loses words (one newsroom's deck: "materials" sat under a screenshot).
        const pics = Array.from(s.querySelectorAll("img, video, canvas")).filter((e) => !e.closest(".notes") && seen(e))
          .map((e) => e.getBoundingClientRect()).filter((q) => q.width > 20 && q.height > 20);
        let under = 0; const tw = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
        for (let t = tw.nextNode(); t; t = tw.nextNode()) {
          const el = t.parentElement; if (!t.textContent.trim() || !el || el.closest(".notes, figure, button") || !seen(el)) continue;
          const rg = document.createRange(); rg.selectNodeContents(t);
          for (const ln of rg.getClientRects()) for (const q of pics) {
            if (Math.min(ln.right, q.right) - Math.max(ln.left, q.left) > 2 && Math.min(ln.bottom, q.bottom) - Math.max(ln.top, q.top) > 2) under++; } }
        // Justified text opens rivers at slide measures; every block is set ragged-right.
        const justified = (e) => e && getComputedStyle(e).textAlign.startsWith("justify");
        const just = Array.from(s.querySelectorAll("*")).filter((e) => !e.closest(".notes") && justified(e) && !justified(e.parentElement)).length;
        return { po: de.scrollWidth > de.clientWidth + 1, cl: s.scrollHeight > s.clientHeight + 1, bo: b ? b.scrollHeight - b.clientHeight : 0, under, just }; });
      if (r.po) failures.push(`${vp.w}x${vp.h} slide ${i}: horizontal page overflow`);
      if (r.cl) failures.push(`${vp.w}x${vp.h} slide ${i}: content clipped inside the slide`);
      if (r.bo > 1) failures.push(`${vp.w}x${vp.h} slide ${i}: body overflows by ${r.bo}px`);
      if (r.under) failures.push(`${vp.w}x${vp.h} slide ${i}: ${r.under} line(s) of text sit under an image`);
      if (r.just && vp.w === 1280) failures.push(`slide ${i}: ${r.just} justified text block(s); set them ragged-right`);
      if (vp.w === 1280) await page.screenshot({ path: path.join(OUT, `slide-${String(i).padStart(2, "0")}.png`) });
    }
    if (pos.size !== 1) failures.push(`${vp.w}x${vp.h}: the bottom-bar counter moves (${pos.size} positions)`);
    if (barH.size !== 1) failures.push(`${vp.w}x${vp.h}: the bottom bar changes height (${[...barH].join(", ")} px), which moves the slide`);
    if (wraps.size) failures.push(`${vp.w}x${vp.h}: the slide counter wraps on ${[...wraps].join(", ")}`);
    note(`${vp.w}x${vp.h}: ${n} slides walked`); await page.close();
  }
  const page = await open(1280, 720); await page.goto(URL + "#1"); await page.waitForTimeout(300);
  const state = () => page.evaluate(() => { const s = document.querySelector(".slide.active"); return s.getAttribute("data-label") + ":" + s.getAttribute("data-step"); });
  const map = await page.evaluate(() => Array.from(document.querySelectorAll(".slide")).map((s, i) => ({ i: i + 1, label: s.getAttribute("data-label"), steps: parseInt(s.getAttribute("data-steps") || "0", 10), appx: s.getAttribute("data-section") === "Appendix" })));
  const N = map.length; const stepped = map.find((s) => s.steps >= 2); const deepest = map.reduce((a, b) => (b.steps > a.steps ? b : a), map[0]);
  const divider = map.find((s) => s.appx);
  if (!stepped) failures.push("no slide has two or more reveal states");
  else {
    await goSlide(page, stepped.i); const L = stepped.label;
    await page.keyboard.press("ArrowRight"); if ((await state()) !== `${L}:1`) failures.push(`first reveal on slide ${L} failed: ${await state()}`);
    await page.keyboard.press(" "); if ((await state()) !== `${L}:2`) failures.push(`space did not advance the reveal on ${L}: ${await state()}`);
    for (let k = 2; k < stepped.steps; k++) await page.keyboard.press("ArrowRight");
    const nextLabel = map[stepped.i].label;
    await page.keyboard.press("ArrowRight"); if ((await state()) !== `${nextLabel}:0`) failures.push(`did not move past ${L} after its final reveal: ${await state()}`);
    await page.keyboard.press("ArrowLeft"); if ((await state()) !== `${L}:${stepped.steps}`) failures.push(`backward navigation did not restore the final reveal of ${L}: ${await state()}`);
    await page.keyboard.press("ArrowLeft"); if ((await state()) !== `${L}:${stepped.steps - 1}`) failures.push(`backward step did not return to the previous reveal on ${L}: ${await state()}`);
    await goSlide(page, 1); await goSlide(page, stepped.i); const box = await page.locator("#stage").boundingBox();
    await page.mouse.click(box.x + box.width * 0.8, box.y + box.height * 0.5); if ((await state()) !== `${L}:1`) failures.push("click did not reveal");
    await page.mouse.click(box.x + box.width * 0.1, box.y + box.height * 0.5); if ((await state()) !== `${L}:0`) failures.push("left click did not step back");
  }
  let widows = 0;
  for (let i = 1; i <= N; i++) {
    await goSlide(page, i); await page.waitForTimeout(400);
    widows += await page.evaluate(() => { let hits = 0;
      document.querySelectorAll(".slide.active :is(p, li, td, .x, .did, .res, .t, .v, .r, .sub, h1, h2)").forEach((el) => {
        if (el.closest(".notes")) return; const node = el.lastChild; if (!node || node.nodeType !== 3) return;
        const rg = document.createRange(); rg.selectNodeContents(el); const rects = Array.from(rg.getClientRects()); if (rects.length < 2) return;
        const top = Math.max(...rects.map((x) => Math.round(x.top))); const w = rects.filter((x) => Math.round(x.top) === top).reduce((a, x) => a + x.width, 0);
        const words = (el.textContent || "").trim().split(/\s+/); const probe = document.createElement("span"); probe.style.whiteSpace = "nowrap"; probe.textContent = words[words.length - 1];
        el.appendChild(probe); const pw = probe.getBoundingClientRect().width; probe.remove(); if (w <= pw + 2) hits++; });
      return hits; });
  }
  if (widows) failures.push(`${widows} single-word last lines`);
  await goSlide(page, deepest.i); if ((await state()) !== `${deepest.label}:0`) failures.push(`hash navigation to #${deepest.i} failed`);
  for (let k = 0; k < deepest.steps; k++) await page.keyboard.press("ArrowRight");
  if ((await state()) !== `${deepest.label}:${deepest.steps}`) failures.push(`slide ${deepest.label} did not reach all ${deepest.steps} reveals`);
  await page.keyboard.press("n");
  if (!(await page.evaluate(() => document.querySelector(".app").classList.contains("notes-open") && document.getElementById("notes-content").textContent.length > 40))) failures.push("notes panel did not open with content");
  await page.keyboard.press("n"); await page.keyboard.press("i");
  const idx = await page.evaluate(() => document.querySelector(".app").classList.contains("index-open") && document.querySelectorAll("#index-list li a").length);
  if (idx !== N) failures.push("index did not list every slide: " + idx);
  if (divider) { await page.click(`#index-list a[href="#${divider.i}"]`); if ((await state()) !== `${divider.label}:0`) failures.push("index link did not open the appendix divider: " + (await state())); }
  await page.keyboard.press("i"); await page.keyboard.press("r"); await page.waitForTimeout(300);
  if (!(await page.evaluate(() => document.querySelector(".app").classList.contains("reading") && Array.from(document.querySelectorAll(".rv")).every((e) => getComputedStyle(e).opacity === "1")))) failures.push("reading mode did not show every reveal");
  await page.keyboard.press("r"); await page.keyboard.press("o");
  if (!(await page.evaluate((n) => document.querySelector(".app").classList.contains("overview") && document.querySelectorAll(".slide-cell").length === n, N))) failures.push("overview did not open");
  await page.click(`.slide-cell[data-index='${Math.min(2, N - 1)}']`); if ((await state()) !== `${map[Math.min(2, N - 1)].label}:0`) failures.push("overview click did not select its slide");
  await page.emulateMedia({ media: "print" }); await page.waitForTimeout(400);
  if (!(await page.evaluate(() => Array.from(document.querySelectorAll(".rv")).every((e) => getComputedStyle(e).opacity === "1") && Array.from(document.querySelectorAll(".slide")).every((s) => getComputedStyle(s).display !== "none")))) failures.push("print media leaves reveals hidden or slides undisplayed");
  await page.pdf({ path: path.join(OUT, "deck-print.pdf"), width: "13.333in", height: "7.5in", printBackground: true });
  await page.close(); await browser.close();
  if (failures.length) { console.log("FAILURES:\n- " + failures.join("\n- ")); process.exit(1); }
  console.log("all checks passed; screenshots in " + OUT);
})().catch((e) => { console.error(e); process.exit(2); });
