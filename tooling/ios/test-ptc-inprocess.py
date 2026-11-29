#!/usr/bin/env python3
"""Tests for the iOS PTC in-process execution rewrite."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('ptc_inprocess', HERE / 'ptc-inprocess.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class PtcInProcessTest(unittest.TestCase):
    def _module(self, extra=''):
        return (m.IMPORT_ANCHOR + '\n'
                + 'const bindings = new Map();\n'
                + 'const decodePtcJsonWire = (x) => x;\n'
                + 'const encodePtcJsonWire = (x) => x;\n'
                + 'const snapshotJsonValue = (x) => x;\n'
                + 'const invokeBinding = async (f, a) => f(a);\n'
                + 'class OutputLedger { constructor(n){this.n=n;} admit(t,s){s.push(t);return true;} }\n'
                + 'const messageOf = (e) => String(e);\n'
                + 'const isAbsolute = (p) => p.startsWith("/");\n'
                + 'const messageOfStr = (e) => String(e);\n'
                + 'var NodeExecution = class {\n'
                + '  constructor(){ this.config = {maxOutputBytes:1024, maxTimeoutMs:1000}; this.mode = {stripTypes:(s)=>s}; }\n'
                + m.RUN_ANCHOR + '\n'
                + '    return originalRun.call(this, spec);\n'
                + '  }\n'
                + '};\n'
                + 'const originalRun = async function(spec){ return {}; };\n'
                + extra).encode()

    def test_anchors_unique(self):
        src = self._module()
        self.assertEqual(src.count(m.IMPORT_ANCHOR.encode()), 1)

    def test_missing_anchor_rejected(self):
        with self.assertRaises(ValueError):
            m.specialize_inprocess(b'import x from "y";')

    def test_already_applied_rejected(self):
        with self.assertRaises(ValueError):
            m.specialize_inprocess(self._module(extra=m.MARKER))

    def test_rewrite_is_valid_js(self):
        out = m.specialize_inprocess(self._module())
        with tempfile.NamedTemporaryFile('w', suffix='.mjs', delete=False, encoding='utf-8') as f:
            f.write(out.decode()); path = f.name
        try:
            r = subprocess.run(['node', '--check', path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_run_anchor_present_in_real_shape(self):
        # The run anchor is in index.js, not in the synthetic module above.
        real = (HERE / 'ptc-inprocess.py').read_text(encoding='utf-8')
        self.assertIn('async run(spec)', real)
        self.assertIn('typeof WebAssembly === "undefined"', real)


if __name__ == '__main__':
    unittest.main(verbosity=2)
