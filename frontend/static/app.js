(function () {
  // Clear one-time ?msg= from the address bar so a refresh doesn't repeat it.
  try {
    var u = new URL(location.href);
    if (u.searchParams.has('msg')) {
      u.searchParams.delete('msg'); u.searchParams.delete('ok');
      history.replaceState(null, '', u.pathname + u.search + u.hash);
    }
  } catch (e) {}
  // Soft live refresh: swap the [data-live] area without a full page reload.
  var m = document.querySelector('[data-live]');
  if (!m) return;
  var every = (parseInt(m.getAttribute('data-live'), 10) || 15) * 1000;
  setInterval(function () {
    var a = document.activeElement;
    if (document.hidden || document.querySelector('dialog[open]') ||
        (a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))) return;
    fetch(location.href, { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (r.redirected) { location.reload(); return null; } return r.ok ? r.text() : null; })
      .then(function (t) {
        if (!t) return;
        var d = new DOMParser().parseFromString(t, 'text/html').querySelector('[data-live]');
        if (d) m.innerHTML = d.innerHTML;
      }).catch(function () {});
  }, every);
})();

// Loading buffers: top progress bar + spinner on the pressed button.
(function () {
  var bar = document.createElement('div');
  bar.id = 'topbar';
  document.body.appendChild(bar);
  var timer, guard;
  function start() {
    clearInterval(timer);
    var w = 8;
    bar.className = 'on';
    bar.style.width = w + '%';
    timer = setInterval(function () { w += (90 - w) * 0.08; bar.style.width = w + '%'; }, 200);
  }
  function reset() {
    clearInterval(timer); clearTimeout(guard);
    bar.className = ''; bar.style.width = '0';
    document.querySelectorAll('button.loading').forEach(function (b) { b.classList.remove('loading'); });
    document.querySelectorAll('form').forEach(function (f) { f._busy = false; });
  }
  window.busy = function (f, btn) {
    start();
    f._busy = true;
    btn = btn || f.querySelector('button:not([type=button])');
    if (btn) btn.classList.add('loading');
    guard = setTimeout(reset, 20000); // never leave a stuck spinner
  };
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (e.defaultPrevented) return;          // confirm dialog or validation took over
    if (f._busy) { e.preventDefault(); return; } // block double submits
    window.busy(f, e.submitter);
  });
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if ((a.target && a.target !== '_self') || a.hasAttribute('download') || a.hasAttribute('data-privacy')) return;
    var u = new URL(a.href, location.href);
    if (u.origin !== location.origin) return;
    if (u.pathname === location.pathname && u.search === location.search) return;
    start();
  });
  window.addEventListener('pageshow', reset);
})();