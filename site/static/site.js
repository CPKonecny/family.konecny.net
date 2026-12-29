(function () {
  var root = document.documentElement;
  var buttons = document.querySelectorAll('[data-theme-set]');
  function apply(mode, save) {
    if (mode === 'system') root.removeAttribute('data-theme'); else root.setAttribute('data-theme', mode);
    buttons.forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-theme-set') === mode)); });
    if (save) { try { if (mode === 'system') localStorage.removeItem('fk-theme'); else localStorage.setItem('fk-theme', mode); } catch (e) {} }
  }
  // all three choices are on view on every screen (in the header, or in the Menu on a narrow one): a tap chooses that one
  buttons.forEach(function (b) { b.addEventListener('click', function () { apply(b.getAttribute('data-theme-set'), true); }); });
  var current = root.getAttribute('data-theme');
  apply(current === 'light' || current === 'dark' ? current : 'system', false);

  // text size: standard, large or largest. The type is all in rem, so the choice is one attribute on <html>; it is
  // kept on this device only (fk-text), like the theme. The tree and the map redraw their labels when it changes.
  var sizeButtons = document.querySelectorAll('[data-text-set]'), sizeToggles = document.querySelectorAll('[data-text-toggle]');
  function textSize(size, save) {
    if (size !== 'l' && size !== 'xl') size = '';
    if (size) root.setAttribute('data-text', size); else root.removeAttribute('data-text');
    sizeButtons.forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-text-set') === size)); });
    sizeToggles.forEach(function (b) { b.setAttribute('aria-pressed', String(!!size)); b.setAttribute('aria-label', size ? 'Standard text' : 'Larger text'); b.title = size ? 'Standard text' : 'Larger text'; });
    if (save) { try { if (size) localStorage.setItem('fk-text', size); else localStorage.removeItem('fk-text'); } catch (e) {} }
  }
  sizeButtons.forEach(function (b) { b.addEventListener('click', function () { textSize(b.getAttribute('data-text-set'), true); }); });
  sizeToggles.forEach(function (b) { b.addEventListener('click', function () { textSize(root.getAttribute('data-text') ? '' : 'xl', true); }); });
  textSize(root.getAttribute('data-text'), false);

  // the Menu on a narrow screen is a <details>: it opens and closes by itself. Here: Escape and a tap outside close
  // it, and it and the search box under the header are not open together.
  var menu = document.getElementById('menu'), gsBox = document.getElementById('gs');
  if (menu) {
    var shut = function () { if (menu.open) menu.open = false; };
    menu.addEventListener('toggle', function () {
      if (menu.open && gsBox && gsBox.classList.contains('open')) {      // put the search box away, as its own button would
        gsBox.classList.remove('open');
        var o = gsBox.querySelector('.gs-open'); if (o) o.setAttribute('aria-expanded', 'false');
      }
    });
    document.addEventListener('click', function (e) {
      if (!menu.open) return;
      if (e.target.closest && e.target.closest('.gs-open')) shut(); else if (!menu.contains(e.target)) shut();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && menu.open) { shut(); var sum = menu.querySelector('summary'); if (sum) sum.focus(); }
    });
    window.addEventListener('pageshow', function (e) { if (e.persisted) shut(); });      // back to a page left with the Menu open: closed again
  }

  // the tree and the map on a narrow screen: the lesser controls are behind "Options"
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-tx-opts]');
    if (!b) return;
    var tx = b.closest('.tx'); if (!tx) return;
    var on = tx.classList.toggle('tx-opts');
    b.setAttribute('aria-expanded', String(on));
    b.textContent = on ? 'Fewer options' : 'Options';
  });

  // a long page: a way back to the top, once the visitor is well down it
  if (!document.body.classList.contains('treepage') && document.documentElement.scrollHeight > window.innerHeight * 2.4) {
    var up = document.createElement('a');
    up.className = 'totop'; up.href = '#'; up.hidden = true;
    up.innerHTML = '<span aria-hidden="true">↑</span> Top';
    up.setAttribute('aria-label', 'Back to the top of the page');
    document.body.appendChild(up);
    var waiting = false, place = function () { waiting = false; up.hidden = window.pageYOffset < window.innerHeight * 1.2; };
    window.addEventListener('scroll', function () { if (!waiting) { waiting = true; (window.requestAnimationFrame || setTimeout)(place); } }, { passive: true });
    up.addEventListener('click', function (e) {
      e.preventDefault();
      var calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
      try { window.scrollTo({ top: 0, behavior: calm ? 'auto' : 'smooth' }); } catch (err) { window.scrollTo(0, 0); }
      var main = document.getElementById('main'); if (main) { main.setAttribute('tabindex', '-1'); main.focus({ preventScroll: true }); }
    });
    place();
  }

  // people index: filter as you type, diacritic-insensitive; ?q= from the home page's search box pre-fills it
  var filter = document.getElementById('people-filter');
  if (filter) {
    var items = Array.prototype.slice.call(document.querySelectorAll('[data-filter-list] li'));
    var sections = Array.prototype.slice.call(document.querySelectorAll('section.letter'));
    var letters = Array.prototype.slice.call(document.querySelectorAll('.letters a'));
    var empty = document.getElementById('filter-empty');
    var count = document.getElementById('filter-count');
    var norm = function (s) { return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); };
    var run = function () {
      var q = norm(filter.value.trim());
      var shown = 0;
      items.forEach(function (li) {
        var hit = !q || norm(li.getAttribute('data-k') || '').indexOf(q) !== -1;
        li.hidden = !hit; if (hit) shown++;
      });
      sections.forEach(function (s) { s.hidden = !s.querySelector('li:not([hidden])'); });
      letters.forEach(function (a) { var s = document.getElementById(a.getAttribute('href').slice(1)); a.classList.toggle('off', !!(s && s.hidden)); });
      if (empty) empty.hidden = shown > 0;
      if (count) count.textContent = q ? shown + (shown === 1 ? ' match' : ' matches') : '';
    };
    filter.addEventListener('input', run);
    try {
      var q0 = new URLSearchParams(location.search).get('q');
      if (q0) { filter.value = q0; run(); filter.focus(); }
    } catch (e) {}
  }

  // in-page jump links: mark the section in view
  var jumps = Array.prototype.slice.call(document.querySelectorAll('.jumps a[href^="#"]'));
  if (jumps.length && 'IntersectionObserver' in window) {
    var byId = {};
    jumps.forEach(function (a) { var el = document.getElementById(a.getAttribute('href').slice(1)); if (el) byId[el.id] = a; });
    var seen = {};
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { seen[e.target.id] = e.isIntersecting; });
      var first = Object.keys(byId).filter(function (id) { return seen[id]; })[0];
      jumps.forEach(function (a) { a.removeAttribute('aria-current'); });
      if (first) byId[first].setAttribute('aria-current', 'true');
    }, { rootMargin: '-10% 0px -70% 0px' });
    Object.keys(byId).forEach(function (id) { io.observe(document.getElementById(id)); });
  }

  // a link to a town on the places page (#t-…) opens the town's place records
  var openTarget = function () {
    if (location.hash.length < 2) return;
    var el = null;
    try { el = document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch (e) {}
    var d = el && el.querySelector(':scope > details');
    if (d) d.open = true;
  };
  openTarget();
  window.addEventListener('hashchange', openTarget);

  // The way in to the video overview reads "Start here" until this browser has opened the page, then "Site
  // overview" (fk-tour, kept on this device only; the script in each page's head reads it before the page is drawn).
  // Opening the page is what counts. A page brought back by the Back button was drawn before that, so it is told here.
  var seenTour = function () { try { if (localStorage.getItem('fk-tour')) root.setAttribute('data-tour', 'seen'); } catch (e) {} };
  if (document.querySelector('article.howto')) { try { localStorage.setItem('fk-tour', '1'); } catch (e) {} }
  seenTour();
  window.addEventListener('pageshow', seenTour);

  document.querySelectorAll('a.mail[data-u]').forEach(function (a) {
    var addr = a.getAttribute('data-u') + '@' + a.getAttribute('data-d');
    a.href = 'mailto:' + addr + '?subject=' + encodeURIComponent(a.getAttribute('data-s') || '');
  });
})();

/* ---- The video overview -----------------------------------------------------------------------------------------
   "Start here" opens the video over the page the visitor is on and starts it, with its sound, in the same tap. It has
   to be the same tap: a phone's browser plays sound only for a tap on the page that holds the video, so a video
   waiting on a page of its own asked for a second one. Every link to the overview does it: the button on the home page
   and on About, the Menu, the foot of the page, the Czech welcome, the search box. Under the video is the way to the
   page itself, /how-to/ (templates/howto.html), with the same words part by part. There, those links play the video
   that is on the page. With no script, or in a browser with no <dialog>, the link opens the page.

   The address of that page is also the address of the video: it is the link to send somebody. Opened from a message,
   a bookmark or a new tab, it opens the player as well, but waiting, under one large button that says "Play the
   video". Nobody has tapped on this page yet, and a browser gives no sound until somebody does; a video that started
   by itself without its voice would only puzzle people (Chris, 29 December 2026). /how-to/#words and a part's own
   address (#part-4) open the page and not the player.

   On the page, a part's time jumps the video to that part and plays it, and the part being played is marked in the
   list. In both places a visitor who came for Czech (from the Czech welcome, or with a browser set to Czech) gets the
   Czech captions, and one who stopped part-way is offered the place they stopped at (fk-tour-t, kept on this device
   only). With no script each time is a plain link to the video at that second, and the English captions are on. */
(function () {
  'use strict';
  var KEY = 'fk-tour-t', root = document.documentElement, here = document.getElementById('tour');
  var play = function (v) { var p = v.play(); if (p && p.catch) p.catch(function () {}); };       // refused: its own play button is there
  var clock = function (s) { s = Math.floor(s); return Math.floor(s / 60) + ':' + ('0' + s % 60).slice(-2); };
  var isCzech = function (address) { return /(^|[#?&])cs\b/.test(address || '') || /^cs\b/i.test(navigator.language || ''); };
  var captions = function (v, lang) {                                                              // asked for by name: "default" alone does not show them in every browser
    var set = function () { for (var i = 0; i < v.textTracks.length; i++) { var tr = v.textTracks[i]; if (tr.language === lang) { for (var j = 0; j < v.textTracks.length; j++) v.textTracks[j].mode = v.textTracks[j] === tr ? 'showing' : 'disabled'; return; } } };
    set(); v.addEventListener('loadedmetadata', set);
  };
  /* The place somebody stopped at. offer is a hidden paragraph with a button and a span for the time. Where the video
     waits to be started (the page) the offer goes as soon as it plays; where it plays at once (the player) the offer
     stays until it is taken or the video has come that far. */
  var keepPlace = function (v, offer, playsAtOnce) {
    var saved = 0, last = -10;
    try { saved = +localStorage.getItem(KEY) || 0; } catch (e) {}
    if (offer && saved > 15) {
      offer.querySelector('span').textContent = clock(saved); offer.hidden = false;
      offer.querySelector('button').addEventListener('click', function () {
        offer.hidden = true;
        try { v.currentTime = saved; } catch (err) {}
        play(v);
      });
    }
    v.addEventListener('timeupdate', function () {
      var t = v.currentTime, d = v.duration || 0;
      if (offer && !offer.hidden && !v.paused && (!playsAtOnce || t >= saved)) offer.hidden = true;
      if (Math.abs(t - last) < 5) return;
      last = t;
      try { if (t > 15 && (!d || t < d - 10)) localStorage.setItem(KEY, String(Math.round(t))); else if (d && t >= d - 10) localStorage.removeItem(KEY); } catch (e) {}
    });
    v.addEventListener('ended', function () { try { localStorage.removeItem(KEY); } catch (e) {} });
  };

  // the page
  if (here) {
    var parts = [].slice.call(document.querySelectorAll('.tourparts > li[data-start]'));
    [].slice.call(document.querySelectorAll('a[data-seek]')).forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        try { here.currentTime = +a.getAttribute('data-seek'); } catch (err) {}
        play(here);
        if (here.getBoundingClientRect().top < 0 || here.getBoundingClientRect().bottom > window.innerHeight) here.scrollIntoView({ block: 'nearest' });
      });
    });
    var mark = function () {
      var t = here.currentTime, now = null;
      parts.forEach(function (li) { if (+li.getAttribute('data-start') <= t + 0.05) now = li; });
      parts.forEach(function (li) { li.classList.toggle('now', li === now && (t > 0 || !here.paused)); });
    };
    here.addEventListener('timeupdate', mark); here.addEventListener('seeked', mark);
    keepPlace(here, document.getElementById('tour-resume'), false);
    captions(here, isCzech(location.hash) || isCzech(location.search.replace(/^\?/, '')) ? 'cs' : 'en');
  }

  // the player
  var way = document.querySelector('a.menu-how[data-film]');
  if (!way) return;                                                                               // no video in this build
  var openPlayer = function (address, waits) {                                                     // waits: opened by the page's address, with no tap yet to play sound for
    var d = document.createElement('dialog'), typing = document.activeElement;
    if (!d.showModal) return false;
    if (typing && typing.tagName === 'INPUT') typing.blur();                                      // from the search box: its list does not come back afterwards
    var cs = /#cs\b/.test(address), size = way.getAttribute('data-size').split('x');
    var make = function (tag, into, cls, text) { var x = document.createElement(tag); if (cls) x.className = cls; if (text) x.textContent = text; into.appendChild(x); return x; };
    var once = function () { d.classList.add('new'); setTimeout(function () { d.classList.remove('new'); }, 600); };        // the second half of a double click is not for the video
    d.className = 'player';
    d.setAttribute('aria-label', 'Site overview: a video of ' + way.getAttribute('data-len'));
    if (cs) d.lang = 'cs';
    var bar = make('div', d, 'player-bar');
    make('b', bar, '', cs ? 'Krátké video' : 'Site overview');
    var shut = make('button', bar, '', cs ? 'Zavřít' : 'Close'); shut.type = 'button';
    var v = make('video', d);
    v.controls = !waits; v.playsInline = true; v.preload = 'auto'; v.autofocus = !waits;          // focus on the video: the space bar pauses it
    v.width = +size[0]; v.height = +size[1]; v.poster = way.getAttribute('data-poster');
    v.setAttribute('playsinline', ''); v.setAttribute('aria-label', d.getAttribute('aria-label'));
    [['captions', 'en', 'English'], ['subtitles', 'cs', 'Česky']].forEach(function (c) {
      if (c[1] === 'cs' && !way.hasAttribute('data-cs')) return;
      var tr = make('track', v); tr.kind = c[0]; tr.srclang = c[1]; tr.label = c[2]; tr.src = '/how-to/tour.' + c[1] + '.vtt'; tr.default = c[1] === 'en';
    });
    var foot = make('div', d, 'player-foot'), offer = make('p', foot, 'resume'), go = make('button', offer, '', cs ? 'Pokračovat od ' : 'Carry on from ');
    go.type = 'button'; make('span', go); offer.hidden = true;
    var next = here ? (cs ? ['/cs/', 'Na úvodní stránku'] : ['/', 'Go to the home page'])         // over its own page, where the words are already
      : [cs ? '/how-to/?cs#words' : '/how-to/#words', cs ? 'Totéž slovy, po částech (anglicky)' : 'The same in words, part by part'];
    make('a', foot, '', next[1]).href = next[0];
    shut.addEventListener('click', function () { d.close(); });
    d.addEventListener('keydown', function (e) { e.stopPropagation(); });                         // the page's own shortcuts wait
    d.addEventListener('close', function () {
      var t = v.ended ? 0 : v.currentTime;
      v.pause(); v.removeAttribute('src'); v.load(); d.remove();
      if (here && t > 15) { try { here.currentTime = t; } catch (e) {} }                          // the page's own video goes on from where this one stopped
    });
    keepPlace(v, offer, true);
    captions(v, isCzech(address) ? 'cs' : 'en');
    if (waits) {                                                                                  // one button, as large as the video: a tap anywhere on it plays
      var start = make('button', d, 'player-start'); start.type = 'button'; start.autofocus = true;
      make('span', start, '', cs ? 'Přehrát video' : 'Play the video');
      start.addEventListener('click', function () { play(v); once(); v.focus(); });
      v.addEventListener('play', function () { start.remove(); v.controls = true; });             // "Carry on from" starts it too
    }
    document.body.appendChild(d);
    d.showModal();
    v.src = way.getAttribute('data-film');
    if (!waits) { play(v); once(); }
    try { localStorage.setItem('fk-tour', '1'); if (localStorage.getItem('fk-tour')) root.setAttribute('data-tour', 'seen'); } catch (e) {}
    return true;
  };
  // true when the video has been started; search.js asks for it too
  window.fkTour = function (address) {
    if (address !== '/how-to/' && address !== '/how-to/#cs') return false;
    if (here) {
      if (/#cs\b/.test(address)) captions(here, 'cs');
      here.scrollIntoView({ block: 'nearest' }); play(here);
    } else if (!openPlayer(address)) return false;
    var menu = document.getElementById('menu'); if (menu) menu.open = false;
    return true;
  };
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest('a[href^="/how-to/"]') : null;
    if (a && !a.target && window.fkTour(a.getAttribute('href'))) e.preventDefault();
  });
  // the page opened by its address: the player opens, and waits for a tap. Not when a visitor comes back with the Back button.
  var came = window.performance && performance.getEntriesByType ? performance.getEntriesByType('navigation')[0] : null;
  if (here && /^(#cs)?$/.test(location.hash) && !(came && came.type === 'back_forward')) openPlayer(location.hash || /^\?cs\b/.test(location.search) ? '/how-to/#cs' : '/how-to/', true);
})();
