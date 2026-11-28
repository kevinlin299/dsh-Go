// Route third-party popups opened from DSH Web to the system browser.
//
// A plugin's OAuth / QR sign-in (e.g. dsh-connect-workbuddy) calls
//   var placeholder = window.open("", "_blank");
//   ... fetch the authorization URL ...
//   placeholder.location.href = verificationUri;
// On iOS WKWebView the new window is never presented, so the sign-in page
// lands on a blank tab. This shim turns that placeholder into a stub whose
// location.href forwards the URL to the app over the DshAppExternal channel;
// Dart then opens it with the system browser. A direct window.open(url) to a
// third-party page is forwarded the same way.
//
// Injected by the app's WebView page after every load. Idempotent, ES5 so it
// parses on iOS 15 WebKit, and installed into same-origin frames too (plugin
// cards render inside a settings-page iframe). Same-origin / non-http(s)
// navigations keep the native open so DSH Web's own windows are untouched.
(function () {
  var FLAG = '__dshAppExternalOpen';
  var CHANNEL = 'DshAppExternal';

  function send(url) {
    // The channel may be injected into the main frame only; a same-origin
    // settings iframe reaches it through parent/top.
    var scopes = [window, window.parent, window.top];
    for (var i = 0; i < scopes.length; i++) {
      try {
        var c = scopes[i][CHANNEL];
        if (c && c.postMessage) { c.postMessage(url); return; }
      } catch (e) {}
    }
  }

  // Leave same-origin windows and non-http(s) schemes (mailto:, about:, …)
  // to the webview's own handling; only third-party http(s) goes external.
  function isExternal(url) {
    if (!url) return false;
    try {
      var u = new URL(url, window.location.href);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return false;
      return u.host !== window.location.host;
    } catch (e) {
      return false;
    }
  }

  function install(win) {
    if (!win || win[FLAG]) return;
    try { win[FLAG] = true; } catch (e) { return; }
    var nativeOpen = win.open;

    // A stand-in for the never-presented popup. Carrying location.href lets
    // the caller navigate it as usual; the setter forwards to the channel.
    function placeholder() {
      var loc = {};
      Object.defineProperty(loc, 'href', {
        get: function () { return ''; },
        set: function (v) { if (typeof v === 'string' && v && isExternal(v)) send(v); }
      });
      loc.assign = function (v) { if (typeof v === 'string' && v && isExternal(v)) send(v); };
      loc.replace = function (v) { if (typeof v === 'string' && v && isExternal(v)) send(v); };
      return {
        opener: null,
        closed: false,
        close: function () {},
        focus: function () {},
        blur: function () {},
        location: loc
      };
    }

    win.open = function (url) {
      url = typeof url === 'string' ? url : '';
      // Placeholder opened empty, navigated later via .location.href.
      if (!url) return placeholder();
      if (isExternal(url)) {
        send(url);
        return null;
      }
      return nativeOpen ? nativeOpen.apply(win, arguments) : null;
    };
  }

  install(window);

  // Plugin cards live in a same-origin settings iframe; keep installing into
  // frames that appear later (the settings panel mounts them on demand).
  setInterval(function () {
    var frames = document.getElementsByTagName('iframe');
    for (var i = 0; i < frames.length; i++) {
      try {
        var w = frames[i].contentWindow;
        if (w && !w[FLAG]) install(w);
      } catch (e) {}
    }
  }, 300);
})();
