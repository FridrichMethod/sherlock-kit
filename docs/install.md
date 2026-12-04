# Installation and connection

`shk` is installed into each project's own environment, from the newest commit
of `main`, and reaches Sherlock through OpenSSH control masters that the user
opens. This guide covers a project's dependency and configuration, upgrades,
the install forms, environments on Sherlock and inside jobs, and the SSH setup;
[Marlowe](#marlowe) covers the second packaged site. The
[command reference](cli.md) describes what each command does once it runs.

## Dependency and configuration

A project that uses `shk` tracks two separate things: the dependency installs
`shk`, and the configuration (`[tool.sherlock-kit]`, see
[Configuration](cli.md#configuration)) tells that `shk` which project it
serves. Neither replaces the other, and neither holds secrets.

- **Depend** on the repository, with no tag, branch or commit, in the project's
  own `pyproject.toml`:

  ```toml
  [project]
  dependencies = [
      "sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit",
  ]
  ```

  pip and uv both read this line and install the newest commit of `main` into
  the project's environment, a venv and a Conda environment alike (in a Conda
  `environment.yml` the line goes under `pip:`). A uv project may instead list
  plain `sherlock-kit` with the `[tool.uv.sources]` entry under
  [Install forms](#install-forms); a project that hatchling builds also sets
  `allow-direct-references = true` in `[tool.hatch.metadata]`. `shk` uses only
  the standard library, so it rarely conflicts with the project's other
  dependencies.

- **A separate environment** is for a project environment that cannot take
  `shk`: Python older than 3.11, or a Conda or GPU stack that should not
  change. Give `shk` its own small environment, track the same requirement
  line in a file such as `requirements-shk.txt`, and call that environment's
  `shk` by absolute path. On Sherlock it lives under `$GROUP_HOME`
  ([Environments on Sherlock](#environments-on-sherlock)).

- **Configure** in the project's `pyproject.toml` when it has one, else in a
  `sherlock-kit.toml` at the repository root; in one directory the
  `pyproject.toml` table wins. A Marlowe configuration lives in its own
  directory ([A project on both clusters](#a-project-on-both-clusters)).

- **Agent copies**: run the project environment's `shk install-skill --project .`,
  with the `--rules` option the project uses; adding `--check` compares the
  copies without writing and exits 1 when one is missing or stale.

- **Project guide**: the project's own agent guide, such as its `AGENTS.md`,
  points at the delivered rules and skills (each skill's section "Short work"
  in particular) and adds only what is the project's own: its
  environment path, its check script, which tests need the cluster. It does
  not restate where a check, a build or a test runs; the rules and that
  section decide it, and they change with the installed `shk`.

- **Name no version.** `shk` changes often, and an upgrade should edit no file
  of the project by hand: the commit in a lock file is the only place that
  names one. Do not put a version in the project's dependency line, code,
  tests, job scripts or guides; do not compare `shk --version` with a fixed
  string; and do not add a binding of the project's own, such as a wheel it
  builds or hashes of the launcher and the package. Code that reads replies
  relies on `schema_version` and on the keys the [command reference](cli.md)
  documents, not on a version number, so it needs no change when the version
  does. Provenance needs no pin: `shk --version` prints the installed commit,
  and the spec that `submit` stores for each job records that line.

## Upgrades

One command takes the newest commit of `main`:

| Environment | Command |
|---|---|
| uv project | `uv sync --upgrade-package sherlock-kit`, with the project's usual `uv sync` options |
| pip, in a venv or a Conda environment | `pip install --force-reinstall --no-deps 'sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit'` |

Then check `shk --version` and rerun `install-skill` with the same options, so
that the copies match. The [changelog](../CHANGELOG.md) says what changed in
replies and exit codes, under `Unreleased` for commits after the latest
release.

- uv: `uv.lock` records the commit. A plain `uv lock`, `uv sync` or `uv run`
  keeps it, so `shk` moves only with the command above or a general
  `--upgrade`, and every machine that syncs from that lock gets the same commit. `uv pip install` of the line takes
  the newest commit each time.
- pip has no lock and decides by the version number alone. While the number on
  `main` equals the installed one, `pip install`, with `-U` too, keeps the old
  commit without a message, hence `--force-reinstall`. Once the number differs,
  any `pip install` that reads the line, such as `pip install -e .` of the
  project, takes the newest commit.
- Environments on different machines resolve the line when each one installs:
  upgrade the one on Sherlock together with the workstation's, and compare the
  two `shk --version` lines.
- Do not upgrade an environment that a running job or controller calls; upgrade
  between campaigns.
- A project that must hold one version, for example to replay a finished
  experiment, appends a release tag or a commit (`@vX.Y.Z`) to the line until
  it no longer needs to.

## Install forms

The project environment form installs the newest commit of `main`, which can be
ahead of the latest release. Older installs should follow their own
`shk <command> --help`.

`shk --version` prints `sherlock-kit 0.16.0 (FORM)`, where FORM names the install:

| Form | How | FORM |
|---|---|---|
| Project environment (recommended) | `pip install 'sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit'`, or the uv source below | `git <commit>` |
| Submodule | a consumer checks out this repository as a Git submodule and invokes its stdlib-only `bin/shk` entry point | `submodule <path>` |
| Editable | `pip install -e <path>` into an environment you choose; it follows that tree | `editable <path>` |

A wheel or path install reports `unknown`; a plain checkout run through `bin/shk`
reports `source <path>` and is for development only. Invoke the project
environment's executable directly, or activate that environment before using `shk`.
Installation and updates belong to the project; no global launcher is required.

```toml
[tool.uv.sources]
sherlock-kit = { git = "https://github.com/FridrichMethod/sherlock-kit" }
```

## Environments on Sherlock

On Sherlock, create the project's `shk` environment under `$GROUP_HOME` (a
small personal one may live in `$HOME`), never under scratch, with Python 3.11
or newer. A login node takes checks that end in seconds and small pure-Python
installs, such as the environment that holds `shk`: the toolkit reads that as
job preparation under site rule 1, while the site's Python page recommends a
compute node for creating environments. Compiling, heavy installs (Conda, CUDA
or ML stacks) and tests that take longer than seconds run in one `dev` run or
in a batch job through `shk submit`. A script that builds and checks the
environment goes on stdin through `shk exec`, over the open master from a
workstation and locally on a login node; exec's `--timeout` must exceed the
`srun` time limit plus a start allowance:

```sh
shk exec --timeout 15m -- srun --partition=dev --time=10 --cpus-per-task=2 --mem=4G bash -l -s < check.sh
```

The skill's section "Short work" gives the resources, the timeouts and the
steps after a lost call. A `dev` compute node reached PyPI,
GitHub and conda-forge
([observed](validation/observed-slurm.md#the-dev-partition)); fetch sources or
build artifacts beforehand if compute nodes cannot reach their source. A small
environment on a login node, for example from a release wheel fetched
beforehand:

```sh
python3 -m venv "$GROUP_HOME/demo/.venv-shk"
"$GROUP_HOME/demo/.venv-shk/bin/python" -m pip install --no-index --no-deps /path/to/sherlock_kit-0.16.0-py3-none-any.whl
"$GROUP_HOME/demo/.venv-shk/bin/shk" --version
```

## Inside jobs and controllers

Use the environment's absolute executable path in batch scripts and controllers;
do not assume the intended environment is active in every job. The project records
that path. For example, inside the appropriate job:

```sh
"$GROUP_HOME/demo/.venv-shk/bin/shk" manifest /path/to/run/out
"$GROUP_HOME/demo/.venv-shk/bin/shk" --executor local --project-dir /path/to/project status --all
"$GROUP_HOME/demo/.venv-shk/bin/shk" --executor local allocation --pid "$WORKER_PID" --job-id "$SLURM_JOB_ID"
"$GROUP_HOME/demo/.venv-shk/bin/shk" --executor local requeue --self --expect-name "$SHK_NAME"
```

A local controller uses that same absolute path for its authorized `submit` and
status calls. Allocation evidence requires the actual worker PID; self-requeue
requires the job identity, partition and checkpoint/retry conditions documented
in [release and requeue](cli.md#release-and-requeue). These examples do not
allocate resources or authorize a workload; see
[controllers inside a job](cli.md#controllers-inside-a-job). Inside a
Marlowe job the commands carry `--site marlowe`: see
[inside a Marlowe job](#inside-a-marlowe-job).

## SSH control masters

`shk` never logs in: it rides OpenSSH control masters that you open yourself,
one on a Sherlock login node and one on a data transfer node (DTN). A minimal
`~/.ssh/config` for both, with your SUNet ID in place of `SUNETID`:

```sshconfig
Host sherlock-plain
  HostName login.sherlock.stanford.edu
  User SUNETID
  ControlMaster auto
  ControlPersist yes
  ControlPath ~/.ssh/%C

Host sherlock-dtn
  HostName dtn.sherlock.stanford.edu
  User SUNETID
  ControlMaster auto
  ControlPersist yes
  ControlPath ~/.ssh/%C
```

These two names are only the defaults of `control_host` and `data_host`; any
other OpenSSH aliases work when set in `[tool.sherlock-kit]`, as long as the two
differ and each sets `ControlMaster`, `ControlPersist` and `ControlPath` as
above. Open both masters yourself first (`ssh sherlock-plain`,
`ssh -fN sherlock-dtn`), then run `shk doctor` from the project directory: it
checks Python, ssh, rsync, the configuration and both masters without changing
anything.

On Sherlock itself `shk` needs no master: the same programs run locally, as
[Configuration](cli.md#configuration) describes.

## Marlowe

`shk` drives Stanford's Marlowe cluster with `--site marlowe`; the
[command reference](cli.md#sites) lists what the site changes. It needs a
release whose `shk --help` lists `--site`.

### The `marlowe-plain` master

Marlowe uses one alias for both hosts: commands and rsync both go through a
login node, since Marlowe has no transfer node for rsync. A stanza in the style
of the Sherlock ones, with your SUNet ID in place of `SUNETID`:

```sshconfig
Host marlowe-plain
  HostName login-01.marlowe.stanford.edu
  User SUNETID
  ControlMaster auto
  ControlPersist yes
  ControlPath ~/.ssh/%C
```

Open it yourself (`ssh marlowe-plain`, with your password and Duo), then run
`shk --site marlowe doctor`: one `ssh -O check` serves both hosts. Another
alias works when the Marlowe configuration sets it as `control_host` and
`data_host`, as long as it is not one of Sherlock's defaults.

Marlowe's Connecting page recommends authenticating once and reusing that
connection. Its advice: name one login node (`login-01`, `login-02` or
`login-03` under `marlowe.stanford.edu`) rather than the round-robin
`login.marlowe.stanford.edu`, because a reused connection stays on the node
that the first one reached, and keep one name per node, since two names for
one node make two connections and two logins; its example sets
`ControlPersist 10m`, `ServerAliveInterval 60` and `ServerAliveCountMax 3`;
on a shared or unattended machine, close the master with
`ssh -O exit marlowe-plain` when done, or lower `ControlPersist`. Repeated
failed logins can block the client address on the login nodes. `shk` works
with any `ControlPersist`: it needs a running master and a usable
`ControlPath`, and never opens a master itself.

### A project on both clusters

A project that uses both clusters keeps its Sherlock table where it is and
adds a Marlowe configuration in its own directory:

```toml
# <repo>/marlowe/sherlock-kit.toml
site = "marlowe"
project = "demo-mw"                        # distinct from the Sherlock value
remote_root = "/scratch/m000000/USER/demo"
account = "marlowe-m000000"
```

`m000000` stands for the project id and USER for the user name. `account` is
the base project account, `marlowe-<project id>`;
`sacctmgr show assoc user=$USER format=Account%30,QOS` on Marlowe lists your
accounts.
The distinct `project` gives the two clusters distinct job names.

From `<repo>/marlowe` or below, `shk --site marlowe ...` finds that
configuration. From the repository root, where the Sherlock table is the
nearest, add `--project-dir marlowe`; without it the command is exit 1
`site_mismatch`. An installed release without site support exits 1
`config_invalid` on every command that reads the Marlowe file. The Marlowe
skill and rules install beside the Sherlock ones:

```sh
shk --site marlowe install-skill --project . --rules workstation
```

### Remote root on Marlowe

`push` creates REMOTE but never its parent, so create `remote_root` once
before the first push; a missing parent fails as `transfer_failed` (rsync
exit 11), and Sherlock has the same rule. Either push a directory that holds `inputs/` to
`remote_root` itself, whose parent `/scratch/PROJECT/USER` exists:

```sh
shk --site marlowe push staging/ /scratch/m000000/USER/demo
```

or create it over the open master:
`shk --site marlowe exec -- mkdir -p /scratch/m000000/USER/demo`.
Marlowe's scratch is shared by the project, not backed up and "may be
purged"; keep what must last in `/projects/PROJECT` or on the workstation.

### `shk` on a Marlowe login node

People and agent sessions may run `shk` on a Marlowe login node. The system
`python3` there is 3.10, older than `shk` needs: create an environment with
Python 3.11 or newer through the `uv` module (`module load uv`) or a
micromamba or conda environment, and install `shk` into it as in [install forms](#install-forms). A Marlowe login node takes
short, light commands, compiling and environment builds: the site lists
compiling among login-node uses, and building environments there is an owner
choice that both Marlowe rules files carry. A workstation session may run
them over the open master too (an owner decision), through
`shk --site marlowe exec`, which on Marlowe needs that explicit `--site`: its
script form runs a login `bash -l -s`, which has `module`, while the
noninteractive shell of its argv form lacks it
([observed](validation/observed-marlowe.md#slurm-client-environment)). Heavy
or long-running work does not belong on a login node. Put large environments
under `/projects/PROJECT`, not in the small home directory.

With a Marlowe configuration in reach, or with `--site marlowe`, `shk` picks
the local executor by itself there, because Marlowe's Slurm configuration file
exists on the machine: the programs run locally through the same prelude, and
`doctor` reports `"executor": "local"` with no masters. `push` and `pull` are
refused there (exit 3 `transfer_on_marlowe`): start transfers from the
workstation, or copy with `cp` or `rsync` on Marlowe without `shk`. The rules
for an agent session there are `shk --site marlowe rules cluster`. A job
calls `shk` as [inside a Marlowe job](#inside-a-marlowe-job) shows.

### Inside a Marlowe job

A Marlowe job calls `shk` by the absolute path of an environment with Python
3.11 or newer, since the system `python3` of a compute node is 3.10
([observed](validation/observed-marlowe.md#inside-a-batch-job)). Keep that
environment under `/projects/PROJECT`, which is backed up, rather than on
scratch, which may be purged. Every command that reaches Slurm carries
`--site marlowe --executor local`: the job's run directory holds no
configuration, and no environment variable selects a site. With
`--site marlowe` the executor is local by itself on a compute node; the
explicit `--executor local` makes a command on the wrong machine fail instead
of dialing. For example, with the project's environment in
`/projects/m000000/USER/demo/.venv-shk`:

```sh
/projects/m000000/USER/demo/.venv-shk/bin/shk --site marlowe --executor local allocation --pid "$WORKER_PID" --job-id "$SLURM_JOB_ID"
/projects/m000000/USER/demo/.venv-shk/bin/shk --site marlowe --executor local status --job-id "$SLURM_JOB_ID"
/projects/m000000/USER/demo/.venv-shk/bin/shk --site marlowe --executor local requeue --self --expect-name "$SHK_NAME"
/projects/m000000/USER/demo/.venv-shk/bin/shk --site marlowe --executor local --project-dir /projects/m000000/USER/demo/marlowe submit --task stage-2 --script /projects/m000000/USER/demo/stage-2.sh --partition preempt --cpus 8 --mem 64G --gpus 1 --time 2h --after-ok "$SLURM_JOB_ID"
/projects/m000000/USER/demo/.venv-shk/bin/shk manifest out
```

- `requeue --self`, `allocation`, `status --job-id`, `status --name` and
  `manifest` need no configuration; `manifest` reads no site and never uses
  the network.
- `submit`, `status --task` and `cancel --task` need `--project-dir DIR`,
  where DIR holds a Marlowe configuration that exists on Marlowe, such as the
  `marlowe` directory of a checkout of the project there. From a compute
  node Slurm's test (`sbatch --test-only`, through `submit --preflight`) is
  [observed](validation/observed-marlowe.md#shk-inside-a-batch-job), a
  submit that creates a job is not; a refusal that Slurm's test before submit
  reports is exit 3 with nothing staged. A restarted attempt (preemption or
  self-requeue) runs an in-job `submit` again, and `shk` refuses that
  duplicate with exit 3 and `error` `live` (or `done` or `failed` once the
  stage ended): treat that refusal as already submitted, and any other exit 3
  as a failure.
- A configuration of another site at or above the run directory, such as the
  Sherlock table of a two-cluster repository whose checkout holds the run
  directories, makes `--site marlowe` exit 1 `site_mismatch`; `--project-dir`
  is the way out there too.
- `requeue --self` needs `preempt`, the one Marlowe partition whose profile
  allows requeue, and the job name that `submit` exports as `SHK_NAME`.
- Without `--site marlowe` (and with no Marlowe configuration in reach)
  nothing reaches a cluster: with `--executor local`, as in the examples, and
  for `requeue --self` and `allocation` in any case, a command is exit 1
  `site_mismatch`, whose hint names `--site marlowe`; without either flag,
  `status --job-id` and `status --name` are exit 4 naming `sherlock-plain`,
  which inside a Marlowe job means that `--site marlowe` is missing, not that
  a login is needed.

In one CPU-only Marlowe job, `allocation`, `status --job-id`,
`requeue --self`, `manifest` and `submit --preflight` with `--project-dir`
ran ([observed](validation/observed-marlowe.md#shk-inside-a-batch-job)); a
`submit` that creates a job from inside one, array elements and GPU jobs are
tested offline against Marlowe-shaped records only. What a job may do with
`shk` (steps of its own work, within the authorized bound, never a wait or a
status loop) is in
[controllers inside a job](cli.md#controllers-inside-a-job); the Marlowe
skill's section "Inside a job" holds a job-script template for the walltime.
The examples above authorize no workload; their `submit` and `requeue --self`
lines start billed work.

## Agents in a sandbox

Codex may need per-command approval to reach the existing SSH control socket,
even for offline `doctor`. A sandbox startup failure or a local socket permission
denial does not mean the user needs a new login. Approve the bounded command;
do not disable the sandbox or grant write access to all of HOME.
`submit --dry-run` needs no SSH socket or network access.
