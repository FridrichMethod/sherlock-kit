# Contributing

Read [AGENTS.md](AGENTS.md), [README.md](README.md), the
[command reference](docs/cli.md) and [docs/design.md](docs/design.md) first.
Keep changes small and preserve other people's work. Commits use
conventional messages (`feat:`, `fix:`, `docs:`, `test:`, ...), stage files by
explicit path and carry no agent attribution.

## Checkouts and worktrees

The owner's development checkout lives at `~/data/repos/sherlock-kit`. It is a
working copy only: apart from its own development environment, never install
from it, link to it or point a project at it; installs come from `main` on GitHub
or an editable install of a tree you chose (see
[docs/install.md](docs/install.md)). The user installer takes the newest commit of
`main`, so a commit pushed there is released to them, tagged or not: push only
commits that passed the checks below, with a changelog entry for what changes
for callers.
Concurrent writers each use their own branch and Git worktree (for example
`.worktrees/<name>`, ignored by Git); reviewers are read-only. Only the lead
merges to `main` and tags releases.

Task plans, worker handoffs and check logs live in the main checkout's ignored
`.state/<task>/`, which is the durable task storage. `git worktree remove`
deletes the ignored files inside a worktree, a `.state/` of its own included,
so copy evidence to the main checkout before removing a worktree. The
wheelhouse destination under `.state/` in the commands below is a disposable
build input, not task storage.

## Checks

Write documentation in English using printable ASCII, tabs and newlines only,
with no exceptions; [AGENTS.md](AGENTS.md) defines the covered filenames. The
English documentation hook rejects non-ASCII characters and other control
characters. The language requirement is also checked during review.

Ordinary tests need no credentials, no Sherlock or Marlowe connection and no
GPU. They run
the real remote `sh` programs locally through a fake `ssh`, fake Slurm binaries
and real `rsync`. The suite stays hermetic even inside a Slurm job: importing
`tests/fakes` (both `tests/run_suite.py` and `python3 -m unittest discover -s tests`
do) removes inherited `SLURM_*`, `SBATCH_*`, `SQUEUE_*`, `SACCT_*`, `SCANCEL_*`,
`SHK_*` (except `SHK_BUILD_PYTHON`, `SHK_TEST_WHEELHOUSE` and `SHK_REQUIRE_ALL`) and `SHERLOCK_KIT_*`
variables and exported shell functions, and puts blocking stubs for every Slurm
client on `PATH` behind each test's fakes and ahead of the system ones. The
tripwire also blocks a real `ssh`, so a test that misses its fake cannot reach a
cluster through an open control master. A stub
blocks the call (exit 97, a message on stderr) and logs it. `tests/run_suite.py`,
which CI and the checks below use, fails a run in which any test reached a stub;
under `unittest discover` only the test's own assertions decide the result. A
`TMPDIR` that cannot execute files (the tests write their fakes there) is
refused. Install `rsync`, `dash` and the `en_US.UTF-8` locale (the bash test of
the byte-wise job id match needs a UTF-8 locale and is skipped without it), then
set up a development environment once (`.venv*/` is ignored by Git):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/pre-commit install
python3 -m venv .venv-build
.venv-build/bin/python -m pip install 'build>=1.2.2,<2' 'setuptools>=80'
.venv-build/bin/python -B tests/prepare_wheelhouse.py --project . --dest .state/test-wheelhouse
```

Run the hooks before each commit (the installed hook checks staged files).
Run the authoritative suite after committing so packaging checks that revision:

```sh
.venv/bin/pre-commit run --all-files
SHK_BUILD_PYTHON="$PWD/.venv-build/bin/python" \
SHK_TEST_WHEELHOUSE="$PWD/.state/test-wheelhouse" \
SHK_REQUIRE_ALL=1 .venv/bin/python -B tests/run_suite.py
git diff --check
```

- pre-commit runs ruff (lint and format), mypy on `src/` and `bin/shk`
  (fully annotated, `[tool.mypy]` in `pyproject.toml`), shellcheck `--shell=sh`
  and shfmt on the installer and remote programs, mdformat on the documentation (never on
  package data: the rules and the skill are delivered byte for byte) and the
  usual file checks, plus the English documentation hook. Tests are linted,
  not type-checked. The `ruff` and `mypy`
  pins in the `dev` extra equal the ruff-pre-commit and mirrors-mypy `rev`s;
  bump each pin together with its hook.
- Tests use `unittest` and bounded Hypothesis properties; `tests/run_suite.py`
  runs them all. Hypothesis has no example database and stores temporary data
  under the suite's disposable tripwire directory, regardless of inherited settings.
- Run the suite on the oldest and newest supported Pythons (3.11 and 3.14; CI runs
  both). With `CI` or `SHK_REQUIRE_ALL` set, any skip fails the run; without
  both `SHK_BUILD_PYTHON` and `SHK_TEST_WHEELHOUSE` the packaging tests skip,
  so that run is not a release check. Supplied paths must be absolute and valid.
- The packaging tests build committed `HEAD` (`git archive`), not the working tree:
  commit first, then rerun on the clean revision.
- Preparation may download wheels; the suite and its installation subprocesses
  are offline. `prepare_wheelhouse.py` reads committed metadata and backend hooks,
  putting runtime wheels in `runtime/` and build requirements in `build/`. Use a
  fresh destination after dependency changes and for each Python/platform pair;
  `--constraint FILE` can constrain a dedicated lower-bound check. The helper
  refuses stale nonempty destinations. No environment is borrowed by target installs.
- Packaging uses the default PyPA build flow: sdist first, then wheel from the
  sdist. Wheel, sdist, editable and two-hop source-launcher checks use fresh
  environments, normal dependency resolution and the prepared wheelhouse.
- Use `python3 -B` (or `PYTHONDONTWRITEBYTECODE=1`) so no `__pycache__` lands in
  a source checkout that package consumers or rsync would see. `python3 -I` ignores
  `PYTHONPATH`; use `PYTHONPATH=src python3 -B -m sherlock_kit` for repository code.

## Boundaries

- Python runs on 3.11 to 3.14 (no newer syntax or APIs). Prefer standard-library
  mechanisms where sufficient; dependencies need a concrete maintenance benefit
  and supported installation checks. The runtime has no dependencies:
  configuration and receipt input is validated by hand-written checks, and a
  validation library is not a dependency; `build` and `hypothesis` are
  development requirements only. Keep it lean and readable: small functions,
  external input validated once at the boundary, and no defensive code against
  situations that cannot realistically happen. Lean is not a line count; do not compress code to save
  lines.
- Remote programs under `src/sherlock_kit/data/remote/` are fixed POSIX `sh`,
  passed literally, linted with `shellcheck -s sh` and formatted with
  `shfmt -ln posix -i 4` (both in pre-commit); they print only `SHK_`
  lines, and every program that calls a Slurm client first unsets `SBATCH_*`,
  `SQUEUE_*`, `SACCT_*` and `SLURM_*` (except `SLURM_CONF`). A reply is a
  sequence of records separated by LF only: parse it by splitting on LF, never
  with `str.splitlines()`.
- Contract paths: `src/sherlock_kit/data/rules/workstation.md`,
  `src/sherlock_kit/data/rules/cluster.md`,
  `src/sherlock_kit/data/skills/sherlock-kit/SKILL.md` and `bin/shk` (mode
  100755). Package consumers may reference them directly; renaming one is a
  breaking change that needs coordination with those consumers. Symlinks in the
  repository are relative.
  The Marlowe rules and skill
  (`src/sherlock_kit/data/rules/marlowe-workstation.md`,
  `src/sherlock_kit/data/rules/marlowe-cluster.md`,
  `src/sherlock_kit/data/skills/sherlock-kit-marlowe/SKILL.md`) are package
  data with provisional paths, not contract paths.
- The rules files of both sites start with an H2, have no front matter, HTML
  comments, `@` imports or relative links, stay within 7 KiB, and mention only
  released CLI. Each skill's front matter holds `name` and `description` only.
- Each site has one partition source: `partitions.json` for Sherlock and
  `partitions-marlowe.json` for Marlowe. After changing `partitions.json`,
  paste the output of
  `PYTHONPATH=src python3 -B -c "from sherlock_kit.partitions import markdown; print(markdown(), end='')"`
  over the `### Partition profiles` block at the end of both Sherlock rules
  files; after changing `partitions-marlowe.json`, paste the output of
  `PYTHONPATH=src python3 -B -c "from sherlock_kit import partitions, sites; print(partitions.markdown(sites.MARLOWE), end='')"`
  over that block at the end of both Marlowe rules files.
- Re-read Sherlock's `/etc/agents/*.md` before changing the rules, update the
  "Reviewed" date and [docs/sherlock-policy.md](docs/sherlock-policy.md).
  Marlowe has no such files: before a change to the Marlowe rules that touches
  site policy, re-read the documentation pages that
  [docs/marlowe-policy.md](docs/marlowe-policy.md) lists, update the
  "Reviewed" date of both Marlowe rules files and that guide, which records
  the source of every Marlowe rules sentence.
- Never commit runtime state, private configuration, credentials, research code
  or data. Public examples use synthetic paths and names. Marlowe examples
  write the project id as `m000000`, its account as `marlowe-m000000` and the
  user as `USER`; a test in `tests/test_release_metadata.py` fails when a
  tracked file or path holds any other Marlowe project id (`m` and six or more
  digits), naming only the file and lines.
- `docs/` and `tests/` ship in the sdist, so task files never go there, and
  release artifacts are built from a clean committed export (`git archive`),
  not from a working tree.
- Live work on Sherlock needs explicit authorization, a named workload and CPU
  only: never submit GPU work while developing or testing this repository.
- Every job on Marlowe is billed, CPU-only ones included. Development and
  tests there use `--dry-run`, `--preflight` and held jobs (submitted with
  `--hold`, then cancelled), never a job that runs, unless the owner
  authorizes it.

Report sensitive issues privately to the repository owner; never put secrets or
private reproductions in public issues.
