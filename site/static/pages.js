/* family.konecny.net — the research board's filters and sort, how long since each question was worked on,
   and "On this day" on the home page.
   All of it works on what the page already holds; without JavaScript every card is listed in the board's own
   order, with the labels as they stood when the site was built. */
(function () {
  'use strict';

  /* ---- how long since a question was worked on: the page was built with yesterday's or last week's count,
          so the labels are worked out again from the date and the visitor's own day ---- */
  var DAY = 86400000;
  var daysSince = function (iso) {
    var m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(iso || '');
    if (!m) return null;
    var now = new Date(), then = new Date(+m[1], +m[2] - 1, +m[3]);
    return Math.max(0, Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - then) / DAY));
  };
  document.querySelectorAll('.stale[data-worked]').forEach(function (el) {
    var d = daysSince(el.getAttribute('data-worked'));
    if (d === null) return;
    var cls = d <= 7 ? 'fresh' : d <= 30 ? 'quiet' : 'stale';
    el.className = 'stale s-' + cls;
    el.textContent = d <= 7 ? (d === 0 ? 'Worked today' : 'Worked ' + d + 'd ago') : d <= 30 ? 'Quiet ' + d + 'd' : 'Stale: ' + d + 'd';
  });
  document.querySelectorAll('[data-since]').forEach(function (el) {
    var d = daysSince(el.getAttribute('data-since'));
    if (d !== null) el.textContent = d;
  });
  document.querySelectorAll('[data-stale-from]').forEach(function (el) {     /* the card page's "nobody has worked on this for N days" */
    var d = daysSince(el.getAttribute('data-stale-from'));
    if (d !== null) el.hidden = d <= 30;
  });

  /* ---- research: show the cards of one line, one status, or the ones asking for help; stalest first if asked.
          The choice is kept in the address (?line=wood&sort=stale), so a filtered board can be linked to. ---- */
  var bar = document.getElementById('rfilter'), grid = document.getElementById('rgrid');
  if (bar && grid) {
    var cards = Array.prototype.slice.call(grid.querySelectorAll('.rcard'));
    cards.forEach(function (c, i) { c._order = i; });
    var count = document.getElementById('rcount'), empty = document.getElementById('rempty'), clear = document.getElementById('rclear');
    var f = { line: '', status: '', ask: false, sort: '' };
    var known = function (attr, v) {          /* a value from the address counts only if a button on the page has it */
      return v && /^[a-z0-9_-]+$/i.test(v) && bar.querySelector('[' + attr + '="' + v + '"]') ? v : '';
    };
    try {
      var q = new URLSearchParams(location.search);
      f.line = known('data-f-line', q.get('line'));
      f.status = known('data-f-status', q.get('status'));
      if (q.get('ask') === '1') { f.ask = true; f.status = ''; }
      if (q.get('sort') === 'stale') f.sort = 'stale';
    } catch (e) {}
    var remember = function () {
      if (!window.history || !history.replaceState) return;
      var parts = [];
      if (f.line) parts.push('line=' + encodeURIComponent(f.line));
      if (f.status) parts.push('status=' + encodeURIComponent(f.status));
      if (f.ask) parts.push('ask=1');
      if (f.sort) parts.push('sort=' + f.sort);
      try { history.replaceState(null, '', location.pathname + (parts.length ? '?' + parts.join('&') : '') + location.hash); } catch (e) {}
    };
    var press = function () {
      bar.querySelectorAll('[data-f-line]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-f-line') === f.line)); });
      bar.querySelectorAll('[data-f-status]').forEach(function (b) { b.setAttribute('aria-pressed', String(!f.ask && b.getAttribute('data-f-status') === f.status)); });
      bar.querySelectorAll('[data-f-ask]').forEach(function (b) { b.setAttribute('aria-pressed', String(f.ask)); });
      bar.querySelectorAll('[data-f-sort]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-f-sort') === f.sort)); });
    };
    var order = function () {
      var list = cards.slice();
      if (f.sort === 'stale') {
        list.sort(function (a, b) {                       /* never worked first, then the oldest date; ties keep the board's order */
          var x = a.getAttribute('data-worked') || '', y = b.getAttribute('data-worked') || '';
          return x === y ? a._order - b._order : x < y ? -1 : 1;
        });
      }
      list.forEach(function (c) { grid.appendChild(c); });
    };
    var run = function () {
      var shown = 0;
      cards.forEach(function (c) {
        var ok = (!f.line || c.getAttribute('data-line') === f.line) && (!f.status || c.getAttribute('data-status') === f.status) && (!f.ask || c.hasAttribute('data-ask'));
        c.hidden = !ok;
        if (ok) shown++;
      });
      order();
      press();
      if (count) count.textContent = (f.line || f.status || f.ask) ? shown + ' of ' + cards.length + ' questions' : '';
      if (empty) empty.hidden = shown > 0;
    };
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      if (b.hasAttribute('data-f-line')) f.line = b.getAttribute('data-f-line');
      else if (b.hasAttribute('data-f-status')) { f.status = b.getAttribute('data-f-status'); f.ask = false; }
      else if (b.hasAttribute('data-f-ask')) { f.ask = !f.ask; f.status = ''; }
      else if (b.hasAttribute('data-f-sort')) f.sort = b.getAttribute('data-f-sort');
      run();
      remember();
    });
    if (clear) clear.addEventListener('click', function () { f = { line: '', status: '', ask: false, sort: f.sort }; run(); remember(); });
    bar.hidden = false;
    run();
  }

  /* ---- home: births, marriages and deaths on today's date (the visitor's own date, so it is right at midnight) ---- */
  var today = document.getElementById('today');
  if (today && window.fetch) {
    var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    var VERB = { b: 'was born', d: 'died', m: 'were married' };
    var esc = function (s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
    var key = function (d) { return ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); };
    fetch(today.getAttribute('data-src'), { credentials: 'omit' }).then(function (r) { return r.json(); }).then(function (days) {
      var now = new Date(), day = new Date(now.getFullYear(), now.getMonth(), now.getDate()), rows = null, ahead = 0;
      for (; ahead < 15; ahead++) {
        rows = days[key(day)];
        if (rows && rows.length) break;
        day.setDate(day.getDate() + 1);
      }
      if (!rows || !rows.length) return;
      var label = day.getDate() + ' ' + MONTHS[day.getMonth()];
      var list = document.getElementById('today-list'), note = document.getElementById('today-note');
      today.querySelector('h2').textContent = ahead ? 'Coming up in the family: ' + label : 'On this day in the family: ' + label;
      list.innerHTML = rows.slice(0, 6).map(function (r) {
        var href = r[1] === 'm' ? '/family/' + r[2] + '/' : '/person/' + r[2] + '/';
        var ago = day.getFullYear() - r[0];
        return '<li style="--thread: var(--t-' + esc(r[4]) + ', var(--t-neutral))"><span class="dy">' + r[0] + '</span><span><a href="' + href + '">' + esc(r[3]) + '</a> ' + VERB[r[1]] +
          ' <span class="dago">' + ago + ' years ago</span></span></li>';
      }).join('');
      if (note) note.textContent = rows.length > 6 ? 'And ' + (rows.length - 6) + ' more on this date.' : 'From the dated births, marriages and deaths of people shown with their records.';
      today.hidden = false;
    }).catch(function () {});
  }
})();
