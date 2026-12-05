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