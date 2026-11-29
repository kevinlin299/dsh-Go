"""iOS-only fallback for the PTC executor's TypeScript type stripping.

iOS builds V8 without WebAssembly (jitless), so Node's built-in
``stripTypeScriptTypes`` — which loads the WASM-backed amaro compiler — throws
``WebAssembly is not supported in this environment, but is required for
TypeScript`` on every ``run_code`` call, even ``return 1``.

When a program is already valid JavaScript, no stripping is needed. Let V8
parse it (inside an async wrapper so top-level ``await`` / ``return`` are
legal) and return it unchanged. Genuine TypeScript still goes through the
original stripper, which reports its error, rather than being silently
mis-transformed. The input is checked against the shared manifest before the
edit, so an upstream change fails the build instead of being patched blindly.
"""

PTC_RUNTIME = 'node_modules/@deepseek-ai/dsh-ptc-runtime-node/lib/index.js'

# Exactly one import line anchors the edit. Renaming the import frees the
# original identifier for our wrapper, so all three stripTypes call sites
# (per-call, persistent-in-memory, vm-script) keep working unchanged.
BEFORE = 'import { stripTypeScriptTypes } from "node:module";'

AFTER = '''import { stripTypeScriptTypes as __dshNodeStripTypes } from "node:module";
import { Script as __DshVmScript } from "node:vm";
// iOS specialization: V8 has no WebAssembly (jitless), so Node's WASM-backed
// stripper throws on every call. Plain JS needs no stripping: let V8 parse it
// and pass it through. TypeScript still uses the original stripper, which
// reports its error rather than silently mis-transforming the program.
const __dshIosStripTypes = (source) => {
  if (typeof WebAssembly === "undefined") {
    try {
      new __DshVmScript("(async () => {\\n" + source + "\\n})");
      return source;
    } catch (_) {
      // Not plain JS (likely TypeScript): fall through to the real stripper.
    }
  }
  return __dshNodeStripTypes(source);
};
const stripTypeScriptTypes = __dshIosStripTypes;'''

MARKER = '__dshIosStripTypes'


def specialize_ptc(data):
    """Return the rewritten bytes; ``data`` is the shared composed input."""
    text = data.decode('utf-8')
    if text.count(BEFORE) != 1:
        raise ValueError('iOS PTC import anchor differs from composed input')
    if MARKER in text:
        raise ValueError('iOS PTC fallback is already present in composed input')
    return text.replace(BEFORE, AFTER).encode('utf-8')
