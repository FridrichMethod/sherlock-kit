"""Home installation from a disposable local Git remote, including a same-version upgrade."""

import fcntl
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fakes import ROOT, SRC

SKILLS = ("sherlock-kit", "sherlock-kit-marlowe")
GIT = """#!/bin/sh
set -eu
test -z "${GIT_DIR-}${GIT_INDEX_FILE-}${GIT_WORK_TREE-}" || exit 91
test "$PWD" = / || exit 92
test -z "${FAIL_GIT-}" || exit 93
# git 1.8.3.1 of RHEL 7 knows neither option.
case " $* " in *" --no-tags "* | *" -C "*) exit 95 ;; esac
if [ "$1" = clone ] && [ -n "${RACE_LINK-}" ]; then
    ln -s "$HOME/mine" "$RACE_LINK"
fi
exec "$REAL_GIT" -c protocol.allow=never -c protocol.file.allow=always \\
    -c "url.$ORIGIN.insteadOf=https://github.com/FridrichMethod/sherlock-kit" "$@"
"""


class HomeInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / "user's home"
        self.home.mkdir()
        self.root = self.home / ".local/share/sherlock-kit"
        self.cli = self.home / ".local/bin/shk"
        self.skills = [
            self.home / client / "skills" / name
            for client in (".agents", ".claude")
            for name in SKILLS
        ]
        self.upstream = self.tmp / "origin"
        self.upstream.mkdir()
        self.git("init", "-q", "-b", "main")
        shutil.copytree(
            SRC / "sherlock_kit",
            self.upstream / "src/sherlock_kit",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copytree(ROOT / "bin", self.upstream / "bin")
        self.first = self.publish()
        self.git("tag", "v1")
        self.tools = self.tmp / "tools"
        self.tools.mkdir()
        (self.tools / "git").write_text(GIT)
        (self.tools / "git").chmod(0o755)
        (self.tools / "python3").symlink_to(sys.executable)
        (self.tmp / "sitecustomize.py").write_text("import os; os._exit(94)\n")
        (self.tmp / "sherlock_kit.py").write_text("raise AssertionError\n")
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:{os.environ['PATH']}",
            "PYTHONPATH": str(self.tmp),
            "GIT_DIR": str(self.tmp / "bad"),
            "GIT_WORK_TREE": str(self.tmp),
            "GIT_INDEX_FILE": str(self.tmp / "foo"),
            "ORIGIN": self.upstream.as_uri(),
            "REAL_GIT": shutil.which("git"),
        }

    def git(self, *argv):
        env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *argv],
            cwd=self.upstream,
            env=env,
            text=True,
        ).strip()

    def publish(self):
        self.git("add", "src", "bin")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def sync(self, status=0, **env):
        run = subprocess.run(
            ["/bin/sh", ROOT / "install.sh"],
            cwd=self.tmp,
            env={**self.env, **env},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(run.returncode, status, run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        return run

    def replace_python(self, start=":", base=None):
        """Simulate another installation interpreter, one that runs `start` first."""
        alternate = self.tools / "python3"
        alternate.unlink()
        base = str(base or alternate)
        driver = f"import sys; sys._base_executable = {base!r}; exec(sys.stdin.read())"
        python = shlex.quote(sys.executable)
        alternate.write_text(
            f"#!/bin/sh\n{start}\n"
            'if [ "$4" = "-" ]; then\n'
            f"    exec {python} -I -S -B -c {shlex.quote(driver)}\n"
            "fi\n"
            f'exec {python} "$@"\n'
        )
        alternate.chmod(0o755)

    def call(self, path, *args):
        # The interpreter from setup stays usable with no python3 on the job PATH.
        return subprocess.check_output(
            [path, *args],
            cwd=self.tmp,
            env={**self.env, "PATH": "/nonexistent"},
        )

    def check_active(self, commit):
        release = self.cli.resolve().parents[1]
        self.assertEqual(release.parent, self.root / "versions")
        self.assertRegex(release.name, rf"^{commit}-[0-9a-f]{{12}}$")
        self.assertEqual(self.cli.resolve(), release / "bin/shk")
        self.assertIn(f"(git {commit})", self.call(self.cli, "--version").decode())
        for skill in self.skills:
            self.assertTrue(skill.is_dir())
            source = self.upstream / "src/sherlock_kit/data/skills" / skill.name / "SKILL.md"
            self.assertEqual((skill / "SKILL.md").read_bytes(), source.read_bytes())
        self.assertEqual(sorted(os.listdir(self.home)), [".agents", ".claude", ".local"])
        self.assertFalse((self.home / ".claude/rules").exists())
        self.assertEqual(list(self.root.rglob("__pycache__")), [])

    def test_sync_selects_untagged_main_preserving_existing_job_paths(self):
        self.sync()
        self.check_active(self.first)
        for site, prefix in (("sherlock", ""), ("marlowe", "marlowe-")):
            for kind in ("workstation", "cluster"):
                rules = SRC / "sherlock_kit/data/rules" / f"{prefix}{kind}.md"
                self.assertEqual(
                    self.call(self.cli, "--site", site, "rules", kind), rules.read_bytes()
                )
        job = self.cli.resolve()
        original = self.call(job, "--version")
        self.skills[1].unlink()
        self.sync()
        self.check_active(self.first)
        for name in SKILLS:
            skill = self.upstream / "src/sherlock_kit/data/skills" / name / "SKILL.md"
            skill.write_bytes(skill.read_bytes() + b"\nNew instructions\n")
        latest = self.publish()
        self.sync()
        self.check_active(latest)
        self.assertNotEqual(self.first, latest)
        self.assertEqual(self.call(job, "--version"), original)

    def test_new_interpreter_keeps_the_old_job_launcher(self):
        self.sync()
        job = self.cli.resolve()
        version = self.call(job, "--version")
        self.replace_python()
        self.sync()
        self.assertNotEqual(job, self.cli.resolve())
        self.check_active(self.first)
        self.assertEqual(self.call(job, "--version"), version)

    def test_patch_upgrade_of_the_interpreter_keeps_the_launcher(self):
        self.replace_python()
        names = ("python3", f"python3.{sys.version_info.minor}")
        old, new = self.tmp / "keg-1", self.tmp / "keg-2"
        old.mkdir()
        (self.tools / "python3").rename(old / "python")
        for name in names:
            (self.tools / name).symlink_to(old / "python")
        self.sync()
        # Homebrew replaces the versioned directory and links both names again.
        old.rename(new)
        for name in names:
            (self.tools / name).unlink()
            (self.tools / name).symlink_to(new / "python")
        self.check_active(self.first)

    def test_upgrade_of_a_macos_homebrew_keg_keeps_the_launcher(self):
        # A macOS framework build reports its keg path, not the name on PATH.
        keg, opt = self.tmp / "Cellar/python@3/1", self.tmp / "opt/python@3"
        python = keg / f"bin/python3.{sys.version_info.minor}"
        self.replace_python(base=python)
        python.parent.mkdir(parents=True)
        (self.tools / "python3").rename(python)
        (self.tools / "python3").symlink_to(python)
        opt.parent.mkdir()
        opt.symlink_to(keg)
        self.sync()
        opt.unlink()
        opt.symlink_to(keg.rename(keg.with_name("2")))
        self.check_active(self.first)

    def test_launcher_is_independent_of_an_active_venv(self):
        venv = self.tmp / "venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
        self.sync(PATH=f"{venv / 'bin'}:{self.env['PATH']}")
        self.assertNotIn(str(venv), self.cli.read_text())

    def test_interpreter_that_needs_a_loaded_module_is_refused(self):
        self.sync()
        previous = self.cli.resolve()
        self.replace_python('test -n "${MODULE-}" || exit 127')
        self.sync(1, MODULE="loaded")
        self.assertEqual(self.cli.resolve(), previous)
        self.check_active(self.first)

    def test_failed_download_or_incomplete_release_keeps_previous_selection(self):
        self.sync()
        self.sync(1, FAIL_GIT="1")
        self.check_active(self.first)
        cli = self.upstream / "src/sherlock_kit/cli.py"
        working = cli.read_text()
        cli.write_text('raise SystemExit("broken")\n')
        self.publish()
        self.sync(1)
        self.check_active(self.first)
        cli.write_text(working)
        (self.upstream / "src/sherlock_kit/data/skills/sherlock-kit-marlowe/SKILL.md").unlink()
        self.publish()
        self.sync(1)
        self.assertIn(self.first, self.call(self.cli, "--version").decode())
        self.assertTrue(all((path / "SKILL.md").is_file() for path in self.skills))

    def test_foreign_launcher_or_skill_is_preserved(self):
        for path in [self.cli, *self.skills]:
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("mine")
                self.assertIn(str(path), self.sync(3).stderr)
                self.assertEqual(path.read_text(), "mine")
                self.assertFalse((self.root / "current").is_symlink())
                self.assertFalse(any(f.is_symlink() for f in [self.cli, *self.skills]))
                path.unlink()

    def test_skills_of_other_tools_in_the_same_folder_are_left_alone(self):
        folder = self.home / ".agents/skills"
        (folder / "other/nested").mkdir(parents=True)
        (folder / "other/nested/SKILL.md").write_text("theirs")
        (folder / "linked").symlink_to(self.tmp / "missing")
        folder.chmod(0o755)
        self.sync()
        (self.upstream / "src/sherlock_kit/extra").write_text("new commit")
        latest = self.publish()
        self.sync()
        self.check_active(latest)
        self.assertEqual(sorted(os.listdir(folder)), ["linked", "other", *SKILLS])
        self.assertEqual((folder / "other/nested/SKILL.md").read_text(), "theirs")
        self.assertEqual((folder / "linked").readlink(), self.tmp / "missing")
        self.assertEqual(folder.stat().st_mode & 0o777, 0o755)

    def test_foreign_link_created_during_fetch_is_preserved(self):
        self.sync()
        previous = self.cli.resolve()
        (self.upstream / "src/sherlock_kit/extra").write_text("new commit")
        self.publish()
        link = self.skills[-1]
        link.unlink()
        self.sync(3, RACE_LINK=str(link))
        self.assertEqual(link.readlink(), self.home / "mine")
        self.assertEqual(self.cli.resolve(), previous)

    def test_symlink_parent_and_dangling_launcher_are_refused(self):
        other = self.tmp / "elsewhere"
        other.mkdir()
        for name in (".agents/skills", ".claude"):
            with self.subTest(folder=name):
                folder = self.home / name
                folder.parent.mkdir(exist_ok=True)
                folder.symlink_to(other)
                self.assertIn(str(folder), self.sync(3).stderr)
                self.assertEqual(list(other.iterdir()), [])
                folder.unlink()
        self.cli.symlink_to(other / "missing")
        self.sync(3)
        self.assertEqual(self.cli.readlink(), other / "missing")

    def test_busy_or_locally_edited_install(self):
        self.sync()
        with (self.root / "lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("another install is running", self.sync(75).stderr)
        self.check_active(self.first)
        path = self.skills[0] / "SKILL.md"
        path.write_text("local change")
        self.sync(3)
        self.assertEqual(path.read_text(), "local change")

    def test_bad_home_and_missing_python(self):
        for home in ("", "/", "relative"):
            self.assertIn("HOME", self.sync(1, HOME=home).stderr)
        self.assertIn("python3", self.sync(1, PATH="/nonexistent").stderr)
        self.assertEqual(list(self.home.iterdir()), [])
