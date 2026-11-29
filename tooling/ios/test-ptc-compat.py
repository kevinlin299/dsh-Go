#!/usr/bin/env python3
"""Unit + behavior tests for the iOS PTC no-wasm fallback."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('ptc_compat', HERE / 'ptc-compat.py')
ptc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ptc)


class PtcCompatTest(unittest.TestCase):
    def test_exact_anchor(self):
        src = '// head\n' + ptc.BEFORE + '\n// tail\n'
        out = ptc.specialize_ptc(src.encode())
        self.assertEqual(out.count(ptc.BEFORE.encode()), 0)
        self.assertIn(ptc.MARKER.encode(), out)

    def test_missing_anchor_rejected(self):
        with self.assertRaises(ValueError):
            ptc.specialize_ptc(b'import x from "y";')

    def test_already_specialized_rejected(self):
        src = ptc.BEFORE + '\n' + ptc.MARKER + '\n'
        with self.assertRaises(ValueError):
            ptc.specialize_ptc(src.encode())

    def test_all_three_strip_sites_kept(self):
        # The three modes reference the (renamed-but-rebound) identifier; the
        # rewrite must leave those call sites untouched.
        src = (ptc.BEFORE + '\n'
               'stripTypeScriptTypes(STRIP_PREFIX + program + STRIP_SUFFIX);\n'
               'stripTypes: stripTypeScriptTypes,\n')
        out = ptc.specialize_ptc(src.encode()).decode()
        self.assertIn('stripTypeScriptTypes(STRIP_PREFIX + program + STRIP_SUFFIX)', out)
        self.assertIn('stripTypes: stripTypeScriptTypes', out)

    def test_rewritten_module_is_valid_js(self):
        # Parse the rewritten module with Node to catch syntax mistakes in the
        # injected block (imports are fine for --check with module goal).
        src = (ptc.BEFORE + '\n'
               'export function resolveMode(c){return stripTypeScriptTypes("return 1");}\n')
        out = ptc.specialize_ptc(src.encode())
        with tempfile.NamedTemporaryFile('w', suffix='.mjs', delete=False) as f:
            f.write(out.decode())
            path = f.name
        try:
            r = subprocess.run(['node', '--check', path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_behavior_plain_js_passes_without_wasm(self):
        # Simulate the exact fallback logic under `delete WebAssembly` and
        # confirm plain JS returns unchanged while TS still reaches the real
        # (here stubbed) stripper.
        js = r'''
        delete globalThis.WebAssembly;
        const { Script } = require('node:vm');
        const strip = (source) => {
          if (typeof WebAssembly === "undefined") {
            try { new Script("(async () => {\n" + source + "\n})"); return source; }
            catch (_) {}
          }
          return "REAL_STRIPPER_CALLED";
        };
        assert.equal(strip("return 1;"), "return 1;");
        assert.equal(strip("const x = await foo(); return x;"), "const x = await foo(); return x;");
        assert.equal(strip("let x: number = 1; return x;"), "REAL_STRIPPER_CALLED");
        assert.equal(strip("interface Foo { a: string } return 1;"), "REAL_STRIPPER_CALLED");
        console.log("OK");
        '''
        with tempfile.NamedTemporaryFile('w', suffix='.cjs', delete=False) as f:
            f.write('const assert = require("node:assert");\n' + js)
            path = f.name
        try:
            r = subprocess.run(['node', path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('OK', r.stdout)
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
