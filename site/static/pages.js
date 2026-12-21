/* family.konecny.net — the research board's filters, and "On this day" on the home page.
   Both work on what the page already holds; without JavaScript every card is simply listed. */
(function () {
  'use strict';

  /* ---- research: show the cards of one line, one status, or the ones asking for help ---- */
  var bar = document.getElementById('rfilter'), grid = document.getElementById('rgrid');
  if (bar && grid) {
    var cards = Array.prototype.slice.call(grid.querySelectorAll('.rcard'));
    var count = document.getElementById('rcount'), empty = document.getElementById('rempty'), clear = document.getElementById('rclear');
    var f = { line: '', status: '', ask: false };
    var press = function () {
      bar.querySelectorAll('[data-f-line]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-f-line') === f.line)); });
      bar.querySelectorAll('[data-f-status]').forEach(function (b) { b.setAttribute('aria-pressed', String(!f.ask && b.getAttribute('data-f-status') === f.status)); });
      bar.querySelectorAll('[data-f-ask]').forEach(function (b) { b.setAttribute('aria-pressed', String(f.ask)); });
    };
    var run = function () {
      var shown = 0;
      cards.forEach(function (c) {
        var ok = (!f.line || c.getAttribute('data-line') === f.line) && (!f.status || c.getAttribute('data-status') === f.status) && (!f.ask || c.hasAttribute('data-ask'));
        c.hidden = !ok;
        if (ok) shown++;
      });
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
      run();
    });
    if (clear) clear.addEventListener('click', function () { f = { line: '', status: '', ask: false }; run(); });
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
