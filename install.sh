#!/bin/sh
# Self-contained bootstrap: dotfiles downloads this file alone and runs it in /.
set -eu
cd /
command -v python3 >/dev/null || {
    echo 'sherlock-kit: python3 >= 3.11 required' >&2
    exit 1
}
exec python3 -I -S -B - "$@" <<'PY'
import sys

if sys.version_info < (3, 11):
    sys.exit("sherlock-kit: python3 >= 3.11 required")
if sys.argv[1:]:
    sys.exit("usage: sh install.sh")

import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
from shlex import quote
import shutil
import subprocess
import tempfile

URL = "https://github.com/FridrichMethod/sherlock-kit"
SKILLS = ("sherlock-kit", "sherlock-kit-marlowe")
PACKAGE = Path("src/sherlock_kit")


def conflict(path):
    print(f"sherlock-kit: inspect and move the conflicting path before retrying: {path}",
          file=sys.stderr)
    sys.exit(3)


def directory(home, relative):
    """Only create directories under the user's home, never through a link."""
    path = home
    for part in Path(relative).parts:
        path /= part
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            conflict(path)
        path.mkdir(exist_ok=True)
    return path


def fetch(repo):
    # Ignore inherited Git repository/index and command configuration, including hooks.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "clone", "--quiet", "--depth=1", "--no-tags", "--branch=main",
                    "--", URL, repo], env=env, check=True, timeout=120)
    revision = subprocess.check_output(["git", "-C", repo, "rev-parse", "refs/heads/main"],
                                       env=env, text=True, timeout=10).strip()
    if not re.fullmatch("[0-9a-f]{40}", revision):
        sys.exit("sherlock-kit: expected a full Git commit")
    return revision


def snapshot(path):
    content = {}
    for file in path.rglob("*"):
        if file.is_symlink():
            conflict(file)
        if file.is_file():
            content[file.relative_to(path)] = file.read_bytes()
    return content


def prepare(tmp, versions):
    repo, stage = tmp / "checkout", tmp / "release"
    commit = fetch(repo)
    # Preserve each job's binding even if python3 now points at another interpreter.
    # The pythonX.Y name also outlives a patch upgrade, which removes a Homebrew keg.
    python = Path(sys._base_executable).absolute()
    minor = python.with_name(f"python3.{sys.version_info.minor}")
    python = minor if minor.exists() and minor.samefile(python) else python.resolve(strict=True)
    suffix = sha256(os.fsencode(python)).hexdigest()[:12]
    target = versions / f"{commit}-{suffix}"
    shutil.copytree(repo / PACKAGE, stage / PACKAGE)
    (stage / PACKAGE / "COMMIT").write_text(commit + "\n", encoding="ascii")
    data = stage / PACKAGE / "data"
    for skill in SKILLS:
        if not (data / "skills" / skill / "SKILL.md").stat().st_size:
            sys.exit(f"sherlock-kit: empty skill {skill}")
    for prefix in ("", "marlowe-"):
        for kind in ("workstation", "cluster"):
            rule = data / "rules" / f"{prefix}{kind}.md"
            if not rule.stat().st_size:
                sys.exit(f"sherlock-kit: empty rules {rule.name}")
    # A batch shell may have an older system python3, so use the selected path.
    (stage / "bin").mkdir()
    shutil.copyfile(repo / "bin/shk", stage / "bin/run.py")
    launcher = stage / "bin/shk"
    entry = quote(str(target / "bin/run.py"))
    launcher.write_text(f'#!/bin/sh\nexec {quote(str(python))} -I -S -B {entry} "$@"\n')
    launcher.chmod(0o700)
    if target.is_symlink():
        conflict(target)
    if target.exists():
        if not target.is_dir() or snapshot(target) != snapshot(stage):
            conflict(target)
    else:
        stage.rename(target)
    # A job may lack what the caller's shell set, such as a module's LD_LIBRARY_PATH.
    version = subprocess.check_output([target / "bin/shk", "--version"],
                                      env={"PATH": os.defpath}, text=True, timeout=10).strip()
    if not version.endswith(f"(git {commit})"):
        sys.exit("sherlock-kit: installed commit does not match checkout")
    return target, version


def missing_links(home, current):
    if current.is_symlink():
        if not re.fullmatch("versions/[0-9a-f]{40}-[0-9a-f]{12}", str(current.readlink())):
            conflict(current)
    elif current.exists():
        conflict(current)
    links = {directory(home, ".local/bin") / "shk": current / "bin/shk"}
    for client in (".codex", ".claude"):
        folder = directory(home, client + "/skills")
        for skill in SKILLS:
            links[folder / skill] = current / PACKAGE / "data/skills" / skill
    missing = {}
    for link, dest in links.items():
        if link.is_symlink():
            if link.readlink() != dest:
                conflict(link)
        elif link.exists():
            conflict(link)
        else:
            missing[link] = dest
    return missing


def install(home, root):
    versions = directory(root, "versions")
    current = root / "current"
    missing_links(home, current)  # reject conflicts before downloading
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        tmp = Path(scratch)
        target, version = prepare(tmp, versions)
        # One atomic pointer serves the CLI and all four skill directories.
        pending = tmp / "current"
        pending.symlink_to(target.relative_to(root))
        created = []
        try:
            # Other tools may have written into the shared directories during the fetch.
            for link, dest in missing_links(home, current).items():
                link.symlink_to(dest)
                created.append((link, dest))
            pending.replace(current)
        except OSError:
            for link, dest in created:
                if link.is_symlink() and link.readlink() == dest:
                    link.unlink()
            raise
    print(f"{version}: {home}/.local/bin/shk and both skills for Codex and Claude Code")


def main():
    os.umask(0o077)
    home = Path(os.environ.get("HOME", ""))
    if not home.is_absolute() or not home.is_dir() or home.resolve() == Path("/"):
        sys.exit("sherlock-kit: HOME must name the user's home directory")
    root = directory(home, ".local/share/sherlock-kit")
    fd = os.open(root / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("sherlock-kit: another install is running; retry when it has finished",
                  file=sys.stderr)
            sys.exit(75)
        install(home, root)


try:
    main()
except (OSError, subprocess.SubprocessError) as error:
    sys.exit(f"sherlock-kit: {error}")
PY
