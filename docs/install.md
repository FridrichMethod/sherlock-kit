# Installation and connection

A workstation or cluster user can share one installation across projects.
Each project keeps its own configuration. Projects that need a separate
install can still use pip or uv. [Marlowe](#marlowe) covers the second site.

## User installation

Use a persistent Python 3.11 or newer and Git on a POSIX host. On each host,
run a reviewed copy of [install.sh](../install.sh) with `sh install.sh`. It uses
the first `python3` on PATH, which must start without a loaded module.
The installer stands alone. It always fetches the latest `main` from GitHub,
including untagged commits. It needs no checkout, build environment, package
manager, SSH credentials or cluster login. Users of the
[dotfiles](https://github.com/FridrichMethod/dotfiles) payload can use
`dotfiles payloads sync shk` for the same install and subsequent updates.

- Put `~/.local/bin` on PATH. Check `command -v shk` and `shk --version`.
  A project environment with its own `shk` first on PATH takes precedence.
  Use `"$HOME/.local/bin/shk"` to select the user install explicitly.
- Both `~/.agents/skills/` (Codex) and `~/.claude/skills/` (Claude Code)
  receive the `sherlock-kit` and `sherlock-kit-marlowe` skill directories. The
  installer leaves everything else in those folders alone. Read
  `shk rules workstation` or `shk rules cluster` with the selected executable.
  For Marlowe add `--site marlowe` before `rules`. No global rules files,
  project files or shell profiles are written.
- The `sherlock-kit` directory under `~/.local/share` keeps snapshots in
  `versions/`, named by Git commit and a digest of the absolute interpreter
  path. After validation the installer replaces its `current` symlink to
  switch the CLI and all four skill links together.
  The launcher uses the absolute Python interpreter selected at installation,
  independent of the calling project's packages. Choose an interpreter
  accessible on compute nodes and keep it available while jobs use it.
- While another installer runs, a second one says so and exits 75: retry when
  the first has finished. Foreign destinations and local changes
  to a snapshot selected for reuse stop installation with exit 3. Inspect
  the reported path and keep or relocate your own files before retrying.
  A failed fetch or validation leaves the previous selection intact.
- Resolve the CLI on the cluster before preparing a job. Preserve snapshots
  and their interpreters until every job or controller using them has
  finished and cannot restart. See [inside jobs](#inside-jobs-and-controllers).

## Dependency and configuration

Describe each project in `[tool.sherlock-kit]` in `pyproject.toml`, or with
top-level keys in `sherlock-kit.toml`. In one directory the table wins.
The nearest configuration above or at the working directory applies.
Use `--project-dir DIR` to read exactly that directory, for example for the
[Marlowe configuration](#a-project-on-both-clusters). See
[Configuration](cli.md#configuration). Never put secrets there.

A pull validator runs from the configuration directory. If it needs project
packages, select the project's Python explicitly, for example
`bundle = [".venv/bin/python", "-m", "demo.validate_bundle"]`.
The user CLI does not activate that environment.

The project's agent guide can point to the skills and their "Short work"
section, then add project-specific checks. If you want project copies,
run `shk install-skill --project .` with the desired `--rules` option.
Add `--check` to compare those copies without writing.

## Install forms

`shk --version` prints `sherlock-kit 0.18.0 (FORM)`. The `submit` spec
records that line. Consumers should read `schema_version` and the documented
reply keys. Use the installed command's `--help` to check available options.

| Form | How | FORM |
|---|---|---|
| User | `sh install.sh` | `git <commit>` |
| Project environment | pip or uv, as below | `git <commit>` |
| Submodule | Invoke the checked-out submodule's `bin/shk` | `submodule <path>` |
| Editable | `pip install -e <path>` | `editable <path>` |

A wheel or path install reports `unknown`. A plain checkout run through
`bin/shk` reports `source <path>` and is for development only.

For a project-local install, use a venv or Conda environment with Python
3.11 or newer. Run
`pip install 'sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit'`
or put the same requirement in the project's dependency list. A uv project
can instead list plain `sherlock-kit` and add the following table.

```toml
[tool.uv.sources]
sherlock-kit = { git = "https://github.com/FridrichMethod/sherlock-kit" }
```

## Upgrades

| Install | Command |
|---|---|
| User | Run the current `sh install.sh` again on each host |
| uv project | `uv sync --upgrade-package sherlock-kit` with the project's usual sync options |
| pip in a venv or Conda environment | `pip install --force-reinstall --no-deps 'sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit'` |

Check the full `shk --version` line. Two commits may share a version number.
The [changelog](../CHANGELOG.md) lists changes since the last release under
`Unreleased`. User skills update with the CLI. Refresh any project copies
separately with the same `install-skill` options.

A plain `uv sync` keeps the commit in `uv.lock`. pip compares the version
number alone, so even `-U` may keep an older commit. Keep an existing project
pin when required. Never change an environment used by a pending, running or
restartable job or controller.

## Environments on Sherlock

The user installer copies a small standard-library package into the user's
home using the available interpreter. It does not create an environment.
For a separate project environment, use `$GROUP_HOME`, never scratch.
Follow current site instructions. Reserve login nodes for checks and light
preparation that finish in seconds. Use an allocation for environment
builds, compilation, heavy installs and sustained work. For a bounded test
from the workstation, allow for the `srun` time limit and startup delay.

```sh
shk exec --timeout 15m -- srun --partition=dev --time=10 --cpus-per-task=2 --mem=4G bash -l -s < check.sh
```

The skill's "Short work" section covers resource requests, timeouts and lost
calls. A `dev` compute node reached PyPI, GitHub and conda-forge
([observed](validation/observed-slurm.md#the-dev-partition)). Stage any
sources the compute node cannot reach.

## Inside jobs and controllers

Before submission verify the executable on the target cluster. From a
workstation use the existing control master. Each example prints the absolute
path to stdout only if it exists, is executable and reports its version.
The version goes to stderr.

```sh
shk exec -- sh -c 'p=$(realpath -e "$HOME/.local/bin/shk") && test -x "$p" && "$p" --version >&2 && printf "%s\n" "$p"'
shk --site marlowe exec -- sh -c 'p=$(realpath -e "$HOME/.local/bin/shk") && test -x "$p" && "$p" --version >&2 && printf "%s\n" "$p"'
```

Put the resulting **cluster** path into the job script in place of the
example below. Reuse that resolved path on every restart. A project install
can use its absolute path if that environment remains unchanged.

```sh
shk=/path/to/selected/bin/shk
"$shk" manifest /path/to/run/out
"$shk" --executor local --project-dir /path/to/project status --all
prove() { "$shk" --executor local allocation --pid "$WORKER_PID" --job-id "$SLURM_JOB_ID"; }
prove || { sleep 60; prove; }
"$shk" --executor local requeue --self --expect-name "$SHK_NAME"
```

A local controller uses that same absolute path for its authorized `submit` and
status calls. Allocation evidence requires the actual worker PID, and one retry
after 60 seconds covers a controller that is briefly slow; self-requeue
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
  ServerAliveInterval 60

Host sherlock-dtn
  HostName dtn.sherlock.stanford.edu
  User SUNETID
  ControlMaster auto
  ControlPersist yes
  ControlPath ~/.ssh/%C
  ServerAliveInterval 60
```

These two names are only the defaults of `control_host` and `data_host`; any
other OpenSSH aliases work when set in `[tool.sherlock-kit]`, as long as the two
differ and each sets `ControlMaster`, `ControlPersist` and `ControlPath` as
above. Open both masters yourself first (`ssh sherlock-plain`,
`ssh -fN sherlock-dtn`), then run `shk doctor` from the project directory: it
checks Python, ssh, rsync, the configuration and both masters without changing
anything.

`ServerAliveInterval 60` ends a master whose network path died (a sleeping
laptop, a changed network) after about three minutes (`ServerAliveCountMax` is 3
by default). Without it such a master keeps answering `ssh -O check` and every
command times out until TCP gives up; `ssh -O exit HOST` closes it.

`shk push` and `shk pull` need rsync 3.1 or newer (`--protect-args`) first on
PATH. The rsync that ships with macOS lacks it: install another one, for example
with `brew install rsync`. `shk doctor` warns when it is missing.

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
  ServerAliveInterval 60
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
skill is included in the user install. To add optional project copies, use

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
`python3` there is 3.10. Use an existing Python 3.11 or newer for the
[user installation](#user-installation), for instance the interpreter in a
micromamba login environment. The `uv` module (`module load uv`) and Conda
also support separate [project installs](#install-forms). A Marlowe login node takes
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

Use the [resolved Marlowe executable](#inside-jobs-and-controllers) with
Python 3.11 or newer. The system Python on a compute node is 3.10
([observed](validation/observed-marlowe.md#inside-a-batch-job)). Keep large
project environments under `/projects/PROJECT`, which is backed up. Every
command that reaches Slurm carries
`--site marlowe --executor local`: the job's run directory holds no
configuration, and no environment variable selects a site. With
`--site marlowe` the executor is local by itself on a compute node; the
explicit `--executor local` makes a command on the wrong machine fail instead
of dialing. Replace the placeholder with the selected absolute path.

```sh
shk=/path/to/selected/bin/shk
prove() { "$shk" --site marlowe --executor local allocation --pid "$WORKER_PID" --job-id "$SLURM_JOB_ID"; }
prove || { sleep 60; prove; }
"$shk" --site marlowe --executor local status --job-id "$SLURM_JOB_ID"
"$shk" --site marlowe --executor local requeue --self --expect-name "$SHK_NAME"
"$shk" --site marlowe --executor local --project-dir /projects/m000000/USER/demo/marlowe submit --task stage-2 --script /projects/m000000/USER/demo/stage-2.sh --partition preempt --cpus 8 --mem 64G --gpus 1 --time 2h --after-ok "$SLURM_JOB_ID"
"$shk" --site marlowe manifest out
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
- The `submit` line is for a single job. Array elements must not submit the next
  stage: every element runs the line, several can pass the duplicate check at
  once, and `$SLURM_JOB_ID` names one element (in one of them the whole array).
  Submit it once from outside the array with `--after-ok ARRAYJOBID`, the
  `job_id` of the array's submit reply.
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
