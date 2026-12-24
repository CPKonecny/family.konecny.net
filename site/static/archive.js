/* family.konecny.net — the archive's filters, a record's page (the outlines on the image, the translation, the way
   to the next record) and the timeline's filters.
   All of it works on what the page already holds: nothing is fetched, and nothing typed or chosen here is sent
   anywhere. Without JavaScript every record and every event is listed in date order, an outline on an image still
   leads to its line, and the translation is still switched by the three choices above the reading. */
(function () {
  'use strict';
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var norm = function (s) { return (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); };
  var store = function (kind, key, val) {            /* sessionStorage / localStorage, where the browser allows it */
    try {
      var st = window[kind];
      if (val === undefined) return st.getItem(key);
      if (val === null) st.removeItem(key); else st.setItem(key, val);
    } catch (e) {}
    return null;
  };
  var query = function () { try { return new URLSearchParams(location.search); } catch (e) { return null; } };
  var address = function (parts) {
    if (!window.history || !history.replaceState) return;
    try { history.replaceState(null, '', location.pathname + (parts.length ? '?' + parts.join('&') : '') + location.hash); } catch (e) {}
  };
  /* A long list opens on its first screenful, with "Show more" under it. What is beyond is on the page all along
     (class "paged"), so nothing is fetched, and with no JavaScript the whole list is simply there. */
  var moreBar = function (after, what, onMore, onAll) {
    var box = document.createElement('p'), b1 = document.createElement('button'), b2 = document.createElement('button'), note = document.createElement('span');
    box.className = 'showmore'; box.hidden = true;
    b1.type = b2.type = 'button'; b2.className = 'alt';
    b1.addEventListener('click', onMore); b2.addEventListener('click', onAll);
    box.appendChild(b1); box.appendChild(b2); box.appendChild(note);
    after.parentNode.insertBefore(box, after.nextSibling);
    return function (shown, total, step) {             /* shown of total are on view; the next press brings step more */
      var left = total - shown;
      box.hidden = left <= 0;
      if (left <= 0) return;
      b1.textContent = 'Show ' + Math.min(step, left) + ' more';
      b2.textContent = 'Show all ' + total;
      b2.hidden = left <= step;
      note.textContent = shown + ' of ' + total + ' ' + what + ' shown';
    };
  };
  var narrow = function () { return window.innerWidth <= 620; };
  /* one row of filter pills: the pressed one is the value; a value from the address counts only if a pill has it */
  var pills = function (bar, state, changed) {
    var groups = {};
    $$('button[data-f]', bar).forEach(function (b) { (groups[b.getAttribute('data-f')] = groups[b.getAttribute('data-f')] || []).push(b); });
    var press = function () {
      Object.keys(groups).forEach(function (g) {
        groups[g].forEach(function (b) { b.setAttribute('aria-pressed', String((state[g] || '') === b.getAttribute('data-v'))); });
      });
    };
    bar.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('button[data-f]');
      if (!b) return;
      state[b.getAttribute('data-f')] = b.getAttribute('data-v');
      press();
      changed();
    });
    return {
      known: function (g, v) { return v && (groups[g] || []).some(function (b) { return b.getAttribute('data-v') === v; }) ? v : ''; },
      press: press, groups: Object.keys(groups)
    };
  };

  /* ================= the gallery ================= */
  var grid = $('#agrid'), abar = $('#afilter');
  if (grid && abar) {
    var cards = $$('.acard', grid), f = { line: '', kind: '', when: '', where: '', 'with': '', lang: '', q: '', sort: 'old', person: '' };
    cards.forEach(function (c, i) { c._i = i; c._y = parseInt(c.getAttribute('data-y'), 10) || null; });
    var count = $('#acount'), empty = $('#aempty'), who = $('#aperson'), box = $('#af-q'), sortSel = $('#af-sort');
    var more = $('#af-more'), onLabel = $('#af-on');
    var total = cards.length;
    var STEP = narrow() ? 12 : 48, limit = STEP, pageKey = 'fk-apage';
    var paging = moreBar(grid, 'records', function () { limit += STEP; page(true); }, function () { limit = Infinity; page(true); });
    var page = function (keep) {                       /* of the records that match, in the order shown: the first `limit` */
      var n = 0;
      $$('.acard', grid).forEach(function (c) {
        if (c.hidden) { c.classList.remove('paged'); return; }
        n++;
        c.classList.toggle('paged', n > limit);
      });
      paging(Math.min(n, limit), n, STEP);
      if (keep) store('sessionStorage', pageKey, JSON.stringify({ at: location.search, n: limit === Infinity ? -1 : limit }));
    };
    var show = function () {
      var words = norm(f.q).split(/\s+/).filter(Boolean), n = 0;
      cards.forEach(function (c) {
        var d = c.dataset, ok = (!f.line || d.l === f.line) && (!f.kind || d.k === f.kind) && (!f.where || d.c === f.where) &&
          (!f.when || (c._y !== null && String(Math.floor(c._y / 100) * 100) === f.when)) &&
          (!f['with'] || d.f.indexOf(f['with']) !== -1) && (!f.lang || (' ' + d.g + ' ').indexOf(' ' + f.lang + ' ') !== -1) &&
          (!f.person || (' ' + d.p + ' ').indexOf(' ' + f.person + ' ') !== -1);
        if (ok && words.length) {
          if (c._t === undefined) c._t = norm(c.textContent);
          for (var i = 0; i < words.length; i++) if (c._t.indexOf(words[i]) === -1) { ok = false; break; }
        }
        c.hidden = !ok;
        if (ok) n++;
      });
      var order = { old: 'oldest first', 'new': 'newest first', az: 'by title' }[f.sort];
      count.innerHTML = n === total ? '<b>' + total + '</b> records, ' + order + '.' : '<b>' + n + '</b> of ' + total + ' records, ' + order + '.';
      empty.hidden = n !== 0;
      var on = ['line', 'kind', 'when', 'where', 'with', 'lang'].filter(function (k) { return f[k]; }).length;
      if (onLabel) onLabel.textContent = on ? on + ' on' : '';
      if (who) {
        who.hidden = !f.person;
        if (f.person) who.innerHTML = 'Records that name <a href="/person/' + f.person + '/">this person</a>. <button type="button" class="linklike" data-all>Show every record</button>';
      }
      page(false);
    };
    var sort = function () {
      var key = f.sort === 'az' ? function (a, b) { return a._az < b._az ? -1 : a._az > b._az ? 1 : a._i - b._i; }
        : f.sort === 'new' ? function (a, b) { return (b._y === null) - (a._y === null) ? (a._y === null) - (b._y === null) : (b._y - a._y) || (b._i - a._i); }
        : function (a, b) { return a._i - b._i; };
      if (f.sort === 'az') cards.forEach(function (c) { if (c._az === undefined) c._az = norm(($('.ac-title', c) || c).textContent); });
      cards.slice().sort(key).forEach(function (c) { grid.appendChild(c); });
      limit = STEP;
    };
    var remember = function () {
      var parts = [];
      ['line', 'kind', 'when', 'where', 'with', 'lang', 'person'].forEach(function (k) { if (f[k]) parts.push(k + '=' + encodeURIComponent(f[k])); });
      if (f.q) parts.push('q=' + encodeURIComponent(f.q));
      if (f.sort !== 'old') parts.push('sort=' + f.sort);
      address(parts);
    };
    var changed = function () { limit = STEP; show(); remember(); store('sessionStorage', pageKey, null); };
    var ap = pills(abar, f, changed);
    var q = query();
    if (q) {
      ap.groups.forEach(function (g) { f[g] = ap.known(g, q.get(g)); });
      if (/^I\d+$/.test(q.get('person') || '')) f.person = q.get('person');
      if (q.get('q')) f.q = q.get('q').slice(0, 80);
      if (q.get('sort') === 'new' || q.get('sort') === 'az') f.sort = q.get('sort');
    }
    box.value = f.q;
    sortSel.value = f.sort;
    var timer = null;
    box.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { f.q = box.value.trim(); changed(); }, 90); });
    sortSel.addEventListener('change', function () { f.sort = sortSel.value; sort(); changed(); });
    var view = function (v) {
      grid.classList.toggle('as-list', v === 'list');
      $$('button[data-view]', abar).forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-view') === v)); });
    };
    abar.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('button[data-view]');
      if (b) { view(b.getAttribute('data-view')); store('localStorage', 'fk-aview', b.getAttribute('data-view')); }
    });
    var clearAll = function () {
      ap.groups.forEach(function (g) { f[g] = ''; });
      f.q = ''; f.person = ''; box.value = '';
      ap.press(); changed();
    };
    document.addEventListener('click', function (e) {
      if (e.target.id === 'aclear' || (e.target.hasAttribute && e.target.hasAttribute('data-all'))) clearAll();
    });
    /* the way through the archive follows the filter: the records shown, in the order shown, go with the visitor */
    grid.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a.ac');
      if (!a) return;
      var ids = $$('.acard', grid).filter(function (c) { return !c.hidden; }).map(function (c) { return $('a.ac', c).getAttribute('href').split('/')[2]; });
      store('sessionStorage', 'fk-aset', ids.length < total ? JSON.stringify({ ids: ids, back: location.search }) : null);
    });
    abar.hidden = false;
    if (more) more.open = window.innerWidth > 620;       /* a phone starts with the pills folded away */
    view(store('localStorage', 'fk-aview') === 'list' ? 'list' : 'grid');
    ap.press();
    if (f.sort !== 'old') sort();
    try {                                              /* back from a record: as many as were on view before */
      var was = JSON.parse(store('sessionStorage', pageKey) || 'null');
      if (was && was.at === location.search) limit = was.n === -1 ? Infinity : Math.max(STEP, +was.n || STEP);
    } catch (e) {}
    show();
  }

  /* ================= one record ================= */
  var art = $('#artifact');
  if (art) {
    /* Czech: ?lang=cs, or the choice made on an earlier record. The reading switches to its Czech translation and
       the labels around it to Czech; the record's own words are never changed. */
    var q2 = query(), want = q2 && q2.get('lang');
    if (want === 'cs' || want === 'en') store('localStorage', 'fk-lang', want === 'cs' ? 'cs' : null);
    var czech = (want || store('localStorage', 'fk-lang')) === 'cs';
    var trCs = $('#tr-cs'), trEn = $('#tr-en');
    if (czech) {
      if (trCs) trCs.checked = true;
      $$('[data-cs]', art).forEach(function (el) { el.setAttribute('data-en', el.textContent); el.textContent = el.getAttribute('data-cs'); });
      art.setAttribute('lang', 'cs');
      $$('h1, .lo, .ar-facts, .uselist, .plist, .ladder, .note, .ar-by, .pfoot, .ar-credit, .phead .span, .eyebrow', art).forEach(function (el) { if (!el.getAttribute('lang')) el.setAttribute('lang', 'en'); });
    }
    if (trCs) trCs.addEventListener('change', function () { store('localStorage', 'fk-lang', 'cs'); });
    if (trEn) trEn.addEventListener('change', function () { store('localStorage', 'fk-lang', null); });

    /* the outlines: a line or a fact lights its outline, an outline lights its line */
    var stage = $('#ar-stage'), canvas = $('#ar-canvas');
    var boxOf = function (r) { return r ? document.getElementById('b-' + r) : null; };
    var lit = [];
    var light = function (r, on) {
      lit.forEach(function (el) { el.classList.remove('on'); });
      lit = [];
      if (!on || !r) return;
      var b = boxOf(r);
      if (b) lit.push(b);
      $$('[data-r="' + r + '"]', $('#reading') || art).forEach(function (el) { lit.push(el); });
      lit.forEach(function (el) { el.classList.add('on'); });
    };
    var intoStage = function (b) {                    /* scroll the image, not the page, to an outline */
      if (!stage || !b) return;
      var s = stage.getBoundingClientRect(), r = b.getBoundingClientRect();
      stage.scrollTo({ top: stage.scrollTop + (r.top - s.top) - (s.height - r.height) / 2, left: stage.scrollLeft + (r.left - s.left) - (s.width - r.width) / 2, behavior: 'smooth' });
    };
    $$('#reading [data-r]').forEach(function (el) {
      var r = el.getAttribute('data-r');
      el.addEventListener('mouseenter', function () { light(r, true); });
      el.addEventListener('mouseleave', function () { light(r, false); });
    });
    art.addEventListener('click', function (e) {
      var see = e.target.closest && e.target.closest('a.ar-see'), b = e.target.closest && e.target.closest('a.ar-box');
      if (see) {
        var r = see.getAttribute('href').slice(3), target = boxOf(r);
        if (!target) return;
        e.preventDefault();
        light(r, true);
        intoStage(target);
        if (stage && stage.getBoundingClientRect().top < 0) stage.scrollIntoView({ block: 'start', behavior: 'smooth' });
      } else if (b) {
        var line = document.getElementById(b.getAttribute('href').slice(1));
        if (!line) return;
        e.preventDefault();
        light(b.getAttribute('data-r'), true);
        line.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    });
    if (canvas) {
      $$('.ar-box', canvas).forEach(function (b) {
        b.addEventListener('mouseenter', function () { light(b.getAttribute('data-r'), true); });
        b.addEventListener('mouseleave', function () { light(b.getAttribute('data-r'), false); });
      });
      var zoom = 1, zbar = $('#ar-zoom'), steps = [1, 1.5, 2, 3, 4];
      var setZoom = function (z) {
        var cx = (stage.scrollLeft + stage.clientWidth / 2) / stage.scrollWidth, cy = (stage.scrollTop + stage.clientHeight / 2) / stage.scrollHeight;
        zoom = z;
        canvas.style.setProperty('--zoom', String(z));
        stage.scrollLeft = cx * stage.scrollWidth - stage.clientWidth / 2;
        stage.scrollTop = cy * stage.scrollHeight - stage.clientHeight / 2;
      };
      if (zbar) {
        zbar.hidden = false;
        zbar.addEventListener('click', function (e) {
          var b = e.target.closest && e.target.closest('button[data-zoom]');
          if (!b) return;
          var i = steps.indexOf(zoom), how = b.getAttribute('data-zoom');
          setZoom(how === 'fit' ? 1 : steps[Math.max(0, Math.min(steps.length - 1, i + (how === 'in' ? 1 : -1)))]);
        });
      }
    }

    /* earlier and later: within the filter the visitor came with, if they came with one */
    var nav = $('.ar-nav', art), id = art.getAttribute('data-id');
    var set = null;
    try { set = JSON.parse(store('sessionStorage', 'fk-aset') || 'null'); } catch (e) { set = null; }
    var at = set && set.ids ? set.ids.indexOf(id) : -1;
    if (nav && at !== -1) {
      var link = function (cls, to, label, before) {
        var old = $('.' + cls, nav), el = document.createElement(to ? 'a' : 'span');
        el.className = cls + (to ? '' : ' off');
        if (to) {
          el.href = '/artifact/' + to + '/';
          el.rel = cls === 'pv' ? 'prev' : 'next';
          el.innerHTML = before ? '<span aria-hidden="true">←</span> ' + label : label + ' <span aria-hidden="true">→</span>';
        }
        old.parentNode.replaceChild(el, old);
      };
      link('pv', set.ids[at - 1], czech ? 'Předchozí' : 'Earlier', true);
      link('nx', set.ids[at + 1], czech ? 'Další' : 'Later', false);
      $('.pos', nav).innerHTML = '<b>' + (at + 1) + '</b> / ' + set.ids.length + (czech ? ' ve výběru' : ' in your selection');
      var back = document.createElement('a');
      back.className = 'back';
      back.href = '/artifacts/' + (/^\?[\w=&%.+-]*$/.test(set.back || '') ? set.back : '');
      back.textContent = czech ? '↑ Zpět na výběr' : '↑ Back to your selection';
      nav.insertBefore(back, nav.firstChild);
    }
    var copy = $('#ar-copy');
    if (copy && navigator.clipboard && navigator.clipboard.writeText) {
      copy.hidden = false;
      copy.addEventListener('click', function () {
        var was = copy.textContent;
        navigator.clipboard.writeText(location.origin + location.pathname + (czech ? '?lang=cs' : '')).then(function () {
          copy.textContent = czech ? 'Zkopírováno' : 'Copied';
          setTimeout(function () { copy.textContent = was; }, 1600);
        }).catch(function () {});
      });
    }
    document.addEventListener('keydown', function (e) {
      var t = e.target, tag = t && t.tagName;
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
      if (stage && t === stage) return;               /* the arrows scroll the image while it has the keys */
      var go = e.key === 'ArrowLeft' ? $('a.pv', art) : e.key === 'ArrowRight' ? $('a.nx', art) : null;
      if (go) { e.preventDefault(); location.href = go.getAttribute('href'); }
    });
    if (location.hash && /^#b-[\w-]+$/.test(location.hash)) {
      var first = document.getElementById(location.hash.slice(1));
      if (first) { light(first.getAttribute('data-r'), true); setTimeout(function () { intoStage(first); }, 60); }
    }
  }

  /* ================= the timeline ================= */
  var tline = $('#tline'), tbar = $('#tfilter');
  if (tline && tbar) {
    var decs = $$('.tdec', tline), t = { line: '', kind: '', mode: 'all', rev: false, sort: 'old' };
    var evs = $$('.tl-ev', tline), tcards = $$('.tl-card', tline), tcount = $('#tcount'), tempty = $('#tempty');
    var revBox = $('#tf-rev'), tsort = $('#tf-sort'), flipped = false, tMore = $('#tf-more'), tOn = $('#tf-on');
    var TSTEP = narrow() ? 40 : 120, tlimit = TSTEP;     /* rows on view; whole decades, so a decade is never cut in two */
    var rowsOf = function (sec) { return $$('li.tl-ev, li.tl-card', sec).filter(function (li) { return !li.hidden; }).length; };
    var tpaging = moreBar(tline, 'events and stories', function () { tlimit += TSTEP; tpage(); }, function () { tlimit = Infinity; tpage(); });
    var tpage = function () {
      var seen = 0, all = 0, full = false;
      decs.forEach(function (sec) {
        if (sec.hidden) { sec.classList.remove('paged'); return; }
        var n = rowsOf(sec);
        all += n;
        sec.classList.toggle('paged', full);
        if (!full) { seen += n; if (seen >= tlimit) full = true; }
      });
      tpaging(seen, all, TSTEP);
    };
    var reveal = function (el) {                       /* a century or a decade that is not on view yet: bring it, and all before it */
      var sec = el && el.closest ? el.closest('.tdec') : null;
      if (!sec || !sec.classList.contains('paged')) return false;
      var need = 0;
      for (var i = 0; i < decs.length; i++) { if (!decs[i].hidden) need += rowsOf(decs[i]); if (decs[i] === sec) break; }
      tlimit = Math.max(tlimit, need);
      tpage();
      return true;
    };
    var toHash = function (hash, smooth) {
      if (!/^#[cd]\d{3,4}$/.test(hash || '')) return;
      var el = document.getElementById(hash.slice(1));
      if (reveal(el) && el.scrollIntoView) el.scrollIntoView(smooth ? { block: 'start', behavior: 'smooth' } : { block: 'start' });
    };
    var tshow = function () {
      var n = 0, c = 0;
      evs.forEach(function (li) {
        var d = li.dataset, ok = t.mode === 'all' && (!t.line || d.l === t.line) && (!t.kind || d.k === t.kind) && (!t.rev || d.r === 'human' || d.r === 'ai');
        li.hidden = !ok;
        if (ok) n++;
      });
      tcards.forEach(function (li) {
        var ok = !t.kind && !t.rev && (!t.line || !li.dataset.l || li.dataset.l === t.line);
        if (t.mode === 'stories') ok = !t.line || !li.dataset.l || li.dataset.l === t.line;
        li.hidden = !ok;
        if (ok) c++;
      });
      decs.forEach(function (sec) {
        sec.hidden = !$$('li.tl-ev, li.tl-card', sec).some(function (li) { return !li.hidden; });
      });
      tcount.textContent = t.mode === 'stories' ? c + (c === 1 ? ' story' : ' stories') : n + (n === 1 ? ' event' : ' events') + (c ? ', ' + c + (c === 1 ? ' story' : ' stories') : '');
      tempty.hidden = n + c !== 0;
      var on = (t.line ? 1 : 0) + (t.kind ? 1 : 0);
      if (tOn) tOn.textContent = on ? on + ' on' : '';
      $$('button[data-mode]', tbar).forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-mode') === t.mode)); });
      tbar.classList.toggle('stories', t.mode === 'stories');
      tpage();
    };
    var flip = function () {                           /* newest first: the decades and the rows within them, turned round */
      var want = t.sort === 'new';
      if (want === flipped) return;
      decs.slice().reverse().forEach(function (sec) {
        var ol = $('ol', sec);
        $$(':scope > li', ol).reverse().forEach(function (li) { ol.appendChild(li); });
        tline.appendChild(sec);
      });
      decs.reverse();
      flipped = want;
    };
    var tremember = function () {
      var parts = [];
      if (t.mode !== 'all') parts.push('show=' + t.mode);
      if (t.line) parts.push('line=' + encodeURIComponent(t.line));
      if (t.kind) parts.push('kind=' + encodeURIComponent(t.kind));
      if (t.rev) parts.push('checked=1');
      if (t.sort !== 'old') parts.push('sort=new');
      address(parts);
    };
    var tchanged = function () { tlimit = TSTEP; tshow(); tremember(); };
    var tp = pills(tbar, t, tchanged);
    var q3 = query();
    if (q3) {
      t.line = tp.known('line', q3.get('line'));
      t.kind = tp.known('kind', q3.get('kind'));
      if (q3.get('show') === 'stories') t.mode = 'stories';
      if (q3.get('checked') === '1') t.rev = true;
      if (q3.get('sort') === 'new') t.sort = 'new';
    }
    revBox.checked = t.rev;
    tsort.value = t.sort;
    tbar.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('button[data-mode]');
      if (b) { t.mode = b.getAttribute('data-mode'); tchanged(); }
    });
    revBox.addEventListener('change', function () { t.rev = revBox.checked; tchanged(); });
    tsort.addEventListener('change', function () { t.sort = tsort.value; flip(); tchanged(); });
    $('#tclear').addEventListener('click', function () { t.line = ''; t.kind = ''; t.rev = false; t.mode = 'all'; revBox.checked = false; tp.press(); tchanged(); });
    tbar.hidden = false;
    if (tMore) tMore.open = window.innerWidth > 620;
    tp.press();
    flip();
    tshow();
    document.addEventListener('click', function (e) {     /* a jump to a century that is further down than what is on view */
      var j = e.target.closest && e.target.closest('a[href^="#c"], a[href^="#d"]');
      if (j) toHash(j.getAttribute('href'), false);
    });
    window.addEventListener('hashchange', function () { toHash(location.hash, false); });
    toHash(location.hash, false);
  }
})();
