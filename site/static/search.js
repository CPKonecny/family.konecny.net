/* family.konecny.net — search
   One small index (/data/search.json, written by the build) holds everyone's name as the site shows it, every town,
   every source title, and the stories, lines and research questions. It is fetched the first time a search box is
   used and searched in the browser: nothing typed here is sent anywhere. The living are in it by name only, as on
   the rest of the site; children under 18 are not in it. */
(function () {
  'use strict';
  var DATA = null, loading = null;
  var KIND = { line: 'line', story: 'story', research: 'research' };

  function norm(s) { return (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }

  function prep(d) {
    d.people.forEach(function (p) { p.k = norm(p[1] + ' ' + p[4]); p.n = norm(p[1]); });
    d.places.forEach(function (p) { p.k = norm(p[1] + ' ' + p[2]); p.n = norm(p[1]); });
    d.sources.forEach(function (s) { s.k = norm(s[1]); s.n = s.k; });
    d.pages.forEach(function (s) { s.k = norm(s[1]); s.n = s.k; });
    DATA = d;
    return d;
  }
  function load(src) {
    if (DATA) return Promise.resolve(DATA);
    if (!loading) loading = fetch(src, { credentials: 'omit' }).then(function (r) { return r.json(); }).then(prep);
    return loading;
  }

  /* every word typed must be found; a name that starts with the first word, or has it at the start of a word,
     comes before one that merely contains it */
  function score(item, words) {
    var s = 0;
    for (var i = 0; i < words.length; i++) {
      var w = words[i], at = item.k.indexOf(w);
      if (at === -1) return 0;
      s += 1;
      if (item.n.indexOf(w) === 0) s += 4;
      else if (item.n.indexOf(' ' + w) !== -1) s += 3;
      else if (at === 0 || item.k.charAt(at - 1) === ' ') s += 2;
    }
    return s;
  }
  function pick(list, words, limit) {
    var out = [];
    for (var i = 0; i < list.length; i++) { var sc = score(list[i], words); if (sc) out.push([sc, i]); }
    out.sort(function (a, b) { return b[0] - a[0] || a[1] - b[1]; });
    return { total: out.length, rows: out.slice(0, limit).map(function (x) { return list[x[1]]; }) };
  }
  function find(q, lim) {
    var words = norm(q).split(/[\s,]+/).filter(Boolean);
    if (!words.length || !DATA) return null;
    return { people: pick(DATA.people, words, lim[0]), places: pick(DATA.places, words, lim[1]),
             pages: pick(DATA.pages, words, lim[2]), sources: pick(DATA.sources, words, lim[3]) };
  }

  function personRow(p) {
    var c = DATA.colors[p[3]];
    return { href: '/person/' + p[0] + '/', label: p[1], meta: p[5] ? 'living' : p[2], style: c ? '--thread: var(--t-' + c + ')' : '' };
  }
  function placeRow(p) { return { href: '/places/#t-' + p[0], label: p[1], meta: (p[2] ? p[2] + ' · ' : '') + p[3] + (p[3] === 1 ? ' event' : ' events') }; }
  function pageRow(p) { return { href: p[0], label: p[1], meta: KIND[p[2]] || '' }; }
  function sourceRow(s) { return { href: '/source/' + s[0] + '/', label: s[1].length > 90 ? s[1].slice(0, 88) + '…' : s[1], meta: s[2] + (s[2] === 1 ? ' citation' : ' citations') }; }
  var GROUPS = [['people', 'People', personRow], ['places', 'Places', placeRow], ['pages', 'Stories, lines and research', pageRow], ['sources', 'Sources', sourceRow]];

  /* ---- the dropdown under a search box ---- */
  function attach(form, input, list, src) {
    if (!form || !input || !list) return;
    var sel = -1, timer = null;
    function items() { return Array.prototype.slice.call(list.querySelectorAll('li[role="option"]')); }
    function mark(i) {
      var it = items();
      it.forEach(function (li, n) { li.setAttribute('aria-selected', String(n === i)); });
      sel = i;
      if (it[i]) it[i].scrollIntoView({ block: 'nearest' });
    }
    function close() { list.hidden = true; list.innerHTML = ''; sel = -1; input.setAttribute('aria-expanded', 'false'); }
    function draw() {
      var q = input.value.trim();
      if (q.length < 2) { close(); return; }
      var r = find(q, [6, 3, 3, 2]);
      if (!r) { close(); return; }
      var h = '', any = 0;
      GROUPS.forEach(function (g) {
        var part = r[g[0]];
        if (!part.rows.length) return;
        any += part.total;
        h += '<li class="gh" role="presentation">' + g[1] + (part.total > part.rows.length ? ' · ' + part.total : '') + '</li>';
        part.rows.forEach(function (row) {
          var x = g[2](row);
          h += '<li role="option" aria-selected="false"><a href="' + esc(x.href) + '"' + (x.style ? ' style="' + x.style + '"' : '') + '><span>' + esc(x.label) + '</span>' + (x.meta ? '<small>' + esc(x.meta) + '</small>' : '') + '</a></li>';
        });
      });
      if (!any) h = '<li class="gnone" role="presentation">Nothing matches “' + esc(q) + '”. The living are listed by name only, and children under 18 are not listed.</li>';
      else h += '<li class="gall" role="option" aria-selected="false"><a href="/search/?q=' + encodeURIComponent(q) + '"><span>All ' + any + ' results</span><small>Enter</small></a></li>';
      list.innerHTML = h;
      list.hidden = false;
      sel = -1;
      input.setAttribute('aria-expanded', 'true');
    }
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-expanded', 'false');
    input.addEventListener('focus', function () { load(src).then(function () { if (input.value.trim().length > 1) draw(); }).catch(function () {}); });
    input.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () { load(src).then(draw).catch(function () {}); }, 80);
    });
    input.addEventListener('keydown', function (e) {
      var it = items();
      if (e.key === 'ArrowDown' && it.length) { e.preventDefault(); mark(sel + 1 >= it.length ? 0 : sel + 1); }
      else if (e.key === 'ArrowUp' && it.length) { e.preventDefault(); mark(sel <= 0 ? it.length - 1 : sel - 1); }
      else if (e.key === 'Enter' && sel >= 0 && it[sel]) { e.preventDefault(); location.href = it[sel].querySelector('a').getAttribute('href'); }
      else if (e.key === 'Escape') { if (!list.hidden) { e.preventDefault(); close(); } else input.blur(); }
    });
    document.addEventListener('click', function (e) { if (!form.contains(e.target)) close(); });
  }

  var gs = document.getElementById('gs');
  if (gs) {
    var gform = gs.querySelector('.gs-form'), ginput = document.getElementById('gs-q'), opener = gs.querySelector('.gs-open');
    attach(gform, ginput, document.getElementById('gs-results'), gs.getAttribute('data-src'));
    if (opener) {
      opener.addEventListener('click', function (e) {          /* on a phone the box opens under the header */
        if (getComputedStyle(opener).display === 'none') return;
        e.preventDefault();
        var open = gs.classList.toggle('open');
        opener.setAttribute('aria-expanded', String(open));
        if (open) ginput.focus();
      });
    }
    document.addEventListener('keydown', function (e) {        /* "/" goes to the search box, as on most sites */
      var t = e.target, tag = t && t.tagName;
      if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
      if (document.querySelector('.tx')) return;                 /* the tree and the map have their own keys */
      e.preventDefault();
      if (opener && getComputedStyle(opener).display !== 'none' && !gs.classList.contains('open')) opener.click(); else ginput.focus();
    });
  }
  var home = document.querySelector('form[data-gs]');
  if (home) attach(home, home.querySelector('input[type="search"]'), home.querySelector('.gs-results'), home.getAttribute('data-src'));

  /* ---- the search page: everything that matches, in groups ---- */
  var page = document.querySelector('form[data-gs-page]');
  if (page) {
    var pin = page.querySelector('input[type="search"]'), out = document.getElementById('sp-out'), ptimer = null;
    var show = function () {
      var q = pin.value.trim();
      if (q.length < 2) { out.innerHTML = q ? '<p class="muted">Type at least two letters.</p>' : ''; return; }
      var r = find(q, [80, 40, 40, 40]);
      if (!r) return;
      var h = '', any = 0;
      GROUPS.forEach(function (g) {
        var part = r[g[0]];
        if (!part.rows.length) return;
        any += part.total;
        h += '<section class="sp-group"><h2>' + g[1] + ' · ' + part.total + '</h2><ul class="sp-list">';
        part.rows.forEach(function (row) {
          var x = g[2](row);
          h += '<li><a href="' + esc(x.href) + '"' + (x.style ? ' style="' + x.style + '"' : '') + '>' + esc(x.label) + '</a>' + (x.meta ? '<small>' + esc(x.meta) + '</small>' : '') + '</li>';
        });
        h += '</ul>' + (part.total > part.rows.length ? '<p class="muted small">The first ' + part.rows.length + ' of ' + part.total + '. Add a word to narrow it.</p>' : '') + '</section>';
      });
      out.innerHTML = any ? h : '<p class="muted">Nothing matches “' + esc(q) + '”. Living relatives are listed by name only, children under 18 are not listed, and anything marked private in the research database is not on this site.</p>';
    };
    try { var q0 = new URLSearchParams(location.search).get('q'); if (q0) pin.value = q0; } catch (e) {}
    load(page.getAttribute('data-src')).then(show).catch(function () { out.innerHTML = '<p class="muted">The search index could not be loaded. Everyone is also on the <a href="/people/">People</a> page.</p>'; });
    pin.addEventListener('input', function () {
      clearTimeout(ptimer);
      ptimer = setTimeout(function () {
        show();
        try { history.replaceState(null, '', pin.value.trim() ? '?q=' + encodeURIComponent(pin.value.trim()) : location.pathname); } catch (e) {}
      }, 120);
    });
    page.addEventListener('submit', function (e) { e.preventDefault(); show(); });
  }
})();
