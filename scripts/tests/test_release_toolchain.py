"""A selected release compiler wins over the checkout's toolchain and is reproducible."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
ACTION = yaml.safe_load((ROOT / '.github/actions/release-toolchain/action.yml').read_text())
VERIFY = ACTION['runs']['steps'][1]
FLOOR, NEWER = '1.95.0', '1.97.0'


@unittest.skipUnless(shutil.which('rustup') and shutil.which('bash'), 'needs rustup and bash')
class ReleaseToolchainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        installed = subprocess.check_output(['rustup', 'toolchain', 'list'], text=True)
        if not all(re.search(rf'^{re.escape(version)}-', installed, re.M) for version in (FLOOR, NEWER)):
            raise unittest.SkipTest('needs the two recorded fast-suite Rust versions')

    def test_action_uses_the_resolved_setup_output(self):
        self.assertEqual(ACTION['outputs']['name']['value'], '${{ steps.toolchain.outputs.name }}')
        self.assertEqual(VERIFY['env']['RUSTUP_TOOLCHAIN'], '${{ steps.toolchain.outputs.name }}')
        self.assertEqual(ACTION['outputs']['identity']['value'], '${{ steps.verify.outputs.identity }}')

    def test_conflicting_checkout_package_and_identity(self):
        import tempfile
        with tempfile.TemporaryDirectory(prefix='atlas-release-toolchain-') as directory:
            root = Path(directory)
            (root / 'rust-toolchain.toml').write_text(f'[toolchain]\nchannel = "{NEWER}"\n')
            (root / 'Cargo.toml').write_text(
                '[package]\nname = "release-toolchain-fixture"\nversion = "0.1.0"\n'
                f'edition = "2021"\nrust-version = "{NEWER}"\n')
            (root / 'src').mkdir()
            (root / 'src/lib.rs').write_text('pub fn value() -> u8 { 7 }\n')
            output = root / 'output'
            env = dict(os.environ, CARGO_HOME=str(root / 'cargo-home'),
                       CARGO_TARGET_DIR=str(root / 'target'), CARGO_NET_OFFLINE='true',
                       CARGO_BUILD_JOBS='1', RUSTUP_AUTO_INSTALL='0', GITHUB_OUTPUT=str(output))
            env.pop('RUSTUP_TOOLCHAIN', None)
            env.pop('RUSTUP_OVERRIDE_HOST_TRIPLE', None)

            def run(args, selected=None, expected=''):
                scoped = dict(env, EXPECTED_IDENTITY=expected)
                if selected is not None:
                    scoped['RUSTUP_TOOLCHAIN'] = selected
                return subprocess.run(args, cwd=root, env=scoped, capture_output=True, text=True, timeout=45)

            def identity(selected, expected=''):
                output.unlink(missing_ok=True)
                result = run(['bash', '-ec', VERIFY['run']], selected, expected)
                return result, output.read_text().strip().removeprefix('identity=') if output.exists() else ''

            self.assertIn(NEWER, run(['rustc', '--version']).stdout)
            self.assertEqual(run(['cargo', 'generate-lockfile', '--offline']).returncode, 0)
            package = ['cargo', 'package', '--offline', '--locked', '--allow-dirty']
            unbound = run(package)
            self.assertEqual(unbound.returncode, 0, unbound.stderr)
            observed, floor_identity = identity(FLOOR)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            self.assertIn(f'rustc {FLOOR}', observed.stdout)
            self.assertIn(f'cargo {FLOOR}', observed.stdout)
            self.assertRegex(floor_identity, r'^[0-9a-f]{64}$')
            # The same package must fail at the real (lower) release floor.
            bound = run(package, FLOOR)
            self.assertNotEqual(bound.returncode, 0)
            self.assertIn('requires rustc', bound.stderr)
            self.assertIn(FLOOR, bound.stderr)
            again, repeated = identity(FLOOR, floor_identity)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(repeated, floor_identity)
            mismatch, invalid = identity(NEWER, floor_identity)
            self.assertNotEqual(mismatch.returncode, 0)
            self.assertIn('differs from the validated job', mismatch.stderr)
            self.assertEqual(invalid, '')
            absent, invalid = identity('')
            self.assertNotEqual(absent.returncode, 0)
            self.assertEqual(invalid, '')
            # A checkout that actually supports the floor must package there.
            manifest = root / 'Cargo.toml'
            manifest.write_text(manifest.read_text().replace(NEWER, FLOOR))
            fixed = run(package, FLOOR)
            self.assertEqual(fixed.returncode, 0, fixed.stderr)


if __name__ == '__main__':
    unittest.main()
