#!/usr/bin/env python3
"""iOS 15.5 WebKit compatibility for the pinned DSH Web frontend.

The frontend is an npm dependency served from the engine runtime, not an App
bundle resource. Older WebKit (iOS 15.x, Safari < 16.4) cannot *parse* two
ES2022 constructs used by the pinned bundle:

  * regex-literal lookbehind  (?<= / (?<!     (ES2018, Safari 16.4)
  * class static blocks       static { ... }   (ES2022, Safari 16.4)

A polyfill cannot fix a parse error: the JS bytes themselves must be rewritten.
This module does that rewrite on the iOS-only expanded runtime, with exact
string guards so an upstream change fails the build instead of silently
shipping an unpatched or corrupted bundle.

It deliberately does NOT touch login/authentication: the injected shim only
adds a missing standard API (URL.canParse), and the rewrites preserve the exact
behaviour of the original expressions.
"""

# Paths are relative to the expanded runtime's files/ directory.
ASSET_DIR = 'node_modules/@deepseek-ai/dsh-web-frontend/dist/assets'
INDEX_HTML = 'node_modules/@deepseek-ai/dsh-web-frontend/dist/index.html'
ENTRY_GLOB = ASSET_DIR + '/index-*.js'
VENDOR_GLOB = ASSET_DIR + '/vendor-*.js'

# The one regex-literal lookbehind in the pinned bundle (mailto autolink),
# and its exec-based equivalent. The replacement keeps the same matched set:
# an email preceded by start / whitespace / punctuation / symbol. It was
# verified against a real WebKit 15.4 engine before being used here.
MAILTO_LOOKBEHIND = r'/(?<=^|\s|\p{P}|\p{S})([-.\w+]+)@([-\w]+(?:\.[-\w]+)+)/gu'
MAILTO_EXEC = (
    r'Object.assign(/([-.\w+]+)@([-\w]+(?:\.[-\w]+)+)/gu,{exec:function(s){'
    r'let m;while((m=RegExp.prototype.exec.call(this,s))!==null){'
    r'if(m.index===0||/[\s\p{P}\p{S}]$/u.test(s.slice(0,m.index)))return m;'
    r'this.lastIndex=m.index+1}return null}})'
)

# The two class static blocks in the pinned entry bundle. Rewritten to static
# private fields initialised from static private methods: supported by WebKit
# 15.4, and executed at the same point in class evaluation.
STATIC_BLOCKS = (
    (
        'static{for(const t of["error","info","warn","debug"])G8.prototype[t]=function(...r){return this()[t](...r)}}',
        'static #dshIos15Init=this.#dshIos15Setup();static #dshIos15Setup(){'
        'for(const t of["error","info","warn","debug"])G8.prototype[t]=function(...r){return this()[t](...r)}}',
    ),
    (
        'static{Hs.is[Symbol.toPrimitive]=()=>Symbol.for("cordis.is"),Hs.prototype[Hs.is]=!0}',
        'static #dshIos15Init=this.#dshIos15Setup();static #dshIos15Setup(){'
        'Hs.is[Symbol.toPrimitive]=()=>Symbol.for("cordis.is"),Hs.prototype[Hs.is]=!0}',
    ),
)

# Minimal standard-API shim injected into index.html. Only fills a gap in the
# old engine; it never changes authentication, transport, or app logic.
# Client modules are concatenated into the runtime plugin batch
# (`/plugins/??...`) and executed by the page's WebKit. Three of them carry a
# regex-literal lookbehind in their text-reference rules; those are parse
# errors on WebKit 15.x and abort the whole batch, which is why the UI showed
# "Failed to load plugins". These are the same rewrites that were verified
# against a real WebKit 15.4 engine. `test()`/``exec()` are preserved because
# overriding `exec` also drives `RegExp.prototype.test`.
CLIENT_LOOKBEHIND = {
    'node_modules/@deepseek-ai/dsh-client-ui-goal/lib/client.js': (
        r'/(?<!\S)\//gu',
        r'Object.assign(/\//gu,{exec:function(s){let m;while((m=RegExp.prototype.exec.call(this,s))!==null){if(m.index===0||/\s/u.test(s[m.index-1]))return m;this.lastIndex=m.index+1}return null}})',
    ),
    'node_modules/@deepseek-ai/dsh-client-ui-reference/lib/client.js': (
        r'/(?<!\S)(@"[^"\n]+"|@[^\s]+)/gu',
        r'Object.assign(/(@"[^"\n]+"|@[^\s]+)/gu,{exec:function(s){let m;while((m=RegExp.prototype.exec.call(this,s))!==null){if(m.index===0||/\s/u.test(s[m.index-1]))return m;this.lastIndex=m.index+1}return null}})',
    ),
    'node_modules/@deepseek-ai/dsh-client-ui-skill/lib/client.js': (
        r'/(?<!\S)\/([\w-]+)(?!\S)/gu',
        r'Object.assign(/\/([\w-]+)(?!\S)/gu,{exec:function(s){let m;while((m=RegExp.prototype.exec.call(this,s))!==null){if(m.index===0||/\s/u.test(s[m.index-1]))return m;this.lastIndex=m.index+1}return null}})',
    ),
}

HTML_SHIM = (
    '<script data-dsh-ios15-compat="1">'
    '(function(){'
    'if(typeof URL!=="undefined"&&typeof URL.canParse!=="function")'
    'URL.canParse=function(input,base){try{new URL(input,base);return true}catch(e){return false}};'
    '})();'
    '</script>'
)

# Every edit must find exactly one occurrence. Guards are checked before any
# write so a mismatch aborts the whole iOS specialization.
ENTRY_GUARDS = tuple(before for before, _ in STATIC_BLOCKS)
VENDOR_GUARDS = (MAILTO_LOOKBEHIND,)
HTML_GUARD = '<head>'


def specialize_js(name, original):
    """Rewrite one JS asset. `name` selects the edit set."""
    text = original.decode('utf-8')
    if name == 'entry':
        edits = STATIC_BLOCKS
    elif name == 'vendor':
        edits = ((MAILTO_LOOKBEHIND, MAILTO_EXEC),)
    else:
        raise ValueError('unknown frontend asset kind: ' + name)
    for before, after in edits:
        count = text.count(before)
        if count != 1:
            raise ValueError(
                'iOS frontend %s edit differs from pinned input: %r found %d times'
                % (name, before[:60], count))
        text = text.replace(before, after)
    return text.encode('utf-8')


def specialize_client(name, original):
    """Rewrite one plugin client module for iOS 15.x WebKit."""
    before, after = CLIENT_LOOKBEHIND[name]
    text = original.decode('utf-8')
    count = text.count(before)
    if count != 1:
        raise ValueError(
            'iOS client edit differs from pinned input: %s %r found %d times'
            % (name, before[:60], count))
    return text.replace(before, after).encode('utf-8')


def specialize_html(original):
    """Inject the standard-API shim right after <head>."""
    text = original.decode('utf-8')
    if text.count(HTML_GUARD) != 1:
        raise ValueError('iOS frontend index.html differs from pinned input: <head> not unique')
    text = text.replace(HTML_GUARD, HTML_GUARD + HTML_SHIM, 1)
    return text.encode('utf-8')
