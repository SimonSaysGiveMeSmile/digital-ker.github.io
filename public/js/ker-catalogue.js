/* Searchable Digitized Ker Catalogue.
 * Loads public/data/ker-catalogue.json (generated from the PDF) and provides
 * full-text search, filters and per-entry detail with a link to the PDF page.
 * No dependencies. */
(function () {
  'use strict';

  var app = document.getElementById('ker-app');
  if (!app) return;

  var PAGE_SIZE = 40;
  var IMAGE_LINK_LABELS = ['URL BL', 'Digital Bodleian URL', 'Parker on the Web URL', 'Digital Repository URL',
    'Digital Repositories URL', 'Digital rep. URL', 'Digital Rep. URL', 'Manuscript link', 'LP link',
    'BnF URL', 'Digivatlib digital surrogate', 'Medieval Bodleian URL', 'URL'];
  var ROMAN = { 6: 'vi', 7: 'vii', 8: 'viii', 9: 'ix', 10: 'x', 11: 'xi', 12: 'xii', 13: 'xiii', 14: 'xiv' };

  var el = {
    q: document.getElementById('ker-q'),
    city: document.getElementById('ker-city'),
    repo: document.getElementById('ker-repo'),
    cent: document.getElementById('ker-cent'),
    sort: document.getElementById('ker-sort'),
    img: document.getElementById('ker-img'),
    reset: document.getElementById('ker-reset'),
    status: document.getElementById('ker-status'),
    results: document.getElementById('ker-results'),
    more: document.getElementById('ker-more')
  };
  var pdfUrl = app.getAttribute('data-pdf');
  var entries = [];
  var current = [];
  var shown = 0;

  // ---- text helpers -------------------------------------------------------
  function fold(s) {
    // lower-case, strip diacritics, unify a few Old English letter forms
    return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
      .replace(/æ/g, 'ae').replace(/ð/g, 'th').replace(/þ/g, 'th').replace(/ƿ/g, 'w').replace(/[’‘]/g, "'");
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function linkify(escaped) {
    return escaped.replace(/https?:\/\/[^\s<>"']+/g, function (u) {
      var trail = '';
      var m = u.match(/[.,;)\]]+$/);
      if (m) { trail = m[0]; u = u.slice(0, -trail.length); }
      return '<a href="' + u + '" rel="noopener" target="_blank">' + u + '</a>' + trail;
    });
  }
  function paras(text) {
    if (!text) return '';
    return text.split(/\n{2,}/).map(function (p) {
      return '<p>' + linkify(esc(p)).replace(/\n/g, '<br>') + '</p>';
    }).join('');
  }
  function highlight(text, terms) {
    // Match on a folded copy (so "aelfric" finds "Ælfric"), map the hits back to
    // the original characters, then escape piecewise so a highlight can never cut
    // through an HTML entity.
    text = String(text == null ? '' : text);
    var folded = '', map = [];
    for (var c = 0; c < text.length; c++) {
      var f = fold(text[c]);
      for (var k = 0; k < f.length; k++) { folded += f[k]; map.push(c); }
    }
    var ranges = [];
    terms.forEach(function (t) {
      if (t.length < 2) return;
      var from = 0, i;
      while ((i = folded.indexOf(t, from)) !== -1) {
        ranges.push([map[i], map[i + t.length - 1] + 1]);
        from = i + t.length;
      }
    });
    if (!ranges.length) return esc(text);
    ranges.sort(function (x, y) { return x[0] - y[0]; });
    var out = '', pos = 0;
    ranges.forEach(function (r) {
      if (r[0] < pos) return;
      out += esc(text.slice(pos, r[0])) + '<mark>' + esc(text.slice(r[0], r[1])) + '</mark>';
      pos = r[1];
    });
    return out + esc(text.slice(pos));
  }
  function dateHtml(e, t) {
    // date_parts keeps superscripts the PDF sets (s. xi<sup>1</sup>); fall back to the flat text
    if (!e.date_parts) return highlight(e.date, t);
    return e.date_parts.map(function (p) {
      return p[1] && p[0].trim() ? '<sup>' + esc(p[0]) + '</sup>' : highlight(p[0], t);
    }).join('');
  }
  function kerLabel(e) {
    return e.ker_number != null ? String(e.ker_number) + (e.ker_suffix || '') : e.item_number_printed;
  }
  function hasImages(e) {
    var l = e.links || {};
    return IMAGE_LINK_LABELS.some(function (k) {
      return l[k] && /https?:\/\//.test(l[k]) && !/no access/i.test(l[k]);
    });
  }

  // ---- data -----------------------------------------------------------------
  function prepare(list) {
    list.forEach(function (e) {
      var linkText = Object.keys(e.links || {}).map(function (k) { return k + ' ' + e.links[k]; }).join(' ');
      e._hay = fold([
        'ker ' + kerLabel(e), e.item_number_printed, e.shelfmark, e.shelfmark_notes, e.date,
        e.medieval_provenance, e.title, e.dimensions, e.ker_description, e.corrigenda,
        e.post_medieval_provenance, e.gl_bibliography, e.parker_bibliography, e.other_text, linkText
      ].join(' \u0001 '));
      e._img = hasImages(e);
    });
    return list;
  }

  function fillSelect(select, values, labeller) {
    var keep = select.value;
    while (select.options.length > 1) select.remove(1);
    values.forEach(function (v) {
      var o = document.createElement('option');
      o.value = v[0];
      o.textContent = (labeller ? labeller(v[0]) : v[0]) + ' (' + v[1] + ')';
      select.appendChild(o);
    });
    select.value = keep;
    if (select.value !== keep) select.value = '';
  }
  function counts(list, fn) {
    var m = {};
    list.forEach(function (e) {
      [].concat(fn(e)).forEach(function (v) { if (v !== '' && v != null) m[v] = (m[v] || 0) + 1; });
    });
    return Object.keys(m).map(function (k) { return [k, m[k]]; });
  }
  function buildFacets() {
    var cities = counts(entries, function (e) { return e.city; }).sort(function (a, b) {
      var oa = a[0].indexOf('Other') === 0, ob = b[0].indexOf('Other') === 0;
      if (oa !== ob) return oa ? 1 : -1;
      return a[0].localeCompare(b[0]);
    });
    fillSelect(el.city, cities);
    var cents = counts(entries, function (e) { return e.centuries || []; })
      .sort(function (a, b) { return a[0] - b[0]; });
    fillSelect(el.cent, cents, function (c) { return 's. ' + (ROMAN[c] || c) + ' (' + ordinal(+c) + ' century)'; });
    buildRepoFacet();
  }
  function buildRepoFacet() {
    var city = el.city.value;
    var pool = entries.filter(function (e) { return !city || e.city === city; });
    var repos = counts(pool, function (e) { return e.repository ? (city ? e.repository : e.repository + ', ' + e.city) : ''; })
      .sort(function (a, b) { return a[0].localeCompare(b[0]); });
    // option value is "repository|city" so the same name in two cities stays distinct
    var keep = el.repo.value;
    while (el.repo.options.length > 1) el.repo.remove(1);
    repos.forEach(function (r) {
      var o = document.createElement('option');
      var name = city ? r[0] : r[0].replace(/, [^,]+$/, '');
      var c = city || r[0].replace(/^.*, /, '');
      o.value = name + '|' + c;
      o.textContent = r[0] + ' (' + r[1] + ')';
      el.repo.appendChild(o);
    });
    el.repo.value = keep;
    if (el.repo.value !== keep) el.repo.value = '';
  }
  function ordinal(n) {
    var s = ['th', 'st', 'nd', 'rd'], v = n % 100;
    return n + (s[(v - 20) % 10] || s[v] || s[0]);
  }

  // ---- search ---------------------------------------------------------------
  function terms() {
    return fold(el.q.value).split(/\s+/).filter(Boolean);
  }
  function apply() {
    var t = terms();
    var city = el.city.value, cent = el.cent.value, img = el.img.checked;
    var repo = el.repo.value ? el.repo.value.split('|') : null;
    current = entries.filter(function (e) {
      if (city && e.city !== city) return false;
      if (repo && (e.repository !== repo[0] || e.city !== repo[1])) return false;
      if (cent && (e.centuries || []).indexOf(+cent) === -1) return false;
      if (img && !e._img) return false;
      for (var i = 0; i < t.length; i++) if (e._hay.indexOf(t[i]) === -1) return false;
      return true;
    });
    if (el.sort.value === 'shelf') {
      current.sort(function (a, b) { return a.shelfmark.localeCompare(b.shelfmark) || a.seq - b.seq; });
    } else {
      current.sort(function (a, b) { return a.seq - b.seq; }); // PDF order = Ker order
    }
    el.results.innerHTML = '';
    shown = 0;
    renderMore();
    var n = current.length;
    el.status.innerHTML = n === entries.length
      ? 'Showing all <strong>' + n + '</strong> entries'
      : n === 0
        ? '<strong>No entries match.</strong> Try fewer words or clear a filter.'
        : '<strong>' + n + '</strong> of ' + entries.length + ' entries match';
    el.reset.textContent = 'Clear search and filters';
    el.reset.hidden = !filtersActive();
    writeHash();
  }

  function filtersActive() {
    return !!(el.q.value.trim() || el.city.value || el.repo.value || el.cent.value || el.img.checked ||
      el.sort.value !== 'ker');
  }

  function snippet(e, t) {
    if (!t.length) return '';
    var fields = [e.ker_description, e.corrigenda, e.post_medieval_provenance, e.gl_bibliography,
      e.parker_bibliography, e.shelfmark_notes, e.other_text];
    for (var i = 0; i < fields.length; i++) {
      var f = fields[i];
      if (!f) continue;
      var raw = f.replace(/\s+/g, ' ');
      var pos = fold(raw).indexOf(t[0]);
      if (pos !== -1) {
        // fold() can lengthen the string slightly (æ -> ae), so the window is approximate
        var start = Math.max(0, pos - 80);
        if (start > 0) { var sp = raw.indexOf(' ', start); if (sp !== -1 && sp < pos) start = sp + 1; }
        var s = raw.slice(start, start + 220);
        return (start > 0 ? '… ' : '') + highlight(s, t) + (start + 220 < raw.length ? ' …' : '');
      }
    }
    return '';
  }

  function linkList(links) {
    var keys = Object.keys(links || {});
    if (!keys.length) return '';
    return '<dl class="ker-links">' + keys.map(function (k) {
      return '<dt>' + esc(k) + '</dt><dd>' + linkify(esc(links[k])) + '</dd>';
    }).join('') + '</dl>';
  }

  function section(title, body) {
    return body ? '<h4>' + esc(title) + '</h4>' + body : '';
  }

  function renderEntry(e, t) {
    var li = document.createElement('li');
    li.className = 'ker-entry';
    li.id = 'ker-' + e.seq;
    var pages = e.pdf_page_start === e.pdf_page_end ? 'p. ' + e.pdf_page_start
      : 'pp. ' + e.pdf_page_start + '–' + e.pdf_page_end;
    var pdfLink = '<a class="ker-pdf" href="' + esc(pdfUrl) + '#page=' + e.pdf_page_start +
      '" target="_blank" rel="noopener">PDF ' + pages + '<span class="ker-sr"> (opens the PDF at this entry)</span></a>';
    var sn = snippet(e, t);
    var meta = [];
    if (e.date) meta.push('<dt>Date</dt><dd>' + dateHtml(e, t) + '</dd>');
    if (e.medieval_provenance) meta.push('<dt>Provenance</dt><dd>' + highlight(e.medieval_provenance, t) + '</dd>');
    var printedNote = e.item_number_printed !== kerLabel(e)
      ? '<p class="ker-small">Item number as printed: “' + esc(e.item_number_printed) + '”</p>' : '';
    var detail =
      printedNote +
      (e.shelfmark_notes ? '<p class="ker-small">' + esc(e.shelfmark_notes) + '</p>' : '') +
      (e.dimensions ? '<p><span class="ker-k">Dimensions</span>' + esc(e.dimensions) + '</p>' : '') +
      section('Ker’s Description' + (e.description_note ? ' (' + e.description_note + ')' : ''), paras(e.ker_description)) +
      section('Corrigenda', paras(e.corrigenda)) +
      section('Catalogues and Links', linkList(e.links)) +
      section('Post-medieval Provenance', paras(e.post_medieval_provenance)) +
      section('Gneuss and Lapidge Bibliography', paras(e.gl_bibliography)) +
      section('Parker on the Web Bibliography', paras(e.parker_bibliography)) +
      section('Other text', paras(e.other_text)) +
      section('Cross-references from Ker’s place headings', paras((e.index_crossrefs || []).join('\n'))) +
      '';
    li.innerHTML =
      '<article aria-labelledby="ker-h-' + e.seq + '">' +
      '<h3 class="ker-head" id="ker-h-' + e.seq + '"><span class="ker-num"><span class="ker-num-k">Ker</span> ' +
      esc(kerLabel(e)) + '</span> ' +
      '<span class="ker-shelf">' + highlight(e.shelfmark || '(no shelfmark)', t) + '</span></h3>' +
      (e.title ? '<p class="ker-title">' + highlight(e.title, t) + '</p>' : '') +
      (meta.length ? '<dl class="ker-meta">' + meta.join('') + '</dl>' : '') +
      (sn ? '<p class="ker-snippet">' + sn + '</p>' : '') +
      '<details><summary><span class="ker-open-label">Full entry</span><span class="ker-sr"> for Ker ' +
      esc(kerLabel(e)) + '</span></summary>' +
      '<div class="ker-detail">' + detail + '</div></details>' +
      '<p class="ker-actions">' + pdfLink + '<a href="#ker=' + e.seq + '">Link to this entry</a></p>' +
      '</article>';
    return li;
  }

  function renderMore() {
    var t = terms();
    var frag = document.createDocumentFragment();
    var end = Math.min(current.length, shown + PAGE_SIZE);
    for (var i = shown; i < end; i++) frag.appendChild(renderEntry(current[i], t));
    el.results.appendChild(frag);
    shown = end;
    el.more.hidden = shown >= current.length;
    el.more.textContent = 'Show more (' + (current.length - shown) + ' remaining)';
  }

  // ---- URL state ------------------------------------------------------------
  var writing = false;
  function writeHash() {
    var p = new URLSearchParams();
    if (el.q.value) p.set('q', el.q.value);
    if (el.city.value) p.set('city', el.city.value);
    if (el.repo.value) p.set('repo', el.repo.value);
    if (el.cent.value) p.set('cent', el.cent.value);
    if (el.img.checked) p.set('img', '1');
    if (el.sort.value !== 'ker') p.set('sort', el.sort.value);
    var h = p.toString();
    writing = true;
    history.replaceState(null, '', h ? '#' + h : location.pathname + location.search);
    writing = false;
  }
  function readHash() {
    var p = new URLSearchParams(location.hash.replace(/^#/, ''));
    if (p.get('ker')) return showOne(p.get('ker'));
    el.q.value = p.get('q') || '';
    el.city.value = p.get('city') || '';
    buildRepoFacet();
    el.repo.value = p.get('repo') || '';
    el.cent.value = p.get('cent') || '';
    el.img.checked = p.get('img') === '1';
    el.sort.value = p.get('sort') || 'ker';
    apply();
  }
  function showOne(seq) {
    var e = entries.filter(function (x) { return String(x.seq) === String(seq); })[0];
    if (!e) { apply(); return; }
    current = [e];
    el.results.innerHTML = '';
    shown = 0;
    renderMore();
    var d = el.results.querySelector('details');
    if (d) d.open = true;
    el.status.innerHTML = 'Showing <strong>Ker ' + esc(kerLabel(e)) + '</strong>, one of ' + entries.length + ' entries';
    el.reset.textContent = 'Show all entries';
    el.reset.hidden = false;
    var h = document.getElementById('ker-h-' + e.seq);
    if (h) { h.setAttribute('tabindex', '-1'); h.focus(); }
  }

  // ---- wiring ---------------------------------------------------------------
  var timer;
  el.q.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(apply, 150); });
  el.city.addEventListener('change', function () { buildRepoFacet(); apply(); });
  [el.repo, el.cent, el.sort, el.img].forEach(function (c) { c.addEventListener('change', apply); });
  el.reset.addEventListener('click', function () {
    el.q.value = ''; el.city.value = ''; el.cent.value = ''; el.img.checked = false; el.sort.value = 'ker';
    buildRepoFacet(); el.repo.value = '';
    el.reset.textContent = 'Clear search and filters';
    apply(); el.q.focus();
  });
  el.more.addEventListener('click', function () {
    var first = shown;
    renderMore();
    var h = el.results.children[first] && el.results.children[first].querySelector('h3');
    if (h) { h.setAttribute('tabindex', '-1'); h.focus(); }
  });
  window.addEventListener('hashchange', function () { if (!writing) readHash(); });

  fetch(app.getAttribute('data-src'))
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (doc) {
      entries = prepare(doc.entries);
      buildFacets();
      readHash();
    })
    .catch(function () {
      el.status.textContent = 'The catalogue data could not be loaded. Please use the PDF instead.';
    });
})();
