/* family.konecny.net — the Roots page: where a person's ancestors were born.
   The build works every person's roots out (site/roots.py) and writes them to /data/roots.json; this only shows
   the one asked for: #I0123 a person, #F0045 what a couple's children inherit, otherwise whoever the visitor told
   the tree they are ("This is me"), otherwise the site's starting person. Names go in as text, never as markup. */
(function () {
  'use strict';
  var app = document.querySelector('.rootspage');
  if (!app) return;
  var out = document.getElementById('roots-out'), title = document.getElementById('roots-title'),
      q = document.getElementById('roots-q'), hits = document.getElementById('roots-hits');
  var D = null, list = [], me = null;
  try { me = localStorage.getItem('tx-me'); } catch (e) {}

  var WHY = { na: 'born in North America, with a parent not on record', noplace: 'no birthplace on record',
              unplaced: 'a birthplace that names no country', living: 'living, with a parent not on record' };

  function pct(share) {                               /* the same words as roots.pct() in the build */
    var v = share * 100, twice = v * 2;
    if (v <= 0) return '0%';
    if (v < 1) return 'under 1%';
    if (v >= 99.5 && v < 100) return 'over 99%';
    if (Math.abs(twice - Math.round(twice)) < 1e-6 && Math.round(twice) % 2 === 1) return v.toFixed(1) + '%';
    return Math.floor(v + 0.5) + '%';
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function name(id) { return (D.names[id] || [id])[0]; }
  function plink(id) {
    var a = el('a', 'p', name(id));
    a.href = '/person/' + id + '/';
    return a;
  }
  function fold(s) {
    try { s = s.normalize('NFD').replace(/[\u0300-\u036f]/g, ''); } catch (e) {}
    return s.toLowerCase();
  }

  /* one land: its colour, its share, its name and the people it comes through. label: what to call it when it
     stands alone for its group, "Czech (Bohemia)" */
  function landRow(x, selfId, label) {
    var li = el('li', 'rl-' + x[1]), sw = el('span', 'sw'), thru = el('span', 'rthru');
    sw.setAttribute('aria-hidden', 'true');
    li.appendChild(sw); li.appendChild(el('b', 'rpct', pct(x[2]))); li.appendChild(document.createTextNode(' '));
    li.appendChild(el('span', 'rland', label || x[0])); li.appendChild(document.createTextNode(' '));
    var rows = x[3], total = rows.length + (x[4] || 0);
    if (rows.length === 1 && rows[0][0] === selfId) {
      thru.textContent = 'by birth';
    } else {
      thru.appendChild(document.createTextNode('through '));
      rows.slice(0, 3).forEach(function (r, i) {
        if (i) thru.appendChild(document.createTextNode(', '));
        thru.appendChild(r[0] === selfId ? document.createTextNode('their own birth') : plink(r[0]));
      });
      if (total > 3) thru.appendChild(document.createTextNode(' and ' + (total - 3) + ' more'));
    }
    li.appendChild(thru);
    return li;
  }

  function figure(entry, selfId) {
    var frag = document.createDocumentFragment(), bar = el('div', 'rbar'), ul = el('ul', 'rlist');
    bar.setAttribute('aria-hidden', 'true');
    function segment(x) {
      var seg = el('span', 'rl-' + x[1]);
      seg.style.width = (x[2] * 100).toFixed(3) + '%';
      bar.appendChild(seg);
    }
    (entry.p || []).forEach(function (row) {
      if (Array.isArray(row)) {                       /* a land on its own */
        segment(row);
        ul.appendChild(landRow(row, selfId));
        return;
      }
      /* lands that are said together: {n: "Czech", s: what they add up to, p: the lands}. The build did the sum. */
      row.p.forEach(segment);
      if (row.p.length === 1) {
        ul.appendChild(landRow(row.p[0], selfId, row.n + ' (' + row.p[0][0] + ')'));
        return;
      }
      var li = el('li', 'rgroup'), sw = el('span', 'sw swg'), sub = el('ul', 'rsub');
      sw.setAttribute('aria-hidden', 'true');
      row.p.forEach(function (x) { sw.appendChild(el('i', 'rl-' + x[1])); });
      li.appendChild(sw); li.appendChild(el('b', 'rpct', pct(row.s))); li.appendChild(document.createTextNode(' '));
      li.appendChild(el('span', 'rland', row.n));
      row.p.forEach(function (x) { sub.appendChild(landRow(x, selfId)); });
      li.appendChild(sub);
      ul.appendChild(li);
    });
    if (entry.u) {
      var u = entry.u, seg = el('span', 'rl-none'), li = el('li', 'rl-none'), sw = el('span', 'sw');
      seg.style.width = (u[0] * 100).toFixed(3) + '%';
      bar.appendChild(seg);
      sw.setAttribute('aria-hidden', 'true');
      li.appendChild(sw); li.appendChild(el('b', 'rpct', pct(u[0]))); li.appendChild(document.createTextNode(' '));
      li.appendChild(el('span', 'rland', 'Not traced yet'));
      var n = u[1].length + (u[2] || 0), det = el('details', 'rwhere'), inner = el('ul');
      det.appendChild(el('summary', null, n === 1 ? 'Where the line stops' : 'Where these ' + n + ' lines stop'));
      u[1].forEach(function (r) {
        var row = el('li');
        row.appendChild(el('b', null, pct(r[1]))); row.appendChild(document.createTextNode(' '));
        row.appendChild(plink(r[0])); row.appendChild(document.createTextNode(' '));
        row.appendChild(el('span', 'muted', WHY[r[2]] || ''));
        inner.appendChild(row);
      });
      if (u[2]) inner.appendChild(el('li', 'muted', 'and ' + u[2] + ' more, further back'));
      det.appendChild(inner); li.appendChild(det); ul.appendChild(li);
    }
    frag.appendChild(bar); frag.appendChild(ul);
    return frag;
  }

  function show(id) {
    out.textContent = '';
    var entry, note;
    if (id && id.charAt(0) === 'F' && D.couples[id]) {
      entry = D.couples[id];
      title.textContent = 'What the children of ' + name(entry.a) + ' and ' + name(entry.b) + ' inherit';
      out.appendChild(figure(entry, null));
      note = el('p', 'muted small', 'Half of each parent’s roots. ');
      var fam = el('a', null, 'Their family page');
      fam.href = '/family/' + id + '/';
      note.appendChild(fam);
      out.appendChild(note);
      return;
    }
    entry = D.people[id];
    if (!entry) {
      title.textContent = 'Roots';
      out.appendChild(el('p', 'muted', id ? 'There is nothing to show for that page: no parent by birth is on record. Choose someone below.' : 'Choose someone below.'));
      return;
    }
    title.textContent = 'Roots of ' + name(id) + (id === me ? ' (you)' : '');
    if (!(entry.p || []).length) out.appendChild(el('p', null, 'No line of this family has been traced to a birthplace outside North America yet. These are the people the lines stop at: a birthplace or a parent for any of them moves it.'));
    out.appendChild(figure(entry, id));
    note = el('p', 'muted small', entry.g ? 'Followed back ' + entry.g + ' generation' + (entry.g === 1 ? '' : 's') + '. ' : '');
    var page = el('a', null, name(id) + '’s page');
    page.href = '/person/' + id + '/';
    note.appendChild(page);
    out.appendChild(note);
  }

  function wanted() {
    var h = decodeURIComponent((location.hash || '').slice(1));
    if (/^[IF]\d+$/.test(h)) return h;
    if (me && D.people[me]) return me;
    return app.getAttribute('data-root');
  }

  function search() {
    var words = fold(q.value).split(/\s+/).filter(Boolean);
    hits.textContent = '';
    if (!words.length) return;
    var n = 0;
    for (var i = 0; i < list.length && n < 12; i++) {
      var ok = true;
      for (var j = 0; j < words.length; j++) if (list[i][2].indexOf(words[j]) < 0) { ok = false; break; }
      if (!ok) continue;
      var li = el('li'), a = el('a', null, list[i][1]);
      a.href = '#' + list[i][0];
      li.appendChild(a); hits.appendChild(li); n++;
    }
    if (!n) hits.appendChild(el('li', 'muted', 'Nobody by that name has roots to show.'));
  }

  fetch(app.getAttribute('data-src'), { credentials: 'omit' }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (data) {
    D = data;
    list = Object.keys(D.people).map(function (id) { return [id, name(id), fold(name(id))]; })
      .sort(function (a, b) { return a[2] < b[2] ? -1 : a[2] > b[2] ? 1 : 0; });
    show(wanted());
    window.addEventListener('hashchange', function () {
      show(wanted());
      if (q) { q.value = ''; hits.textContent = ''; }
      title.scrollIntoView({ block: 'start' });
    });
    if (q) q.addEventListener('input', search);
  }).catch(function () {
    out.textContent = '';
    out.appendChild(el('p', 'muted', 'The roots could not be loaded. Try again in a moment.'));
  });
})();
