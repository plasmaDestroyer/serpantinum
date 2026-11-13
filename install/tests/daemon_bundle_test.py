#!/usr/bin/env python3
"""Bundle and deployment checks; all writes and processes use temporary fixtures."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]


def write(path, text, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if executable:
        path.chmod(0o755)


class CoreBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="serpantinum-bundle-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.project = self.tmp / "project"
        self.bundle = self.tmp / "bundle"
        self.home = self.tmp / "home"
        self.stubs = self.tmp / "stubs"
        self.runtime = self.home / ".local/share/serpantinum"
        self.core = '''#!/usr/bin/env bash
if [ -e /proc/$$/fd/9 ]; then echo 'inherited shell lock' >&2; exit 2; fi
case "$1" in
    --version) echo 'serpantinum-core 0.3.0';;
    brightness) echo bundled;;
    *) echo "$1" >> "$TEST_CORE_LOG"
       [ "$1" = "${TEST_CORE_FAIL:-}" ] && exit 1
       exit 0;;
esac
'''
        # audio answers `version`, the others `--version`, like the real daemons
        self.daemons = {
            "serpantinum-core": self.core,
            "serpantinum-audio": "#!/bin/sh\n[ \"$1\" = version ] && echo 'serpantinum-audio 0.3.0'\nexit 0\n",
            "serpantinum-gamma": "#!/bin/sh\n[ \"$1\" = --version ] && echo 'serpantinum-gamma 0.3.0'\nexit 0\n",
        }
        self.archives = self.tmp / "archives"
        self.pins = {}
        for name, script in self.daemons.items():
            unpack = self.tmp / "unpack" / name
            write(unpack / f"usr/bin/{name}", script, True)
            write(unpack / f"usr/share/licenses/{name}/LICENSE", "test license")
            archive = self.archives / f"{name}-0.3.0-x86_64-linux.tar.gz"
            archive.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive, "w:gz") as out:
                out.add(unpack / "usr", arcname="usr")
            self.pins[name] = {"version": "0.3.0", "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
        write(self.project / "src/assets/daemons.json", json.dumps(self.pins))
        write(self.project / "version.txt", "2.4.2\n")
        write(self.project / "bin/serpantinum", "#!/bin/sh\necho shell\n", True)
        write(self.stubs / "curl", '''#!/bin/bash
url=""
while [ "$#" -gt 0 ]; do
    case "$1" in https://*) url="$1";; esac
    if [ "$1" = -o ]; then cp "$TEST_ARCHIVES/${url##*/}" "$2"; exit; fi
    shift
done
exit 1
''', True)
        # deploy_package links /usr/local/bin with sudo; never touch the host from a test
        write(self.stubs / "sudo", "#!/bin/sh\nexit 0\n", True)
        self.env = dict(os.environ, HOME=str(self.home),
                        PATH=f"{self.stubs}:{os.environ['PATH']}",
                        TEST_ARCHIVES=str(self.archives), TEST_PROJECT=str(self.project),
                        TEST_BUNDLE=str(self.bundle), TEST_CORE_LOG=str(self.tmp / "core.log"))
        self.env.pop("SERPANTINUM_DIR", None)
        self.env.pop("MAIN_QML", None)
        self.env.pop("SERPANTINUM_STAGE_LIBEXEC_DIR", None)
        self.env.update(
            XDG_DATA_HOME=str(self.home / ".local/share"),
            XDG_STATE_HOME=str(self.home / ".local/state"),
            XDG_CONFIG_HOME=str(self.home / ".config"),
            XDG_CACHE_HOME=str(self.home / ".cache"),
            QS_STATE_DIR=str(self.home / ".local/state/serpantinum"),
            SERPANTINUM_SKIP_DAEMON_RESTART="1",
        )

    def shell(self, code, **kwargs):
        result = subprocess.run(["bash", "-c", code], env=self.env, text=True,
                                capture_output=True, timeout=15, **kwargs)
        return result

    def prepare(self):
        return self.shell(f'source "{REPO}/install/modules/bundle.sh"; bundle_daemons "$TEST_PROJECT" "$TEST_BUNDLE"')

    def test_pins_match_arch_packages(self):
        pins = json.loads((REPO / "src/assets/daemons.json").read_text())
        for package in ("serpantinum", "serpantinum-git"):
            for name, pin in pins.items():
                with self.subTest(package=package, daemon=name):
                    var = "_" + name.removeprefix("serpantinum-") + "ver"
                    result = self.shell(f'''source "{REPO}/packaging/aur/{package}/PKGBUILD"
echo "${var}"
for i in "${{!source[@]}}"; do case "${{source[$i]}}" in {name}-*) echo "${{sha256sums[$i]}}";; esac; done
''')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.splitlines(), [pin["version"], pin["sha256"]])

    def test_download_and_offline_bundle(self):
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        shutil.copytree(self.bundle / "bin", self.project / "bin", dirs_exist_ok=True)
        shutil.copytree(self.bundle / "licenses", self.project / "licenses")
        write(self.stubs / "curl", "#!/bin/sh\nexit 99\n", True)
        self.assertEqual(self.prepare().returncode, 0)
        self.assertEqual((self.bundle / "licenses/serpantinum-core/LICENSE").read_text(), "test license")

    def test_bad_checksum_or_version_preserves_destination(self):
        write(self.bundle / "bin/serpantinum-core", "previous")
        for field, value in (("sha256", "0" * 64), ("version", "9.9.9")):
            with self.subTest(field=field):
                pins = dict(self.pins, **{"serpantinum-core": dict(self.pins["serpantinum-core"], **{field: value})})
                write(self.project / "src/assets/daemons.json", json.dumps(pins))
                # Also check Bash conditional callers cannot suppress validation failures.
                result = self.shell(f'''source "{REPO}/install/modules/bundle.sh"
if bundle_daemons "$TEST_PROJECT" "$TEST_BUNDLE"; then exit 99; fi
''')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.bundle / "bin/serpantinum-core").read_text(), "previous")
        write(self.project / "src/assets/daemons.json", json.dumps(self.pins))
        write(self.project / "bin/serpantinum-core", "#!/bin/sh\necho 'serpantinum-core 0.3.0'\nexit 2\n", True)
        write(self.project / "licenses/serpantinum-core/LICENSE", "test license")
        self.assertNotEqual(self.prepare().returncode, 0)
        self.assertEqual((self.bundle / "bin/serpantinum-core").read_text(), "previous")

    def test_launchers_use_bundle_and_restart_core(self):
        self.assertEqual(self.prepare().returncode, 0)
        (self.project / "libexec").mkdir()
        shutil.copy(self.bundle / "bin/serpantinum-core", self.project / "libexec/serpantinum-core")
        for name in ("serpantinum", "serpantinumd"):
            source = (REPO / "bin" / name).read_text()
            source = source.replace("/tmp/serpantinumd", str(self.tmp / "serpantinumd"))
            write(self.project / "bin" / name, source, True)
        write(self.project / "src/scripts/caching.sh", 'export MAIN_QML="$SERPANTINUM_DIR/quickshell/Shell.qml"\n')
        write(self.project / "src/scripts/config.sh", '''get_setting() { echo '{"language":"en"}'; }
''')
        write(self.project / "src/scripts/i18n.sh", 't() { echo "$1"; }\n')
        for script in ("scripts/gamma.sh", "scripts/migrate_easyeffects.sh",
                       "quickshell/guide/wellbeing/launch_daemon.sh"):
            write(self.project / "src" / script, "#!/bin/sh\nexit 0\n", True)
        write(self.stubs / "serpantinum-core", "#!/bin/sh\necho wrong-core; exit 99\n", True)
        write(self.stubs / "pkill", "#!/bin/sh\nexit 0\n", True)
        write(self.stubs / "quickshell", '#!/bin/sh\necho shell >> "$TEST_CORE_LOG"\n', True)
        cli = self.shell('"$TEST_PROJECT/bin/serpantinum" brightness get')
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(cli.stdout.strip(), "bundled")
        daemon = self.shell('"$TEST_PROJECT/bin/serpantinumd" start')
        self.assertEqual(daemon.returncode, 0, daemon.stderr)
        self.assertEqual(Path(self.env["TEST_CORE_LOG"]).read_text().splitlines(), ["quit", "start", "shell", "quit"])
        self.env["TEST_CORE_FAIL"] = "start"
        daemon = self.shell('"$TEST_PROJECT/bin/serpantinumd" start')
        self.assertNotEqual(daemon.returncode, 0)
        self.assertEqual(Path(self.env["TEST_CORE_LOG"]).read_text().splitlines()[-2:], ["quit", "start"])


if __name__ == "__main__":
    unittest.main()
