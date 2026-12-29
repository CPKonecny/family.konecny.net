/* family.konecny.net — search
   One small index (/data/search.json, written by the build) holds everyone's name as the site shows it, every town,
   every source title, every record in the archive, and the stories, lines and research questions. It is fetched the
   first time a search box is used and searched in the browser: nothing typed here is sent anywhere. The living are
   in it by name only, as on the rest of the site; children under 18 are not in it.

   The box in the header is also the way around the site from the keyboard: ⌘K or Ctrl K opens it from any page (the
   tree and the map included), "/" as before. A first character narrows it: @ people, # places, ! records,
   ? stories, lines and research, > places to go. Arrows move, Enter opens, ⌘ or Ctrl with Enter opens a new tab. */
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
    d.docs = d.docs || [];
    d.docs.forEach(function (s) { s.k = norm(s[1] + ' ' + s[4] + ' ' + s[2] + ' ' + s[3] + ' ' + (s[6] || '')); s.n = norm(s[1]); });
    /* the video overview is listed only where there is one: every page then has the way in at the top of its Menu */
    var how = document.querySelector('a.menu-how');
    var go = how ? GO.concat([['Site overview', 'start here', how.getAttribute('href'), '', 'help guide tour video film watch demo how to use this site begin introduction overview']]) : GO;
    d.go = go.map(function (g) { var r = [g[0], g[1], g[2], g[3]]; r.k = norm(g[0] + ' ' + (g[4] || '')); r.n = norm(g[0]); return r; });
    DATA = d;
    return d;
  }
  /* places to go, for ">": [label, what it is, address, or the name of something to do, more words to find it by] */
  var GO = [
    ['The family tree', 'tree', '/tree/', '', 'ancestors descendants fan chart long view'],
    ['How are we related?', 'tree', '/tree/', '', 'relationship cousin kin this is me'],
    ['Map: where the family was', 'map', '/map/', '', 'places year slider play'],
    ['Lifelines: every life on one scale', 'map', '/map/#lives-1900', '', 'lifespan'],
    ['Timeline: the family, year by year', 'timeline', '/timeline/', '', 'events decades chronology'],
    ['Timeline: the stories only', 'timeline', '/timeline/?show=stories', '', ''],
    ['Documents: the family archive, every record', 'records', '/artifacts/', '', 'artifacts gallery images scans'],
    ['Records from Bohemia and Moravia', 'records', '/artifacts/?where=bohemia-and-moravia', '', 'czech parish register matriky'],
    ['Records with a transcription', 'records', '/artifacts/?with=x', '', 'transcribed read'],
    ['Family stories', 'stories', '/stories/', '', 'military ships villages work cousins'],
    ['Can you help? Open questions', 'research', '/research/#help', '', 'ask brick wall'],
    ['Checks on the data', 'research', '/research/health/', '', 'flagged findings'],
    ['By the numbers', 'numbers', '/numbers/', '', 'crossings longest lives statistics'],
    ['Roots: where we come from', 'roots', '/roots/', '', 'percent nationality ancestry heritage czech german danish english how much'],
    ['Everyone, A to Z', 'people', '/people/', '', 'index list names'],
    ['Family lines, a generation at a time', 'lines', '/lines/', '', 'lineage lineages'],
    ['Sources and places', 'records', '/records/', '', 'citations towns villages evidence'],
    ['How this site works', 'about', '/about/', '', 'tiers review privacy living'],
    ['Česky: vítejte', 'česky', '/cs/', '', 'czech cesky'],
    ['Light theme', 'this device', '', 'light', 'day bright'],
    ['Dark theme', 'this device', '', 'dark', 'night'],
    ['Larger text', 'this device', '', 'larger', 'bigger big font size zoom letters'],
    ['Standard text', 'this device', '', 'standard', 'smaller normal font size letters'],
    ['Print this page', 'this device', '', 'print', 'paper pdf']
  ];
  var DO = {
    light: function () { var b = document.querySelector('[data-theme-set="light"]'); if (b) b.click(); },
    dark: function () { var b = document.querySelector('[data-theme-set="dark"]'); if (b) b.click(); },
    larger: function () { var b = document.querySelector('[data-text-set="xl"]'); if (b) b.click(); },
    standard: function () { var b = document.querySelector('[data-text-set=""]'); if (b) b.click(); },
    print: function () { window.print(); }
  };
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
  var SCOPE = { '@': 'people', '#': 'places', '!': 'docs', '?': 'pages', '>': 'go' };
  /* lim: how many of each to show, in the order people, places, pages, sources, records, places to go.
     A first character that names one kind (@ # ! ? >) searches that kind alone, and shows more of it. */
  function find(q, lim) {
    var only = SCOPE[q.charAt(0)] || '';
    var words = norm(only ? q.slice(1) : q).split(/[\s,]+/).filter(Boolean);
    if (!DATA || (!words.length && only !== 'go')) return null;
    var keys = ['people', 'places', 'pages', 'sources', 'docs', 'go'], out = { only: only };
    keys.forEach(function (k, i) {
      if (only && k !== only) { out[k] = { total: 0, rows: [] }; return; }
      if (!words.length) { out[k] = { total: DATA[k].length, rows: DATA[k].slice(0, 40) }; return; }     /* ">" alone lists them all */
      out[k] = pick(DATA[k], words, only ? Math.max(lim[i] || 0, 12) : (lim[i] || 0));
    });
    return out;
  }

  function personRow(p) {
    var c = DATA.colors[p[3]];
    return { href: '/person/' + p[0] + '/', label: p[1], meta: p[5] ? 'living' : p[2], style: c ? '--thread: var(--t-' + c + ')' : '' };
  }
  function placeRow(p) { return { href: '/places/#t-' + p[0], label: p[1], meta: (p[2] ? p[2] + ' · ' : '') + p[3] + (p[3] === 1 ? ' event' : ' events') }; }
  function pageRow(p) { return { href: p[0], label: p[1], meta: KIND[p[2]] || '' }; }
  function sourceRow(s) { return { href: '/source/' + s[0] + '/', label: s[1].length > 90 ? s[1].slice(0, 88) + '…' : s[1], meta: s[2] + (s[2] === 1 ? ' citation' : ' citations') }; }
  function docRow(d) {
    var seen = d[5].indexOf('t') !== -1 ? 'translated' : d[5].indexOf('x') !== -1 ? 'transcribed' : '';
    /* many records share a title (thirty draft cards): the year and the first person named tell them apart */
    return { href: '/artifact/' + d[0] + '/', label: d[1].length > 74 ? d[1].slice(0, 72) + '…' : d[1], two: true,
             meta: [d[2], d[4] ? d[4].split(', ')[0] : '', d[6], d[3].toLowerCase(), seen].filter(Boolean).join(' · ') };
  }
  function goRow(g) { return { href: g[2] || '#', label: g[0], meta: g[1], act: g[3] || '' }; }
  var GROUPS = [['people', 'People', personRow], ['places', 'Places', placeRow], ['docs', 'Records in the archive', docRow],
                ['pages', 'Stories, lines and research', pageRow], ['sources', 'Sources', sourceRow], ['go', 'Go to', goRow]];
  var HINT = '<li class="ghint" role="presentation">Type a name, a town or a few words. Start with <kbd>@</kbd> for people, <kbd>#</kbd> places, <kbd>!</kbd> records, <kbd>?</kbd> stories and research, <kbd>&gt;</kbd> places to go.</li>';
  function open(a, e) {                          /* a result: something to do here, or a page, in a new tab if asked */
    var act = a.getAttribute('data-act');
    if (act && DO[act]) { DO[act](); return true; }
    if (e && (e.metaKey || e.ctrlKey)) { window.open(a.getAttribute('href'), '_blank', 'noopener'); return true; }
    return !!(window.fkTour && window.fkTour(a.getAttribute('href')));      /* the video overview plays where you are (site.js) */
  }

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
    function hint() { list.innerHTML = HINT; list.hidden = false; sel = -1; input.setAttribute('aria-expanded', 'true'); }
    function draw() {
      var q = input.value.trim(), scoped = !!SCOPE[q.charAt(0)];
      if (q.length < 2 && q !== '>') { if (input._hint && DATA) hint(); else close(); return; }
      var r = find(q, [6, 3, 3, 2, 4, 2]);
      if (!r) { close(); return; }
      var h = '', any = 0;
      GROUPS.forEach(function (g) {
        var part = r[g[0]];
        if (!part.rows.length) return;
        any += part.total;
        h += '<li class="gh" role="presentation">' + g[1] + (part.total > part.rows.length ? ' · ' + part.total : '') + '</li>';
        part.rows.forEach(function (row) {
          var x = g[2](row);
          h += '<li role="option" aria-selected="false"><a href="' + esc(x.href) + '"' + (x.two ? ' class="two"' : '') + (x.act ? ' data-act="' + esc(x.act) + '"' : '') + (x.style ? ' style="' + x.style + '"' : '') + '><span>' + esc(x.label) + '</span>' + (x.meta ? '<small>' + esc(x.meta) + '</small>' : '') + '</a></li>';
        });
      });
      if (!any) h = '<li class="gnone" role="presentation">Nothing matches “' + esc(q) + '”. The living are listed by name only, and children under 18 are not listed.</li>';
      else if (!scoped) h += '<li class="gall" role="option" aria-selected="false"><a href="/search/?q=' + encodeURIComponent(q) + '"><span>All ' + any + ' results</span><small>Enter</small></a></li>';
      list.innerHTML = h;
      list.hidden = false;
      sel = -1;
      input.setAttribute('aria-expanded', 'true');
      if (scoped && any) mark(0);
    }
    input._draw = function () { load(src).then(draw).catch(function () {}); };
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
      else if (e.key === 'Enter' && sel >= 0 && it[sel]) {
        e.preventDefault();
        var a = it[sel].querySelector('a');
        if (open(a, e)) close(); else location.href = a.getAttribute('href');
      }
      else if (e.key === 'Escape') { input._hint = false; if (!list.hidden) { e.preventDefault(); close(); } else input.blur(); }
    });
    list.addEventListener('click', function (e) {          /* something to do here (the theme, print, the video) is not a page to go to */
      var a = e.target.closest && e.target.closest('a[data-act], a[href="/how-to/"]');
      if (a && (a.hasAttribute('data-act') || !(e.metaKey || e.ctrlKey || e.shiftKey)) && open(a)) { e.preventDefault(); close(); }
    });
    document.addEventListener('click', function (e) { if (!form.contains(e.target)) { input._hint = false; close(); } });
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
    var toBox = function (withHint) {
      if (opener && getComputedStyle(opener).display !== 'none' && !gs.classList.contains('open')) opener.click(); else ginput.focus();
      if (withHint) { ginput._hint = true; ginput.select(); ginput._draw(); }
    };
    document.addEventListener('keydown', function (e) {
      var t = e.target, tag = t && t.tagName;
      /* ⌘K or Ctrl K: the search box, from anywhere, the tree and the map included, and from inside another box */
      if ((e.key === 'k' || e.key === 'K') && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) { e.preventDefault(); toBox(true); return; }
      /* "/" goes to the search box, as on most sites */
      if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
      if (document.querySelector('.tx')) return;                 /* the tree and the map have their own keys */
      e.preventDefault();
      toBox(false);
    });
    var kbd = document.getElementById('gs-kbd');             /* the hint in the box, where there is a keyboard to press it on */
    if (kbd && window.matchMedia && matchMedia('(hover: hover) and (pointer: fine)').matches) {
      kbd.textContent = /Mac|iPhone|iPad/.test(navigator.platform || '') ? '⌘K' : 'Ctrl K';
      kbd.hidden = false;
    }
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
      var r = find(q, [80, 40, 40, 40, 80, 10]);
      if (!r) return;
      var h = '', any = 0;
      GROUPS.forEach(function (g) {
        var part = r[g[0]];
        if (!part.rows.length) return;
        any += part.total;
        h += '<section class="sp-group"><h2>' + g[1] + ' · ' + part.total + '</h2><ul class="sp-list">';
        part.rows.forEach(function (row) {
          var x = g[2](row);
          h += '<li' + (x.two ? ' class="two"' : '') + '><a href="' + esc(x.href) + '"' + (x.style ? ' style="' + x.style + '"' : '') + '>' + esc(x.label) + '</a>' + (x.meta ? '<small>' + esc(x.meta) + '</small>' : '') + '</li>';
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
