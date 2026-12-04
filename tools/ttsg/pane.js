// tools/ttsg/pane.js - the browser half of the gazette kit.
//
// Paste the whole file once through the browser tool's javascript call, in the maintainer's signed-in tab at
// https://www.ticaretsicil.gov.tr/view/hizlierisim/ilangoruntuleme.php . It READS ONLY: it runs the
// announcement search (the one form a run may submit), reads the results table, and reads the viewer
// page to find the tmp_gazete PDF path. It never clicks the basket, the feedback form or a download,
// never touches the security-code form, and never types into the sign-in form.
//
//   await TTSG.search({office: TTSG.OFFICES.ISTANBUL, number: '000000', label: 'number 000000'})
//   await TTSG.search({office: TTSG.OFFICES.ISTANBUL, title: 'ORNEK ENERJİ', label: 'title ORNEK ENERJİ'})
//   await TTSG.resolveAll(['<notice guid>', ...])   // stops at the first security code
//
// search() returns {label, office, office_name, number, title, count, at, rows:[{office, regno, title,
// date, issue, page, type, guid}]}; a zero comes back as count 0 with rows []. Save the list of search
// objects as SEARCHES.json and the resolveAll() list as RESOLVED.json for tools/ttsg/ttsg_kit.py, and
// pass `await TTSG.digest(list)` to the kit's --digest so a transcription slip is refused.
//
// THE SECURITY CODE: every request to the viewer issues a new code for the session. When resolveAll()
// returns {captcha: true}, load that notice in ONE tab for the maintainer, then make NO request to the site (no
// search, no resolve) until he says done. A parallel request spoils the code he is typing.
(() => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const TMP = /tmp_gazete\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.pdf/i;

  function form() {
    const box = document.querySelector('#BagliIlan');
    const f = box && box.form;
    if (!f) throw new Error('announcement search form not found: is this the signed-in ilangoruntuleme.php page?');
    return f;
  }

  function rows() {
    return [...document.querySelectorAll('table tbody tr')].map((tr) => {
      const c = [...tr.children].map((td) => clean(td.innerText));
      const a = tr.querySelector('a[href*="pdf_goster"]');
      return {
        office: c[0], regno: c[1], title: c[2], date: c[3], issue: c[4], page: c[5], type: c[6],
        guid: a ? a.getAttribute('href').split('Guid=')[1] : '',
      };
    }).filter((r) => r.guid);
  }

  async function search({office, number = '', title = '', label = ''}) {
    const f = form();
    const sel = f.querySelector('select');
    sel.value = String(office);
    sel.dispatchEvent(new Event('change', {bubbles: true}));
    if (sel.value !== String(office)) throw new Error('office did not set: ' + office);
    const inputs = [...f.querySelectorAll('input[type=text]')];
    inputs[0].value = number;
    inputs[1].value = title;
    document.querySelector('#BagliIlan').checked = false; // the linked-notices option errors (2026-10-09)
    const before = document.querySelector('table tbody') ? document.querySelector('table tbody').innerHTML : null;
    f.querySelector('button[type=submit]').click();
    let count = null;
    for (let i = 0; i < 40; i++) {
      await sleep(250);
      const m = document.body.innerText.match(/\((\d+) Adet\)/);
      const body = document.querySelector('table tbody');
      const err = document.querySelector('.alert-danger');
      if (body && body.innerHTML !== before && m) { count = Number(m[1]); break; }
      if (err && i > 4 && !body) { count = 0; break; }
      if (i > 12 && m && Number(m[1]) === 0) { count = 0; break; }
    }
    const len = document.querySelector('select[name$="_length"]');
    if (len && count && count > 10) {
      len.value = '100';
      len.dispatchEvent(new Event('change', {bubbles: true}));
      await sleep(800);
    }
    const r = count ? rows() : [];
    return {
      label: label || (number ? 'number ' + number : 'title ' + title),
      office: String(office), office_name: clean(sel.options[sel.selectedIndex].text),
      number, title, count: count === null ? r.length : count, at: new Date().toISOString(), rows: r,
    };
  }

  async function resolve(guid) {
    const res = await fetch('/view/hizlierisim/pdf_goster.php?Guid=' + encodeURIComponent(guid), {credentials: 'include'});
    const html = await res.text();
    const m = html.match(TMP);
    if (m) return {guid, tmp: m[0]};
    if (/FormGuvenlikKodu|CaptchaIlan/.test(html)) return {guid, captcha: true};
    return {guid, error: 'no tmp_gazete path (HTTP ' + res.status + ')'};
  }

  async function resolveAll(guids, pauseMs = 1200) {
    const out = [];
    for (const g of guids) {
      const r = await resolve(g);
      out.push(r);
      if (r.captcha || r.error) break; // stop: the next request would spoil the code
      await sleep(pauseMs);
    }
    return out;
  }

  // SHA-256 of JSON.stringify(obj): the keyboard checks the file it wrote against this
  // (ttsg_kit.py --digest), so a GUID mistyped in transcription is refused, not fetched.
  async function digest(obj) {
    const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(obj)));
    return [...new Uint8Array(h)].map((x) => x.toString(16).padStart(2, '0')).join('');
  }

  window.TTSG = {
    OFFICES: {ISTANBUL: '232', ANKARA: '18', IZMIR: '233', ANTALYA: '19', BURSA: '52', KOCAELI: '127', MERSIN: '144'},
    rows, search, resolve, resolveAll, digest,
    viewerUrl: (guid) => location.origin + '/view/hizlierisim/pdf_goster.php?Guid=' + encodeURIComponent(guid),
  };
  return 'TTSG ready: search, resolveAll, viewerUrl';
})();
