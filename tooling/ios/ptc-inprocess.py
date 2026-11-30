"""iOS-only in-process execution path for the PTC run_code runtime.

iOS builds V8 without WebAssembly (jitless) and its virtual subprocess backend
cannot supply the control pipe the PTC worker needs, so every run_code call
fails at worker startup. This rewrite adds one in-process fallback: on the iOS
engine (detected by the absence of WebAssembly), `NodeExecution.run` evaluates
the program on the main thread with an AsyncFunction, wires bindings directly
to the host functions, and returns the exact result shape the executor expects
(`{logs, value?, error?, sandbox}`). Non-iOS hosts keep the original subprocess
path byte-for-byte, so the desktop/Android/HarmonyOS engines are unaffected.

Scope: a stateless, single-call execution. It supports plain-JS programs,
console output, and host bindings (tools), but not retained cross-call state.
The input is checked against the shared manifest before any rewrite.
"""

PTC_RUNTIME = 'node_modules/@deepseek-ai/dsh-ptc-runtime-node/lib/index.js'

# Anchor for the helper: the last import line of the module (unique).
IMPORT_ANCHOR = 'import { createBirpc } from "birpc";'

HELPER = IMPORT_ANCHOR + '''
// iOS specialization: in-process PTC execution (no subprocess, no control pipe).
import { inspect as __dshIosInspect } from "node:util";
const __dshIosInProcessRun = async (spec, bindings, config, mode) => {
  const render = (a) => typeof a === "string" ? a : __dshIosInspect(a, { depth: 4, maxArrayLength: 100, maxStringLength: 1e4 });
  const logs = [];
  const output = new OutputLedger(config.maxOutputBytes);
  let overflowed = false;
  const admit = (text) => {
    if (overflowed) return;
    if (!output.admit(text, logs)) overflowed = true;
  };
  const sandbox = { mode: spec.sandboxPolicy.mode, denied: false };
  const result = (error, value) => {
    if (overflowed) return { logs, error: { kind: "output-limit", message: "output limit exceeded" }, sandbox };
    if (error) return { logs, error, sandbox };
    if (value === void 0) return { logs, sandbox };
    let snapshot;
    try { snapshot = snapshotJsonValue(value); } catch (_) { snapshot = void 0; }
    if (snapshot === void 0) return { logs, error: { kind: "invalid-output", message: "program completion must be lossless JSON" }, sandbox };
    return { logs, value: encodePtcJsonWire(snapshot), sandbox };
  };
  let timer;
  let settled = false;
  let onAbort;
  const deadline = new Promise((_, reject) => {
    if (spec.timeoutMs !== null) timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      reject({ kind: "timeout", message: `execution deadline reached (${spec.timeoutMs}ms)` });
    }, spec.timeoutMs);
  });
  const aborted = new Promise((_, reject) => {
    const signal = spec.signal;
    if (signal) {
      onAbort = () => {
        if (settled) return;
        settled = true;
        reject({ kind: "abort", message: messageOf(signal.reason) });
      };
      if (signal.aborted) onAbort();
      else signal.addEventListener("abort", onAbort, { once: true });
    }
  });
  // A losing promise in Promise.race still rejects later (e.g. the executor's
  // finally aborts with "run_code settled" after a successful run). Without a
  // consumer that becomes an unhandledRejection and dsh-app-boot treats it as
  // a fatal load failure, so attach no-op handlers unconditionally.
  deadline.catch(() => {});
  aborted.catch(() => {});
  const globals = Object.create(null);
  const consoleShim = Object.create(null);
  for (const level of ["log", "info", "warn", "debug", "error"]) consoleShim[level] = (...args) => admit(args.map(render).join(" "));
  globals.console = consoleShim;
  for (const [name, namespace] of bindings) {
    if (name === "console") continue;
    const object = Object.create(null);
    for (const member of Object.keys(namespace.functions)) {
      object[member] = async (args) => {
        let detached;
        try { detached = snapshotJsonValue(args); } catch (_) { detached = void 0; }
        if (detached === void 0) throw new Error("binding arguments must be lossless JSON");
        return decodePtcJsonWire(await invokeBinding(namespace.functions[member], detached));
      };
    }
    globals[name] = object;
  }
  const AsyncFunction = (async () => {}).constructor;
  const body = mode.stripTypes(spec.program);
  const program = new AsyncFunction(...Object.keys(globals), "'use strict';\\n" + body);
  const cleanup = () => {
    settled = true;
    if (timer !== void 0) clearTimeout(timer);
    const signal = spec.signal;
    if (signal !== void 0 && signal !== null && onAbort !== void 0) signal.removeEventListener("abort", onAbort);
  };
  try {
    const value = await Promise.race([
      Promise.resolve().then(() => program(...Object.values(globals))),
      deadline,
      aborted
    ]);
    cleanup();
    return result(void 0, value);
  } catch (error) {
    cleanup();
    if (error && typeof error === "object" && typeof error.kind === "string") return result(error);
    return result({ kind: "exception", message: error instanceof Error ? (error.stack || error.message) : String(error) });
  }
};'''

# Anchor for the intercept: the unique head of NodeExecution.run (line ~1290).
RUN_ANCHOR = ('''	async run(spec) {
		if (spec.sandboxPolicy === void 0) throw new Error("ptc-runtime-node: run requires a resolved sandbox policy");
		if (!isAbsolute(spec.cwd) || spec.timeoutMs !== null && (!Number.isFinite(spec.timeoutMs) || spec.timeoutMs <= 0 || spec.timeoutMs > this.config.maxTimeoutMs)) throw new Error("ptc-runtime-node: run requires resolved cwd and timeout");
		const bindings = validateBindings(spec);''')

RUN_REPLACED = RUN_ANCHOR + '''
		// iOS has no WebAssembly (jitless) and its virtual subprocess backend
		// cannot supply the PTC control pipe: execute in-process instead.
		if (typeof WebAssembly === "undefined") return await __dshIosInProcessRun(spec, bindings, this.config, this.mode);'''

MARKER = '__dshIosInProcessRun'


def specialize_inprocess(data):
    """Return the rewritten bytes; ``data`` is the shared composed input."""
    text = data.decode('utf-8')
    if text.count(IMPORT_ANCHOR) != 1:
        raise ValueError('iOS PTC in-process import anchor differs from composed input')
    if text.count(RUN_ANCHOR) != 1:
        raise ValueError('iOS PTC in-process run anchor differs from composed input')
    if MARKER in text:
        raise ValueError('iOS PTC in-process fallback is already present in composed input')
    text = text.replace(IMPORT_ANCHOR, HELPER, 1)
    text = text.replace(RUN_ANCHOR, RUN_REPLACED, 1)
    return text.encode('utf-8')
