#!/usr/bin/env python3
"""iOS 15.x WebKit frontend rewrite: exact-match guards and behaviour.

A phone found a bundle that silently kept an unsupported construct; these
checks fail closed when the pinned input drifts and assert the rewrite removes
every construct WebKit 15.x cannot parse while leaving behaviour intact.
"""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    'frontend_compat', Path(__file__).with_name('frontend-compat.py'))
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)


class FrontendCompatTest(unittest.TestCase):
    def test_entry_static_blocks_rewritten(self):
        # Both guards must be present together: specialize rewrites all edits.
        source = ('class G8{' + compat.STATIC_BLOCKS[0][0] + '};'
                  'class Hs{' + compat.STATIC_BLOCKS[1][0] + '}').encode()
        out = compat.specialize_js('entry', source).decode()
        for before, _ in compat.STATIC_BLOCKS:
            self.assertNotIn(before, out)
            self.assertIn(before[len('static{'):-1], out)  # original body preserved
        self.assertEqual(out.count('static #dshIos15Init'), 2)

    def test_entry_guard_is_exact(self):
        # A changed pin must fail the build, never silently pass through.
        with self.assertRaises(ValueError):
            compat.specialize_js('entry', b'class X{static{other()}}')

    def test_vendor_lookbehind_rewritten(self):
        source = ('var re=' + compat.MAILTO_LOOKBEHIND + ';use(re)').encode()
        out = compat.specialize_js('vendor', source).decode()
        self.assertNotIn(compat.MAILTO_LOOKBEHIND, out)
        self.assertIn('Object.assign(', out)
        self.assertIn('RegExp.prototype.exec.call', out)

    def test_vendor_guard_is_exact(self):
        with self.assertRaises(ValueError):
            compat.specialize_js('vendor', b'var re=/(?<=x)y/;')

    def test_html_shim_injected_once(self):
        out = compat.specialize_html(b'<html><head><title>x</title></head></html>').decode()
        self.assertEqual(out.count('data-dsh-ios15-compat="1"'), 1)
        self.assertIn('URL.canParse', out)
        self.assertIn('<head><script', out)

    def test_html_guard_is_exact(self):
        with self.assertRaises(ValueError):
            compat.specialize_html(b'<html>no head</html>')

    def test_client_lookbehinds_rewritten(self):
        self.assertEqual(len(compat.CLIENT_LOOKBEHIND), 3)
        for name, (before, _) in compat.CLIENT_LOOKBEHIND.items():
            source = ('var re=' + before + ';use(re)').encode()
            out = compat.specialize_client(name, source).decode()
            self.assertNotIn(before, out)
            self.assertIn('Object.assign(', out)
            self.assertIn('RegExp.prototype.exec.call', out)

    def test_client_guard_is_exact(self):
        name = next(iter(compat.CLIENT_LOOKBEHIND))
        with self.assertRaises(ValueError):
            compat.specialize_client(name, b'var re=/(?<=x)y/;')

    def test_shim_does_not_touch_login(self):
        # The shim only adds a missing standard API; no auth/transport changes.
        self.assertNotIn('token', compat.HTML_SHIM)
        self.assertNotIn('credential', compat.HTML_SHIM.lower())
        self.assertNotIn('fetch', compat.HTML_SHIM)


if __name__ == '__main__':
    unittest.main()
