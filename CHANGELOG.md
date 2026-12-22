# Changelog

## Unreleased

- The `status` and `wait` replies no longer have `truncated`, which was always
  false since 0.18.0. A caller that checks it must drop the check.

- The skills no longer name the oldest release for a command: a missing command
  or flag means that the installed `shk` is out of date.

- `sh install.sh` now links both skills for Codex into `~/.agents/skills/`, the
  user folder that Codex documents, and leaves the skills of other tools there
  alone. The links for Claude Code stay in `~/.claude/skills/`.

## 0.18.0

This release fixes what a full review of the code found, installs one CLI and
both skills per user with `sh install.sh`, and adds guidance for production
runs. No command, option or reply key is removed. The differences that a
caller is most likely to notice, all described below: `submit` with several GPUs and one task adds
`--nodes=1`, and it refuses five more `#SBATCH` options; a repeated option that
takes one value and an empty directory argument are usage errors; the current
job of a name is the one submitted last; and `wait` ends with `failed` where it
could say `settled` for a job cancelled before it could run. The Sherlock
workstation rules and both skills changed. Projects pick this up with their next
unpinned install; rerun `shk install-skill` with the same `--rules` to replace
the installed skill and rules.

- Guidance for production runs, with no change to a command, option, reply
  key or exit code: with many jobs or arrays queued at once, an agent leaves
  preemption and requeue to Slurm. It queues the ready work, runs one
  `shk wait` over every name without `--wake-on requeue` or
  `--wake-on start`, and spends its turns only on what Slurm cannot settle:
  a `failed` name (a time limit, an error, out of memory), an `anomaly`, with
  `--max-pending` a job that does not start or is held, and the final
  `settled`. It reads no status and cancels, resubmits or moves nothing at a
  requeue; each wait reply still shows `current.max_restart` and any
  REQUEUE_HOLD for judging a stall. Both skills say so under waiting, and
  the Sherlock skill's wait examples arm `requeue` only for a pilot; the
  Sherlock workstation rules add "leave requeues to Slurm" beside
  `shk wait` and, to stay within the 7 KiB cap, drop the glosses "unknown
  outcome" for exit 5 and "offline" for `shk doctor`, which the skill
  gives. The cluster rules and both Marlowe rules files are unchanged. The
  campaign guide and the `wait` reference describe the same practice.
  Rerun the user install (`sh install.sh`), or `shk install-skill` in a
  project, to replace the installed skills.

- `sh install.sh` installs or updates a shared user CLI and the Sherlock and
  Marlowe skills for Codex and Claude Code from the tip of `main`. Jobs can
  keep using the resolved path of an earlier install. Project installations
  and `shk install-skill` still work.

- `shk status`, `shk wait`, `shk submit` and `shk cancel` read the pending
  tasks of an array whole. Their `squeue` and `sacct` calls now set
  `SLURM_BITSTR_LEN=0`, as `status --job-id --details` already did. Without
  it, `squeue` cut the id of a pending `N_[...]` aggregate to 31 bytes, so an
  array whose pending tasks were no longer one range (for example
  `55198946_[4,6-8,13,17,22-25,45-`) lost its closing bracket: its name
  reported the `malformed_rows` anomaly, `status` and `wait` exited 6, the
  tasks of the cut row were not counted as pending, and `shk cancel` listed the
  cut id in `jobs`. No command, option, reply key or exit code changed.

- The current job of a name is its most recently submitted one, by the
  submission time in accounting or `squeue`, no longer the one with the highest
  job id: Slurm starts its job ids again at MaxJobId. `history[].submitted` also
  holds the time of a job that accounting does not list.

- `shk wait` ends with `failed`, not `settled`, when a job that was pending at
  one read is listed nowhere at the next: it was cancelled before it was
  eligible to run, and the name can read `done` from an earlier job.

- `shk status` and `shk wait` show a held or requeued element of a pending
  array, such as one in REQUEUE_HOLD, in its own state: `squeue` folded it
  into the pending `N_[...]` row. `status --details` without `--job-id` still
  counts it as PENDING, and its control record holds the state.

- A task whose last attempt is `REQUEUED` in accounting and which `squeue` no
  longer lists counts as failed, with a final cost, and a row for a whole array
  beside rows of its tasks is no longer counted as a task. When nothing gives
  the count of such an array, `count`, `tasks.count` and `tasks.missing` are
  null and the state is not `done`.

- `shk status` reads every accounting row. It stopped at 50,000 rows;
  `truncated` stays in the reply and is always false.

- Selection errors are refused with exit 1 `spec_invalid` before any remote
  call: `--campaign` without `--task` on `status` and `wait`, which was ignored,
  and an empty `--run-dir` on `submit`, `status` and `wait`, which was read as
  if the option were absent.

- Two mistakes in the arguments are usage errors (exit 2) before anything runs.
  One is a repeated `submit --task`, `cancel --task` or `--name`,
  `release --job-id`, `update --job-id` or `pull --validate`, of which only the
  last value took effect. The other is an empty LOCAL of `push` or `pull`, DIR
  of `manifest`, `--project-dir` or `install-skill --project` (an unset shell
  variable), which meant the current directory: write `.` for that.

- When a reply is lost or a remote step fails, `submit`, `cancel`, `release`,
  `requeue`, `update` and the status reads pass on the last 2,000 characters of
  the client's error text, in `detail` or in the message.

- `shk submit` refuses five more `#SBATCH` options with exit 3
  `sbatch_directive`: `--tres-per-task`, which can ask for GPUs;
  `--mem-per-cpu`, `--mem-per-gpu` and `--cpus-per-gpu`, which `sbatch` refuses
  beside the `--mem` and `--cpus-per-task` of `shk`; and `--wait` (`-W`), with
  which `sbatch` returns only after the job has ended, so that the submit of a
  longer job ended in exit 5 although the job was queued. A script that has it
  must drop it; `shk wait` replaces it.

- `shk submit` with `--gpus` above 1 and one task adds `--nodes=1` after `-G N`,
  so that Slurm cannot spread the GPUs over nodes where the script does not
  run. A controller that compares the submitted argv must accept it. For GPUs
  on several nodes give `--tasks` above 1.

- The frozen spec records `git` also with a Git older than 2.15, such as the
  system Git of Enterprise Linux 7.

- A read that times out says so (`no complete reply within the timeout`), and
  its hint is `shk doctor --remote`, which tells a dead connection behind a
  running master (close it with `ssh -O exit HOST` and open it again) from a
  slow read (retry once after a minute, then raise `command_timeout`); it is
  still exit 4 `timeout`. The example hosts set `ServerAliveInterval 60`, with
  which a master ends by itself when its network path died. A read whose ssh
  exits 255 after the master check is always `unavailable`: `auth_required`
  comes only from that check.

- The master check before every dial passes `-oProxyCommand=false`, as the dial
  does: when a master accepted the check but did not answer it, the client went
  on to a connection of its own.

- A `shk pull` that times out or is interrupted keeps the partly received file,
  and the rerun continues it. The transfer ends with SIGTERM first and SIGKILL
  after at most 5 s.

- `shk push` works when REMOTE, or a directory or symlink below it that LOCAL
  also has, belongs to another member of the group. Every file arrived, but
  rsync could not set the time of that entry, so each push ended in exit 1
  `transfer_failed` (rsync exit 23), also after a rerun. Files still keep their
  local modification times; directories and symlinks no longer do. The rsync on
  both sides must be 3.1 or newer.

- `shk pull` no longer changes the permissions of an existing stage, and exit 1
  `stage_unwritable` is gone. An existing stage must be a real directory of the
  current user, else exit 3 `stage_untrusted`; directories inside it are no
  longer checked.

- `shk manifest` names a `SHA256SUMS` in a subdirectory in `skipped`. Such a
  file is neither listed nor pulled, as before.

- `shk allocation` names an unknown array task or step with Slurm's own text,
  reports an empty reply as `malformed_read` (retry once after 60 s) instead of
  `allocation_invalid`, and accepts a job whose free text (`SubmitLine`,
  `Comment`) repeats a field name.

- `shk wait --max-pending` counts anew for a new job under the same name. The
  time was kept per name, so a job that replaced a long-pending one (cancel,
  then `submit --resubmit`) inherited it, and the wait could end with
  `max_pending` long before the new job had pended that long.

- `shk doctor` warns when the rsync on PATH lacks an option that `push` and
  `pull` need, `--protect-args` or `--remote-option`, as the one that ships with
  macOS does. The exit code does not change.

- `shk` keeps its exit code, without a traceback, when the reader of its output
  closes the pipe (`shk ... | head`). `config_required` names the exact
  directory with `--project-dir` and both configuration files in its hint.

- Other error texts name the right next step; their exit codes and error tokens
  do not change. The hint for a refused `#SBATCH` option says what replaces it.
  A plain submit of a completed task no longer asks for the cause of a failure.
  `validator_unknown` names the configuration file and its validators, or says
  that no configuration was found. `manifest_incomplete` has a hint of its own
  when files that `SHA256SUMS` lists are missing. A `~/.ssh/config` option that
  the local OpenSSH does not know no longer asks for ControlMaster settings and
  a new login; its master state is `unavailable`, not `not_configured`.

- `sh install.sh` binds the CLI to a Python path that a patch upgrade keeps
  (`pythonX.Y`, or the `opt` link of Homebrew), checks the new CLI without the
  caller's environment, so a `python3` that needs a loaded module is refused,
  and says that another install is running when it exits 75. It also works with
  the Git of Enterprise Linux 7.

- The skills and guides add what an agent could not see from a reply: a job
  submitted with `--after-ok` on a failed job never runs, not even after the
  resubmission; Slurm refuses `--after-ok` on a job that ended some minutes
  ago, even a successful one, and drops an `--after-corr` on it; a `--resubmit`
  runs in the run directory of the earlier attempt, whose leftover files its
  manifest lists; a command that reads stdin swallows the rest of a `shk exec`
  script; `cancel` can answer `nothing_live` with exit 0; `push` sends symlinks
  as links; the elements of an array share one run directory and one manifest;
  an unanswered allocation proof is worth one retry; a submit makes several
  remote calls; and the task count comes from `--tasks`. Rerun the user install,
  or `shk install-skill` in a project, to replace the installed skills.

- The skills and guides correct two statements. `--prefer` is soft only in the
  queue: at submission Slurm rejects a job when no node with a preferred feature
  can hold it, and `--preflight` does not show that. After an exit 5 a submit
  landed only if the name shows a job id that it did not have before; comparing
  `current.job_id` with the one seen before is not enough. They also say that
  `--resubmit` of an array runs every element again, that array elements must not
  submit the next stage, that a wait over `--all` inside a job waits for that job
  too, which id a node look prints for an array element, what a name that is
  `live` from accounting alone means, and what settles an exit 5 of `release` and
  `requeue`.

- The Sherlock workstation rules, the Sherlock skill and the guides no longer
  say that pushed files with old modification times may already be
  purge-eligible: Sherlock counts its 90 days from the last write of the
  contents, and a push writes them.

## 0.17.0

Two features are removed, with no replacement inside `shk`: `shk usage` and
`shk cancel --job-id`. No consumer called either. Every other command, option,
reply key and exit code is unchanged: `shk cancel --task` and `--name` (with
`--campaign`) behave as before, and so do `status --job-id`, `update` and
`release`. The rules files are unchanged; both skills changed and are shorter. Projects pick
this up with their next unpinned install; rerun `shk install-skill` with the
same `--rules` to replace the installed skill.

- `shk usage` is gone, and with it the packaged Marlowe rate table
  (`data/rates-marlowe.json`) and the `usage.sh` remote program. A call such as
  `shk --site marlowe usage --start YYYY-MM-DD` is now an argparse usage error:
  exit 2, the usage text on stderr, nothing on stdout and no remote call. For a
  project account's usage and cost, use the site's own reports. The Marlowe
  skill drops the command, its `usage` version floor and the usage cost from
  its description; `docs/marlowe-policy.md` keeps the published Marlowe
  recharge rates, cited to the site's Apply for Access page, and the observed
  `-free` account facts move under Charging in
  `docs/validation/observed-marlowe.md`.
- `shk cancel --job-id N ... --indices LIST --pending` is gone, and with it the
  options of that form (`--expect-name`, `--expect-token`, `--indices`,
  `--pending`, `--never-started`, `--dry-run`) and the `array.sh` and
  `cancel-pending.sh` remote programs. Any of them on `shk cancel` is now an
  argparse usage error: exit 2 before any remote call, nothing cancelled. To
  stop an array, cancel its whole name with `shk cancel --task` or `--name`;
  to run fewer of its elements at once, lower its throttle with
  `shk update --throttle`. Both skills drop the form, and the Marlowe skill its
  `cancel --job-id` version floor. The observed Sherlock evidence keeps the
  stored `aftercorr` dependency between two held arrays, which the submit
  reference cites.
- Both skills hold what an agent acts on: what to do and avoid, the command
  forms, the reply fields and exit-code actions, the version floors, the setup
  check and the owner's wording, verbatim. Observations, Slurm source
  reasoning, provenance and the full reply contracts are in the guides that
  own them, which the skills name by their path in the sherlock-kit
  repository. The Sherlock skill keeps its setup check, configuration and
  Never sections as they were and its GPU and campaign wording; the Marlowe skill
  leaves out what both Marlowe rules files already state, has a section of its
  own for waiting, and keeps its owner sentences and the job template. Both
  descriptions also name commands on a login node (`shk exec`), and the exit 5
  action names the `shk status` read again. `docs/design.md` records where a
  skill ends and a guide begins, and `docs/design.md` and `docs/cli.md` record
  that a login `bash -l` on Marlowe keeps the site's Slurm `PATH` (observed).

## 0.16.0

`shk exec` runs a caller's command on the cluster through shk, so the rules
and skills of both sites no longer teach raw ssh commands on a login host. On
Marlowe, the owner allows CPU-only work of a task to run there within a bound
that needs no separate yes. No other command, option or reply key changed;
every rules file and both skills changed.

- `shk exec [--timeout DUR] [-- CMD [ARG ...]]` runs one command on the
  site's control host over the user's master, after the same `ssh -O check`
  as every command, so it never logs in; on a login node or inside a job it
  runs locally. Without CMD it runs a login `bash -l -s` that reads its script
  from stdin (a terminal on stdin is exit 2 before anything runs); with
  `-- CMD ARG...` it runs exactly that argv, nothing expanded remotely. stdin,
  stdout and stderr pass through unchanged and the exit status is the
  command's: exec is the one command outside the JSON and exit-code table. The
  command runs under GNU `timeout --kill-after=10s` (`--timeout` default
  120 s; `30s`, `90m`, `2h` or `H:MM:SS`): exit 124, or 137 after the kill; a
  local backstop kills the local process group if no status arrives. A
  failure of shk itself (`auth_required`, `unavailable`, `config_invalid`,
  `site_mismatch`, `site_required`, `executor_invalid`) is exit 255 with an
  empty stdout and `shk: TOKEN: MESSAGE` (and `shk: hint: HINT`) on stderr.
  On Marlowe the site's Slurm client environment runs in front of the command,
  and exec runs off Sherlock only when `--site` names the site: a found
  Marlowe configuration without `--site marlowe` is exit 255 `site_required`.
- Rules: the Sherlock workstation file reads `/etc/agents/AGENTS.md` with
  `shk exec -- cat` and sends light commands, reads, small installs and checks
  of seconds on a login host through `shk exec`, never raw ssh; transfers and
  the login hints are unchanged. The Marlowe workstation file does the same
  with `shk --site marlowe exec`. Both Sherlock files carry
  `Reviewed 2026-12-04` after a re-read of the five site files, none of which
  had changed.
- Owner decision for Marlowe (both Marlowe rules files, the Marlowe skill and
  `docs/marlowe-policy.md`): CPU-only work of a Marlowe task runs on the
  workstation first; what the workstation cannot hold may run on Marlowe,
  light work on a login node and more in CPU-only `preempt` jobs through
  `submit`. Such a job, each array element counted as one, needs no separate
  yes while it requests at most 32 CPU-hours and the task's requests, every
  attempt counted, stay at most 200; larger CPU work, any GPU, and `srun` or
  `salloc` still need the user's authorization. This replaces the rule that
  sent CPU-only work other than the preparation or check of a Marlowe GPU job
  to the workstation or Sherlock; the Marlowe skill no longer sends a Marlowe
  task's CPU work to Sherlock.
- Both skills run the `dev` run, the look at a job's node, the `scancel` after
  a lost call and Marlowe login-node commands through `shk exec`, and gain a
  short Exec section. Projects pick this up with their next unpinned install;
  rerun `shk install-skill` with the same `--rules` to replace the installed
  skill and rules. Both skills name 0.16.0 as the version that `exec` needs.
- Observed live and recorded under `docs/validation/`: exec on a Sherlock and
  a Marlowe login node (exit statuses, stdin, 124 and 137, nothing left
  running), and a `dev` run that exec's timeout ends, in which `srun` cancels
  its job; the Sherlock skill's text on a killed `dev` call follows.

## 0.15.0

`shk wait` can also end when a watched job starts, a task fails while others
still run or pend, or a task is requeued, so that an agent waiting in the
background is woken for it. Without the new option, `wait` behaves and replies
as in 0.14.0, and no other command, option or reply key changed. Both skills
changed; the rules files did not. The three events ran live on Sherlock (CPU
only): `start` of a released job, `task-failed` of an array element while the
other ran, and `requeue` after `shk requeue --self` on `owners`.

- `shk wait --wake-on EVENT`, repeatable, with EVENT one of `start`,
  `task-failed` and `requeue`, adds the outcome `changed` (exit 0), decided
  after `max_pending` and before `timeout`. It ends the wait at a read where a
  listed name's current job, with the job id of the read before, newly has a
  running task, has more failed tasks, or has a higher `max_restart` or more
  tasks in REQUEUE_HOLD. A requeue shows once accounting lists its new
  attempt, about 2 minutes after the requeue: between 95 and 216 s in one
  observation on Sherlock. A wait's first read is its baseline, so the same
  wait started again after `changed` is not woken by the same change. With
  the option, the `wait` object has `events` after `names` at every outcome:
  each name with an event at the last read, and its events. Another value, a
  comma list included, is a usage error (exit 2). The Marlowe skill names
  0.15.0 as the version that `wait --wake-on` needs.

## 0.14.0

This release adds `shk cancel --job-id`, which cancels chosen elements of an
array that are still pending, and `shk submit --after-corr`, for dependencies
between corresponding array elements, and lists the department partition
`hns`. The guidance covers observations of 0.13.0 on Sherlock and recommends
an unpinned Git dependency in the project environment. No command, option or
reply key is removed, and the `sbatch` argv of every request that 0.13.0
accepted is that of 0.13.0. Two option abbreviations that 0.13.0 accepted are
ambiguous now (exit 2, before any remote call): `cancel --n` for `--name` and
`submit --after` for `--after-ok`. Both Sherlock rules files and both skills
changed; the Marlowe rules files did not. The Marlowe surface stays provisional
and may change in a later release.

- `shk submit --after-corr JOBID` (alias `--aftercorr`) adds a Slurm
  `aftercorr` dependency. Supply one or more whole job IDs, or repeat the
  option. It composes with `--after-ok`: each array element starts when its
  matching predecessors and the specified successful jobs satisfy both
  dependencies. The receipt records `resources.after_corr` when used. Observed
  on Sherlock: the stored dependency between two held arrays; a start that
  satisfies one is not observed.

- `shk cancel --job-id N --expect-name NAME --expect-token TOKEN --indices LIST --pending [--never-started] [--dry-run]` cancels the listed elements of
  one own array that are still `PENDING`. The controller matches element, owner,
  name and state under one lock, so an element that starts in between is left
  running and only the listed indices leave a record that unsplit indices share.
  Each element gets a result (`cancelled`, `started`, `ended`,
  `identity_mismatch`, `skipped`, `pending` or `unknown`) and a history
  (`never_started`, `started`, `requeued` or `unknown`). It supports Slurm 25.11
  and 25.05 (from 25.05.2) and refuses every other version. `shk cancel --task`
  and `--name` do what they did, and refuse the new options (exit 2).
  `docs/validation/observed-slurm.md` records runs on held arrays on Sherlock
  under "Cancelling elements of a held array", the skip of elements that
  another array waits for included.

- `hns` is a listed Sherlock partition with the profile and department terms
  of `bioe` and `stat`: GPUs allowed, not preemptible, no requeue, not
  borrowed, "Same terms as `bioe`.". It joins sets with every other
  non-borrowed partition (`owners,gpu,bioe,stat,hns`). `shk update --partition`
  accepts it as a target, and `shk requeue --self` accepts a requeueable job
  that runs there. In the rules, neighboring profiles with the same flags and
  text share one bullet ("`stat`, `hns`"). The skill, the command reference and
  the campaign guide name all three department partitions in the occupancy
  read. Observed on Sherlock: 12 GPUs on 3 of the 95 `hns` nodes, the tier,
  PreemptMode and MaxTime of `bioe` and `stat`, and every `hns` node also in
  `owners`; two CPU-only `--preflight` tests accepted `hns` and
  `owners,bioe,stat,hns`. A GPU request and a real submission to `hns` are not
  observed. 0.13.0 answers exit 3 `unknown_partition` to a command that names
  `hns` and reports that anomaly (exit 6) for a job there, so a project whose
  environments mix versions upgrades all of them before it uses `hns`.

- On `owners`, the guidance tells a preemption from a stall and from failed
  work. A preempted job resumes from verified durable state; repeated
  interruptions without durable progress and failed work are diagnosed; a
  cutoff on `SLURM_RESTART_COUNT` applies only if an explicit budget covers
  scheduler preemptions. This replaces "bounded retries" in the `owners` item
  of both Sherlock rules files, in the skill and in the campaign guide. The
  Marlowe bound, where every attempt is billed, is unchanged. The Sherlock site
  files were re-read on 2026-12-01 and have not changed since the last review.

- Two preflights of one 101-element GPU array on Sherlock, which submitted
  nothing: `owners,gpu` was refused with `QOSMaxSubmitJobPerUserLimit` and
  `owners` alone was accepted. `docs/validation/observed-slurm.md` records them
  under "Submit limits for a partition set"; the skill, the command reference
  and the campaign guide cite them.

- The recommended install is a dependency of the project's own environment
  (venv or Conda) with no tag, branch or commit:
  `sherlock-kit @ git+https://github.com/FridrichMethod/sherlock-kit`. The
  installation guide, the README and both skills say so where they said to pin
  a release tag and never a branch. A new "Upgrades" section gives one command
  for uv (`uv sync --upgrade-package sherlock-kit`) and one for pip
  (`--force-reinstall --no-deps`: pip keeps the old commit while the version
  number is the same). Existing pins keep working. `CONTRIBUTING.md` says that
  a commit pushed to `main` is released to these projects.

- A real submission of a partition set is observed: one CPU-only job on
  `normal,owners` was accepted, showed the list in `squeue`, `scontrol` and
  `sacct` while pending and `normal` once it ran, and `shk status --task`
  reported `ran_on` `["normal"]`. The skill's Submit and Status items, the CLI
  reference and the throughput guide say so where they said "not observed
  live". A job of a set that starts in `owners`, a real submission of a set
  with GPUs, an array on a set and the requeued and cancelled cases stay
  unobserved.

- On a node that ran two jobs of the user, an `ssh` session from a login node
  joined the job that had started later. The skill's "Inspecting a running
  job" states this as observed once, in place of "not observed".

- `dev` takes no node request: Sherlock ignores `-w` there with a warning, and
  the run failed without running its script. The skill's "Short work" says
  never to ask for a node on `dev`.

- `docs/validation/observed-slurm.md` records the three observations under
  "A job submitted to a partition set", "The dev partition" and "A node with a
  running job".

## 0.13.0

This release lets `owners` share a `--partition` set with other partitions
and adds guidance for short work and for inspecting a running job. No
command, option or reply key is added or removed, and the `sbatch` argv of
every request that 0.12.0 accepted is that of 0.12.0. What `submit`,
`update`, `status`, `wait` and `requeue --self` accept, refuse or report
differently is listed under "Submit" and "Update, status and requeue
(compatibility)"; the texts that replies quote and that changed are listed
under "Visible on Sherlock" and "Policy and guidance". All four rules files
and both skills changed. The Marlowe surface stays provisional and may change
in a later release.

Guidance for short work: a check of seconds, an environment build, a compile,
a CPU or GPU test of a few minutes and a project's test suite. This guidance
changes no command, option, reply key, exit code, remote program or `sbatch`
argv; the texts that replies quote and that it changes are listed under
"Visible on Sherlock".

Guidance:

- Both skills gain a section "Short work" that says where such work runs.
  On Sherlock: the workstation for CPU test suites, a login node for checks
  of seconds and small pure-Python installs, one run on the interactive `dev`
  partition for compiling, heavy installs, tests beyond seconds and a GPU
  smoke test, and a short batch job for what exceeds `dev`. The `dev` run is
  one blocking `srun --partition=dev --time=MIN CMD`, from a workstation over
  the open master with the script on stdin. The section gives the command for
  both callers, the request, what a 6 GB GPU slice of `dev` proves, and the
  steps after a lost call: the job keeps running, so read it once and end it
  with `scancel` and its exact id. `sh_dev` takes no command and a command
  given to `salloc` runs on the login node, so neither is named as a way to
  run a command. On Marlowe, which documents no development, debug or test
  partition: the workstation or Sherlock for CPU work, a login node for
  compiling and environment builds, `--dry-run` and `--preflight` as the
  checks that create no job, and one short authorized `preempt` job for a GPU
  smoke test.
- The Sherlock workstation rules allow checks of seconds and small
  pure-Python installs on a login node over `sherlock-plain`. Both Sherlock
  rules files send compiling, heavy installs and tests beyond seconds to jobs,
  quick ones as one `dev` run (attended, in the workstation file's words).
  They word the ten-minute line as the site does: aggregate short tasks so
  that a job holds at least 10 useful minutes. One bundled `dev` run for a
  task's checks may take less; a planned series of short runs, a retry loop
  and padding are what the clause forbids. That is the toolkit's reading,
  recorded in the Sherlock policy guide. To stay within the 7 KiB cap the
  workstation file leaves the field groups of `shk update` to the skill and
  the command reference, both files drop "Sherlock's own limits apply." from
  the `bigmem` and `service` profiles, and the cluster file drops the pointer
  to `scontrol show job`.
- The Marlowe workstation rules allow light checks and environment builds on
  a login node over the open master, an owner decision, as the Marlowe
  cluster rules do for a session on a login node.
- The Sherlock rules files carry `Reviewed 2026-11-27` and the Marlowe rules
  files `Reviewed 2026-11-25`, each after a re-read of its site's sources
  (Sherlock's five site files; every page in the Marlowe policy guide's
  source table), none of which had changed.
- The rules files and both skills changed, so `shk install-skill --check`
  reports installed copies as stale; run `shk install-skill` again, with the
  same `--rules` (and `--site marlowe` for the Marlowe copies), to refresh
  them.

Visible on Sherlock:

- `submit --partition dev` is refused as before, exit 3 `batch_not_allowed`;
  its hint names `srun --partition=dev --time=MIN CMD` instead of `sh_dev`
  or `salloc`. The profile texts of `dev`, `bigmem` and `service` changed
  with the rules, in that message and in the profile that `shk occupancy`
  returns.

Documentation:

- The Sherlock policy guide records the readings behind the new text (the
  login-node allowance, the noninteractive `dev` run, the ten-minute clause,
  the lost call) with their basis in the site files. The Marlowe policy guide
  records the sources of the changed rules sentence and of the skill section.
  The Sherlock observation guide gains "The dev partition": its limits and
  GPU instances as read on 2026-11-25, what `sh_dev` runs, and two CPU-only
  runs that showed the noninteractive form, the exit status, network reach
  from a compute node and that a job outlives a lost call. The command
  reference, the installation guide, the campaign guide and the design guide
  follow.

Partition sets with `owners`: any listed, batch, non-borrowed partitions
share one `--partition` value, the department partitions `bioe` and `stat`
carry courtesy terms, and a restart alone is not an anomaly.

Submit:

- `submit --partition P,P...` accepts every set of listed batch partitions
  without a borrowed member: `owners,gpu`, `owners,gpu,bioe,stat` and
  `normal,owners` are accepted, where members had to share one `requeue` and
  one `preemptible` value. A set with a member that allows requeue (`owners`)
  is submitted with `--requeue --open-mode=append` by default; `--no-requeue`
  stays accepted, and `--requeue` on a set without such a member stays exit 3
  `requeue_not_allowed`. `partitions_incompatible` (exit 3) remains for a set
  with a borrowed member; the message that listed every member's
  `preemptible` and `requeue` values is gone. `btrippe` and `possu` stay
  alone.
- A set states that the job may run on any member, so every member's rules
  and courtesy text apply wherever it starts: a job of a set with `owners`
  must checkpoint and resume even when an attempt starts on another member.

Update, status and requeue (compatibility):

- `update --partition`: the target's requeue default, on when a member allows
  requeue, must equal the job's Requeue flag; the job's current partitions are
  not checked. The refusal `update: SHK_REFUSED preemptible` no longer occurs.
  A requeueable job moves only to `owners` or a set with `owners` (`owners` to
  `owners,gpu` is accepted; `owners,gpu` to `gpu` is refused `requeue`), any
  other job only to a target without it (`gpu,bioe,stat` to `owners,gpu` is
  refused `requeue`). A job pending on a borrowed or unlisted partition, and a
  job submitted `--no-requeue` on `owners`, can move to a listed non-borrowed
  target with their requeue value. The help text of `update --partition`
  changed.
- `status` and `wait`: `unexpected_preemption` (exit 6) is raised only for a
  PREEMPTED attempt on a non-preemptible partition, or on a list whose members
  are all such. A NODE_FAIL or REQUEUED attempt followed by a restart, and a
  restart whose earlier attempt is not visible, are no anomaly on any
  partition, single partitions included, also for jobs submitted with an older
  version; `shk wait` does not end on them. `max_restart`, `tasks.by_state`,
  `tasks.incomplete_history` and `cost.final` are unchanged and still show
  such a restart.
- `requeue --self` is accepted on every listed non-borrowed partition when the
  job has Requeue=1, so an attempt of a set with `owners` can requeue itself
  on any member. A job with Requeue=0 on such a partition is refused `policy`
  where it was refused `partition`. A job script needs this version installed
  on the cluster to requeue itself off `owners`.

Policy and guidance:

- The `bioe` profile text asks to respect fairshare, to leave room for other
  department users, to read `shk occupancy` first and to run few GPUs there,
  alone or in a set; the `stat` text reads "Same terms as `bioe`.". Both
  changed in the rules and in the profile that `shk occupancy` returns, so
  read the two partitions in one call (`--partition bioe --partition stat`).
  These are the owner's terms carried as text: `shk` counts nothing, warns of
  nothing and refuses nothing. The kit sets no number for `owners,gpu`.
- The Sherlock workstation rules name `owners,gpu` as the example of a set
  and say that a set falls under every member's rules. The skill and the
  campaign guide say how to size a submission that names `bioe` or `stat`
  from the occupancy reply and the array throttle, that every pending task of
  a set that lists `gpu` counts against the submit limits of the gpu partition
  QOS (Slurm source; Sherlock's values are not verified), and that a record
  waiting in `bioe` or `stat` is tried first and can preempt `owners` jobs on
  that department's nodes, the caller's own included.
- Marlowe: no file changes; it lists one partition. There too
  `update --partition` does not check the job's current partition.

Documentation:

- The Sherlock observation guide gains "Partition tiers and preemption": the
  priority tiers, PreemptMode, GraceTime, MaxTime and node overlap of
  `owners`, `gpu`, `bioe`, `stat` and `normal` as read on 2026-11-25, and two
  will-run tests (`--preflight`) in which Sherlock accepted `owners,gpu` and
  `owners,gpu,bioe,stat` with `--requeue`. It adds the Slurm source facts the
  change rests on. A real `sbatch` with a list, a natural preemption and a
  node-failure requeue are not observed live. The Sherlock policy guide
  records that combining `owners` with other partitions and the department
  terms are owner choices, beside what the site says about `owners`. The
  command reference, the design guide and the campaign guide follow.

Inspecting a running job: site rule 5 lets a tool reach a compute node by
`ssh` from a login node while a job of the user runs there. This guidance
changes no command, option, reply key, exit code, hint, profile text or
remote program.

Guidance:

- The Sherlock skill gains a section "Inspecting a running job": the command
  for a workstation (two hops: over the open master to a login node, and
  `ssh` from there, with a local script on stdin) and for a login node, what
  one look may run (own processes, the node-local job directory), what the
  session's shell provides and what is not observed. The session shares the
  job's allocation and ends with the job, so a look stays light, and an exit
  status 255 during a look may mean that the job ended. The skill's "Never"
  list adds killing a process on a compute node and a looped or open-ended
  `ssh` session to one.
- Both Sherlock rules files allow a bounded, light `ssh` from a login node to
  the node of an own running job, with no loops. The workstation file names
  the purpose, to inspect or debug own processes, and forbids killing
  processes there, as the cluster file already did. Keeping the session to
  inspection and debugging is the toolkit's choice: the site's documentation
  also allows running additional processes there.
- To stay within the 7 KiB cap, both files name the topic files only as
  "topic files beside it" (`AGENTS.md` lists the four), the workstation file
  drops the line on where the configuration is read from (the skill's
  "Configuration" section and the hint of a `config_required` refusal give
  it), and the cluster file drops the examples of scheduling an agent session
  (scrontab, begin, self-resubmission), which site rule 10 lists.
- Marlowe: no file changes; this guidance is Sherlock's.

Documentation:

- The Sherlock observation guide gains "A node with a running job": one
  CPU-only `dev` run on 2026-11-27 during which a login node reached the
  job's node without a prompt, the session ran in the job's cgroups on the
  job's one CPU, a script's exit status came back through both hops, and a
  session still open at the job's end was closed with it. The Sherlock policy
  guide records where the second half of rule 5 lands, the limits taken from
  rules 1, 6 and 10, the phrases left out for the cap and the toolkit's
  choice.

## 0.12.0

This release adds `shk usage`, an estimate of a Marlowe project account's
usage and cost, and guidance that a project names its `shk` version once. The `sbatch`
argv of both sites, the existing remote programs and the replies of the other
commands are those of 0.11.0, apart from the version text, `shk --help`,
which lists the new command, and the change listed under "Visible on
Sherlock". The Marlowe surface, `usage` and its packaged rate table included,
stays provisional and may change in a later release.

Guidance:

- The installation guide, the README and both skills say that `shk` releases
  often and that a project names its version once: in the tag of the pin,
  which the lock file records as a commit. The project's code, tests, job
  scripts and guides do not repeat the version, compare `shk --version` with
  a fixed string or bind the install by a wheel or hashes of their own; code
  that reads replies relies on `schema_version` and the documented keys. An
  upgrade then changes the tag and the lock. Both skills changed, so
  `shk install-skill --check` reports installed copies as stale after an
  upgrade to the release that carries this. No CLI change.

Additions: `shk usage`, for Marlowe.

- `shk --site marlowe usage --start YYYY-MM-DD [--end YYYY-MM-DD]`
  estimates the configured project account's GPU-hours, CPU-hours and cost
  per calendar month and rate period, for the whole account, for the caller
  and for the other members as one sum that names nobody. One read-only,
  free remote call reads the caller's association with the account
  (`sacctmgr`), one `sreport` per segment and the caller's runs
  (`sacct -X -D`), which it shares among the segments in proportion to their
  wall-clock overlap and breaks down by final state. The remote program runs
  these tools with `TZ` set to the rate table's time zone, so their dates
  and times are the site's whatever `TZ` the caller's environment holds.
  Dates are site-local (`America/Los_Angeles`), `--end` is exclusive and
  defaults to now, and the reply reports `next_check_after`. Prices come from a packaged table,
  `data/rates-marlowe.json`: the Basic Access rates of
  <https://marlowe-research.stanford.edu/access/>, read 2026-11-23, that is
  0.20 USD per GPU-hour and 0.005 USD per CPU-hour from 2026-01-01, and
  0.25 USD and 0.005 USD from 2026-09-01 to 2027-09-01. Each cost is one
  division by 3600 of an exact numerator, GPU-seconds times the GPU-hour
  price plus CPU-seconds times the CPU-hour price (summed over the segments
  for a total), rounded half up to cents. Usage from one month after the read
  date on (2026-12-23) is priced but provisional, summed apart and warned
  about; usage outside the table's periods is shown unpriced, and the total
  cost is then a lower bound (`cost_complete` false). Five fixed assumptions
  in the reply say, among other things, that it is an estimate and not the
  bill and that every run counts for its whole elapsed time. Errors: exit 3
  `no_rates` on a site without a rate table, before any remote call; exit 2
  `invalid_range`, as a JSON reply, when `--start` is not before the end;
  exit 1 `config_required` without `account`, `account_not_found` when the
  account is not one of the caller's associations, and `malformed_read` for
  an incomplete read (no end marker, or a Slurm client that exited nonzero),
  a record that does not parse or a missing login record.
- The Marlowe skill describes `shk usage`. It changed, so
  `shk install-skill --check` reports installed Marlowe copies as stale; run
  `shk --site marlowe install-skill` again, with the same `--rules`, to
  refresh them. No rules file changed.

Visible on Sherlock:

- `shk --help` lists `usage`, which refuses there with exit 3 `no_rates`.

Documentation:

- The command reference describes `shk usage`. The Marlowe policy guide
  records the rate table's source and read date and cites the free
  introductory GPU-hours to the observed `-free` accounts instead of
  suffixed accounts on `batch`. The Marlowe observation guide gains "Usage
  accounting" (the `sreport` and `sacct` formats, the association check,
  `PrivateData`, the `-free` accounts) and records that the site's
  chargeback script, which `shk` does not run, uses other prices than the
  published ones and writes cluster management state.

## 0.11.0

Additions: `shk wait`, and `shk` inside Marlowe jobs. The `sbatch` argv of both
sites, the remote programs and the replies of the other commands are those of
0.10.0, apart from the version text, `shk --help`, which lists the new
command, and the change listed under "Visible on Sherlock". The Marlowe surface stays provisional and
may change in a later release: the argv, the reply additions (`site`,
`estimate.note`), the content paths and, from this release, the in-job command
forms and the job-script template of the skill.

- `shk wait (--task T ... | --name NAME ... | --all) --timeout DUR [--interval DUR] [--max-pending DUR]`
  repeats the read that `shk status` makes for the same selection
  (`--campaign`, `--run-dir` and `--since` as for `status`; no `--job-id` and
  no `--details`) and prints one reply at the end: the last read's status
  reply with a `wait` object of `outcome`, `names`, `reads`, `started_at` and
  `timeout_at`. It ends at the first of, in this order: an anomaly
  (`anomaly`, exit 6), a failed name (`failed`: with `--task` or `--name`
  any listed name that is `failed`, with `--all` one that the wait saw
  `live`), no live name (`settled`), a live name whose current job has had
  no running task for `--max-pending` (`max_pending`), and less than 60 s
  left before the timeout (`timeout`), each exit 0. DUR takes the forms of
  `submit --time`; `--timeout` is required, from 1 minute to 168 hours,
  `--interval` defaults to 5 minutes and is at least 1 minute, and
  `--max-pending` is off by default and at least 1 minute when given; any
  other value is exit 1 `spec_invalid`. The first read comes 60 s after the
  start, so a wait never reads within 60 s of the reply before it. The delay
  doubles after a read in which nothing runs and nothing changed, up to 30
  minutes or the interval, and returns to the interval otherwise; with
  `--max-pending` a sleep is cut so that the next read falls on the earliest
  name's bound, but never to less than 60 s. Reads are therefore always at
  least 60 s apart. A read error ends the wait with that error and exit code,
  without a retry. It is read-only, writes nothing, and works on Sherlock and
  Marlowe with the ssh and the local executor.

Marlowe:

- `shk` may be called inside a Marlowe job, as
  `shk --site marlowe --executor local ...` by the absolute path of an
  environment with Python 3.11 or newer. No command needed a change for it:
  with `--site marlowe` the executor is local by itself on a Marlowe node.
  `requeue --self` (on `preempt`, the partition whose profile allows
  requeue), `allocation`, `status --job-id`, `status --name` and `manifest`
  need no configuration; `submit`, `status --task` and `cancel --task` need
  `--project-dir DIR` naming a Marlowe configuration on Marlowe. Nothing is
  exported into a job beside `SHK_NAME` and the submission token, and no
  environment variable selects a site.
- `requeue --self` and `allocation`, called with an executor other than the
  local one on a machine of another packaged site, answer exit 1
  `site_mismatch`, whose hint names that site, instead of exit 3 `self_only`
  or `local_only`: inside a Marlowe job a call without `--site marlowe` gets
  the hint that names the flag. On a workstation and on the selected site's
  own machines the replies are unchanged.
- The Marlowe rules files allow it in one sentence: "In jobs, bounded
  deterministic scripts may run `shk --site marlowe` within the authorized
  bound; no job that only waits or polls." They drop "shk inside jobs" from
  the Sherlock practice not to carry over, and word four other sentences more
  briefly to stay within the 7 KiB cap. Unlike on Sherlock, a Marlowe job does
  not submit and poll later stages: every job and every attempt is billed, so
  a job's `shk` calls are steps of its own work (`requeue --self` before the
  walltime, `allocation`, `manifest`, `status --job-id` of itself, at most a
  `submit` of one fixed next stage), stages are chained with `--after-ok`, and
  waiting is done from the workstation or a login-node session.
- The Marlowe skill gains "Inside a job": that rule, the command forms, what
  needs a configuration, what a missing `--site` answers, and a job-script
  template for the walltime case (`--signal B:USR1@300`, a checkpoint,
  `requeue --self`, a bound on `SLURM_RESTART_COUNT`, which counts
  preemptions too). The template covers one workload that the batch shell
  starts directly.
- Observed on Marlowe on 2026-11-22, in one CPU-only job with a ten-minute
  limit that ran the template around a stand-in workload: the automatic
  executor is local on a compute node; `allocation` proved the batch shell
  and, with `--step-id`, a process of an `srun` step; the time-limit signal
  reached the batch shell about 300 s before the limit; `requeue --self`
  printed its reply, the batch shell then died of SIGTERM, and a second
  attempt started about two minutes later with `SLURM_RESTART_COUNT` 1 and
  resumed from the checkpoint; `manifest` ran in the job, and
  `sbatch --test-only` was accepted from a compute node. A bounded `shk wait`
  from the workstation watched the job to its end. Not observed: a GPU job, an
  array element, a preempted attempt, and a `submit` that creates a job from
  inside a job; those rest on the offline tests. The Marlowe observation
  guide, `docs/validation/observed-marlowe.md`, holds the record.
- Deferred on purpose: a job template that reacts to a preemption signal (by
  Slurm's source the batch shell gets no signal at the start of a preemption's
  grace window; the sequence of a real preemption is not observed), and any
  export of the site or the executor into jobs.
- The Marlowe rules files carry `Reviewed 2026-11-22`, after a re-read of
  every page of the documentation site, none of which had changed. The pages
  state no rule on a job that requeues itself or submits a job.

Visible on Sherlock:

- `shk --help` lists `wait`.
- `requeue --self` and `allocation`, called with `--site marlowe` on a
  Sherlock node, answer exit 1 `site_mismatch`, whose hint names
  `--site sherlock`, instead of exit 3 `self_only` or `local_only`. Sherlock
  commands on Sherlock and every command on a workstation answer as before.

Guidance:

- The rules files of both sites and both skills: after a submit, an agent
  ends the turn and checks when the user asks, or runs one bounded
  `shk wait` as a background command whose exit its harness reports and acts
  on `wait.outcome`, instead of checking by hand. Reads by hand are for when
  they are needed, at least 60 s apart and otherwise rare; `watch`, a loop of
  `shk status`, a detached wait and scheduling or re-prompting agents are
  forbidden. The skills say what to do after each outcome, ask for at most
  one wait at a time over every name to watch, and count only a background
  command that the harness tracks and reports, never a shell `&`; without
  one, the wait runs in the foreground within the tool-call limit, or the
  agent ends the turn. To stay within the 7 KiB cap the rules files word
  other rules more briefly; the Sherlock cluster file leaves the limits of
  `shk update`, which `shk` enforces, and the Sherlock workstation file the
  note that `submit --dry-run` needs no socket to the skill.
- The Sherlock rules files carry `Reviewed 2026-11-22`, after a re-read of
  the five site files, none of which had changed.
- The rules files and both skills changed, so `shk install-skill --check`
  reports installed copies as stale; run `shk install-skill` again, with the
  same `--rules` (and `--site marlowe` for the Marlowe copies), to refresh
  them.

Documentation:

- The command reference describes `shk wait`, and the design guide, the
  README and both policy guides describe it as a bounded read loop over the
  status read and record how the rules carry Sherlock's site rules 1 and 10
  and its unattended-sessions policy for it.
- The command, installation, design and allocation guides describe `shk`
  inside a Marlowe job; the Marlowe policy guide gives the in-job rule its
  provenance; the Marlowe observation guide records the live check and, under
  "Not observed", what Slurm's source says about signals and requeues.
- The installation guide, the README and both skills describe how a project
  adopts `shk`: the pin, a project dependency on a release tag that a lock
  file records as its commit (a separate small environment only when the
  project environment cannot take `shk`), is separate from the configuration,
  `[tool.sherlock-kit]` in `pyproject.toml` when the project has one; an
  upgrade changes the tag, relocks or reinstalls and reruns `install-skill`
  with the same options.

## 0.10.0

Stanford's Marlowe cluster is a second packaged site. Sherlock stays the
default: its `sbatch` argv, replies, hints, exit 5 `next`, remote programs,
rules files, skill, partition table and executor detection are unchanged,
apart from the version text and the changes listed under "Visible on
Sherlock". The Marlowe argv, the reply additions (`site`, `estimate.note`)
and the Marlowe content paths (rules, skill and their project copies) are
provisional and may change in a later release.

Sites:

- The global option `--site {sherlock,marlowe}` and the configuration keys
  `site` (`sherlock` or `marlowe`, absent means `sherlock`) and `account`. A
  command that can reach a cluster takes `--site`, else the found
  configuration's `site`, else Sherlock; no environment variable selects a
  site. A `--site` that names another site than the found configuration is
  exit 1 `site_mismatch`, whose hint names `--project-dir`. `rules` and
  `install-skill` take the site from `--site` alone and never read a
  configuration.
- `sites.py` holds the two site records: default hosts (`marlowe-plain` for
  both Marlowe hosts), the Slurm client environment, the account rule, the
  on-cluster test, the site instructions file, the test before submit, the
  partition table, the rules files and the skill. No limit, duration, price
  or node shape is packaged.
- `account` must fully match `marlowe-[a-z]+[0-9]+`, which refuses
  `marlowe-users` and every suffixed account, and is `config_invalid` in a
  Sherlock configuration; a `control_host` or `data_host` that is a default
  alias of the other site is `config_invalid` too. A release without site
  support reads a Marlowe configuration as `config_invalid`.

Marlowe:

- The remote programs run after the fixed prelude `data/remote/site-env.sh`,
  which appends `/cm/shared/apps/slurm/current/bin` to `PATH` and exports
  `SLURM_CONF`: Marlowe's Slurm clients are not on the login `PATH`.
- `submit` requires `account`, dry run included (exit 1 `config_required`,
  with a hint to ask the user which base project account to charge), and
  passes `--account=<account>` directly after `--partition=`; the frozen spec
  gains no key.
- A plain `submit` runs Slurm's test (`sbatch --test-only`) after the
  duplicate read and before staging, and returns the preflight reply
  unchanged when Slurm refuses: exit 3, nothing staged.
- Every Marlowe preflight reply ends `estimate` with the provisional `note`
  "not a wait prediction on Marlowe; see the Marlowe rules": the start that
  the test prints is no wait prediction there.
- `data/partitions-marlowe.json` lists `preempt` alone (preemptible, requeue,
  GPUs). `unknown_partition` names the selected site's partitions, and the
  status anomalies and `update`, `occupancy` and `resources` use the selected
  site's table. The generated rules block names borrowed partitions only for
  a table that has one.
- Replies that print `executor` add `"site": "marlowe"` after it, and so does
  `doctor`; the `shk` commands in hints and the exit 5 `next` carry
  `--site marlowe`; messages name Marlowe (`Marlowe unreachable`,
  `is not a directory on Marlowe`), and the `--since` hint says that shk
  reads at most 31 days of accounting on every site.
- `doctor` checks the one `marlowe-plain` master once, reports no
  `site_instructions`, reports `site_mismatch` as a problem without checking
  masters, and with an invalid configuration checks the defaults of the site
  that `--site` names.
- `push` and `pull` go over `marlowe-plain`; on Marlowe they are refused with
  exit 3 `transfer_on_marlowe`.
- The local executor is chosen where Marlowe's Slurm configuration file
  exists, on a Marlowe login or compute node; that test never selects the
  site. A forced local executor (`--executor local`, `SHK_EXECUTOR=local`)
  where the selected site's test fails and another site's holds is exit 1
  `site_mismatch`.
- `shk --site marlowe rules workstation` and `shk --site marlowe rules cluster`
  print the new `data/rules/marlowe-workstation.md` and `marlowe-cluster.md`,
  and `shk --site marlowe install-skill` copies the new skill
  `sherlock-kit-marlowe` to `.claude/skills/sherlock-kit-marlowe/` and
  `.agents/skills/sherlock-kit-marlowe/` and, with `--rules`, the rules to
  `.claude/rules/sherlock-kit-marlowe.md`, beside the Sherlock copies. The
  help texts still name Sherlock.

Visible on Sherlock:

- `shk --help` lists `--site`.
- The hint of an unknown configuration key lists `account` and `site`, and a
  Sherlock configuration may write `site = "sherlock"`.
- `account` in a Sherlock configuration is `config_invalid` with the message
  "account is set, but site sherlock takes no account" instead of an unknown
  key, and a `control_host` or `data_host` of `marlowe-plain` is
  `config_invalid`.
- `--site marlowe` in a Sherlock project is exit 1 `site_mismatch`, for a dry
  run too: a dry run resolves the site.
- With an invalid configuration and invalid arguments, `status --since`,
  `resources`, `occupancy` and `update` answer `config_invalid` first, where
  they answered `spec_invalid` or `unknown_partition`: they resolve the site,
  which reads the configuration, before they check their arguments.

Documentation:

- `docs/marlowe-policy.md` records the source of every Marlowe rules sentence
  (documentation pages retrieved 2026-11-21, owner choices, toolkit choices),
  and `docs/validation/observed-marlowe.md` records Slurm 25.05.2 on Marlowe
  and `shk`'s own commands there, among them one CPU-only job that `shk`
  submitted, that ran and whose output `pull` verified. The command
  reference, the design guide, the installation guide (the `marlowe-plain`
  stanza, a project on both clusters, the remote root, `shk` on a login
  node), the README and the contributor guides describe the site.

## 0.9.0

Additions. Nothing else changes: the replies, frozen specs, `sbatch` argv
and remote programs of the other commands are byte-identical to 0.8.0
(`release` and `requeue` keep `control.sh`) apart from the version text and
the `batch_not_allowed` message for `dev`, which quotes the new `dev`
courtesy text, and `shk --help` lists the new command.

- `shk update --job-id N --expect-name NAME [--expect-token TOKEN]` changes
  one field group of one own job in place and keeps its job id, so its
  dependencies and the jobs that depend on it stay: `--time DUR` (a decrease,
  not below TimeMin), `--partition P[,P...]` (a listed partition or
  compatible set of the job's requeue and preemptible class), `--constraint X`
  and `--prefer X` (sent together), each only while every record pends, or
  `--throttle M` (an array's ArrayTaskThrottle, 1 to 1000, in any state).
  Zero or several groups are exit 1 `spec_invalid`, because Slurm applies the
  keys of one `scontrol update` one at a time without rollback; so are an
  `N_TASK` job id, an empty, too long or out-of-alphabet feature value
  (whitespace, `,` or `=`), the feature value `(null)` (how Slurm prints an
  unset value) and a throttle of 0.
- The partition checks of `submit` apply offline (`unknown_partition`,
  `batch_not_allowed`, `partitions_incompatible`), and a move to a borrowed
  partition is exit 3 `borrowed_not_allowed`: cancel, run `shk occupancy`,
  then resubmit with `--courtesy-ack`. The fixed program `update.sh` reads
  every record of the job once and refuses with exit 3 `remote_refused`
  before any change, naming the reason: identity (`name`, `uid`, `token`,
  `id`), a record that is not pending, a time limit increase or a value below
  TimeMin, another requeue or preemptible class, GPUs on a partition without
  them, a time limit above a member's MaxTime, a throttle on a job that is not
  an array, or a throttle raise on a borrowed partition.
- When every record already shows the value the reply is `unchanged`, with
  nothing dispatched. Otherwise one `scontrol update` runs, never retried, and
  one re-read decides: `updated` (exit 0) only when every record shows the
  requested value, whatever `scontrol` returned, and exit 5 otherwise, with
  `next` naming `shk status --job-id N --details`. The reply carries the
  field, the requested Slurm values, the records before and after, and
  Slurm's messages.
- `update` writes no file: the frozen spec stays the request as submitted, so
  `current.ran_on` still follows its partition list.

Guidance:

- Before GPU submission, the rules files, the skill and the campaign guide
  size a request to the worker's useful threads and measured peak host RAM
  plus headroom, and compare candidate requests by their
  `shk resources --summary --shape` slots in one fresh snapshot: a node whose
  GPU is free but whose CPUs or scheduler memory are taken has no slot. The
  accepted owner GPU defaults all stay: GPU models are scientifically
  equivalent, snapshots do not guarantee starts, the `--prefer` tier is purely
  a compute-capability ordering, so it applies across projects, and requeue
  restarts the script, not application state. None of the five site files had
  changed at the review of 2026-11-20.
- Login nodes follow site rule 1 and the site's `software.md`: small installs
  and checks that end in seconds may run on a login node; compiling, heavy
  installs and tests that need GPUs, many cores, much memory or more than
  about a minute run in an allocation, for quick ones the interactive `dev`
  partition (`sh_dev`, or `srun --partition=dev` with an explicit `--time`),
  not a batch job. The `dev` courtesy text in `partitions.json`, and so the
  generated partition block of both rules files, reads "Interactive only
  (`sh_dev`, `srun`): Sherlock rejects batch jobs, so `shk submit` refuses
  it. Quick tests and builds, never production runs." `workstation.md` uses
  `sherlock-plain` for light commands and installs, `cluster.md` adds installs
  to the light work allowed on login nodes, and both carry
  `Reviewed 2026-11-21`. The skill states the boundary, and the skill, the
  installation guide and the campaign guide allow a small pure-Python
  environment, such as the one that holds `shk`, to be created on a login
  node, with compiling and heavy installs inside an allocation.
- The rules files and the skill changed, for request sizing, for
  `shk update` (change a pending job with it, never with raw
  `scontrol update`) and for the login-node guidance, so
  `shk install-skill --check` reports installed copies as stale; run
  `shk install-skill` again, with the same `--rules`, to refresh them.

Documentation:

- The campaign guide describes running several revisions of a project from
  one Git mirror with a detached worktree per revision: what to record before
  submission, what to check at job startup (including an editable install
  that imports another checkout), and why a worktree, environment or model
  asset stays unchanged until every job that references it is terminal.
  Documentation only; no CLI change.

- The README is an overview with highlights, a diagram, a quick start and a
  command table. The command contracts, configuration keys and exit codes
  are in the new command reference, `docs/cli.md`, split into a section per
  command; install forms, environments on Sherlock and the SSH setup are in
  `docs/install.md`. Documentation only; no CLI change.

- `shk update` is observed on Sherlock (Slurm 25.11.9) with held pending jobs:
  time, features and throttle updates, the `unchanged` replies, the refusals,
  and two updates that Slurm rejected, which kept the record and read as exit
  5 followed by a status read. `docs/validation/observed-slurm.md` records
  them, and the design guide and the skill say what is still not observed live:
  a partition move that Slurm accepts and an update of an array with a started
  task. No CLI change.

## 0.8.0

Additions. Without the new options, replies, frozen specs and `sbatch` argv
are byte-identical to 0.7.1 apart from the version text and the compatibility
notes below.

- `shk submit --partition P,P...` takes compatible partitions as one
  comma-separated value, Slurm's own syntax (`--partition gpu,bioe,stat`).
  Every member must be listed and take batch jobs; the set is compatible when
  no member is borrowed and all members share one `requeue` and one
  `preemptible` value, and `--gpus` above 0 needs every member to allow GPUs.
  This is derived from the existing profile fields alone: `partitions.json`,
  the profiles and the courtesy texts are unchanged. So `gpu,bioe,stat`
  combines, `owners`, `btrippe` and `possu` stay alone, and `normal`, `bigmem`
  and `service` are in the class too; every member's courtesy text applies
  wherever the job starts. An incompatible set is exit 3
  `partitions_incompatible`, whose message names the borrowed members or
  lists every member with both values. The argv holds the value as given in
  the usual position, the job name does not depend on the partition, and the
  frozen spec adds `resources.partitions` only for more than one member. Only
  `submit` takes a list; `resources` and `occupancy` keep one name per
  `--partition` flag.
- `shk status --task` reports `current.ran_on`, directly after
  `current.partition`, for a job whose frozen spec lists several partitions:
  the sorted distinct partitions in which a task or attempt started, `[]`
  while no row shows a start. `current.partition` stays Slurm's text of the job's first
  row. `unknown_partition` and `unexpected_preemption` judge the members of a
  comma list; `--all`, `--name` and `--job-id` read no spec and print no
  `ran_on`.
- `shk resources --summary` reports the same single read as counts instead of
  per-node records: countable, unschedulable and unknown nodes and their
  configured, allocated and free CPUs, memory and GPUs, for the union of the
  shipped nodes and for each requested partition. `--by sku` and `--by class`
  add breakdowns by the `GPU_SKU:` and `CLASS:` features, and
  `--shape NAME:cpus=N,mem=SIZE[,gpus=N]` adds slot counts. A value with
  nothing known behind it is null, never 0; the reply carries its rules as
  four fixed texts and ranks nothing. `--by` and `--shape` without `--summary`
  are exit 1 `spec_invalid`, offline. Without `--summary` the reply is
  unchanged.
- `shk submit --preflight` adds `estimate` directly after `preflight`: a
  `status` of `parsed`, `absent` or `unparsed`, the start time as Slurm printed
  it with `start_zone: "sbatch-local"`, the node list and partition as printed,
  the line it was read from, and `observed_at`. Nothing is converted or
  guessed, and no key holds the temporary job id. The estimate is advisory;
  for a partition list Slurm names the first partition, in its own priority
  order, that can run the job, not the earliest start over the set. The
  `preflight` object, the exit codes and `preflight.sh` are unchanged.
- `shk allocation` adds `gpu_sku_candidates` after `membership_evidence`: per
  node record, the `GPU_SKU:` features as candidates for the GPU model,
  `ambiguous` for several candidates, several GPU types in `Gres` and
  `CfgTRES` or a MIG marker, and the three source fields, with a fixed
  `meaning` text. It reads no more from Slurm and never states which device
  the job got.
- `shk pull` states its payload-only contract: LOCAL holds exactly the regular
  files that `SHA256SUMS` lists and the directories they imply, without
  `SHA256SUMS` itself and without empty remote directories, and a validator
  must treat the stage as read-only, which the kit does not enforce. The
  `pulled` and `already_present` replies end with the constant
  `payload_contract` object that names it. Pull behavior and the receipt are
  unchanged.

Compatibility notes:

- Three replies gain one additive key each: `submit --preflight`
  (`estimate`), `allocation` (`gpu_sku_candidates`) and `pull`
  (`payload_contract`, in `pulled` and `already_present`).
- Two status verdicts change for rows that hold a comma-separated partition
  list, which shk 0.7.1 could not submit: an shk-named job on a list of listed
  partitions no longer gets `unknown_partition` (exit 6 in 0.7.1), and an
  interrupted attempt whose partition text is a list of listed,
  non-preemptible partitions gets `unexpected_preemption` (0.7.1 skipped a
  list). `unknown_partition` looks at every row of the job, not only the
  first, which differs only when the rows of one shk-named job differ.
- A `submit --partition` value with a repeated member (`gpu,gpu`) is exit 1
  `spec_invalid`; in 0.7.1 every value with a comma was exit 3
  `unknown_partition`. A repeated `--partition` flag keeps the 0.7.1 behavior:
  the last one wins.
- A job submitted with a partition list must be read with 0.8.0 or newer:
  older versions report `unknown_partition` (exit 6) while Slurm prints the
  list.
- The help texts of `submit --partition`, `resources`, `pull` and
  `pull --validate` changed; help is text, not a reply.

Guidance:

- The rules files, the skill and the guides add the owner's latest GPU
  guidance beside the accepted preferences, which all stay: GPU models are
  scientifically equivalent, so they may be mixed and a job may get another
  model after a requeue, and the model alone is no reason for new controls,
  cohorts, reruns or per-model qualification. Prioritize the earliest start,
  reduce oversized CPU requests, and keep only the memory, kernel and dtype
  requirements that have real evidence, and the site rules. The optional
  `--prefer` tier stays: it is purely a compute-capability ordering, so it
  applies across projects, and it is soft (Slurm tries it first, then the
  fallback `--constraint`). Nothing is tightened. Site-rule text and
  `Reviewed 2026-11-14` are unchanged.
- In both rules files the `### GPU scheduling defaults` section is rewritten,
  and both files stay within the 7168-byte cap. The comparison of authorized
  partitions by queue, setup, compute and recovery time and the pointer to
  department and `owners` partitions leave that section; the skill and the
  campaign guide carry them. The section leaves the borrowed budgets to the
  partition profiles, and the ban on padding and tiny jobs and the discovery
  of limits and features to the Jobs section of `workstation.md` and the Slurm section of
  `cluster.md`, which state them. `workstation.md` adds one sentence on compatible
  partition lists under Jobs. `cluster.md` drops the sentence that `shk push`
  and `pull` refuse there, which `shk` still enforces (exit 3) and the skill
  states, and its Slurm section writes the command list as
  `shk submit`/`status`/`cancel`. The skill, the campaign guide and the policy
  guide describe the new mechanisms, and the policy guide lists what the rules
  files leave out.
- The rules files and the skill changed, so `shk install-skill --check`
  reports installed copies as stale; run `shk install-skill` again, with the
  same `--rules`, to refresh them.

Documentation:

- The README, the design guide and the allocation contract describe partition
  lists, `ran_on`, the resource summary, the preflight estimate, the GPU SKU
  candidates and the payload-only pull. The Slurm compatibility evidence adds
  the source-confirmed facts these rest on, with links to the
  `slurm-25-11-9-1` tag, the attended read-only `--preflight` check of a
  partition list and what its exit 0 does not show, and lists the
  multi-partition, estimate, summary and GPU-type behavior as not observed
  live.

## 0.7.1

Intentional compatibility changes. Controllers that key on exit codes see more
exit 5 and never a false exit 3 after `sbatch` or `scancel` has run:

- `shk submit` no longer reports exit 3 `slurm_rejected`. Any result after
  `sbatch` was started other than a strict job id is exit 5 `action: unknown`,
  with `sbatch exit RC` and Slurm's stderr text in `detail` and the staged
  `NAME.STAMP.sh`, `.json` and `.err` kept under `<run-dir>/.shk/`. The remote
  marker `SHK_REJECTED` and the error token `slurm_rejected` are gone. A
  nonzero `sbatch` can follow an accepted submission, so no error text is
  treated as a definitive refusal; `shk submit --preflight` still gives a
  definitive Slurm verdict (exit 3) without creating a job. A name whose
  submission never landed reads `stale` and submits like `new` when it has no
  earlier job in the 30-day window that submit reads; when it has one, it keeps that job's
  `done` or `failed` state and `current.job_id` and still needs `--resubmit`.
  The attempt landed only if `current.job_id` is newer than the one seen
  before the submit.
- A nonzero `sbatch` whose stdout is, trailing newlines aside, one strict job
  id line (`N` or `N;CLUSTER`, a positive decimal integer without a leading
  zero) is exit 0 `submitted`, with the staged files renamed to the job id;
  `sbatch --wait` returns the job's exit code. Before, it was exit 3 with the
  staged provenance deleted. The id is matched as bytes under any login
  locale, so only ASCII digits form one.
- A nonzero `scancel` in `shk cancel` is exit 5 `action: unknown` with
  `scancel exit RC` and the stderr text in `detail`, instead of exit 3.
- When the Slurm client's result is not confirmed, the `detail` of the exit 5
  reply begins `<program> outcome not confirmed` instead of
  `unparsed <program> reply`, where `<program>` is the remote program:
  `submit`, `cancel`, or `control` for `shk release` and `shk requeue`;
  `detail` is evidence text, not a token to match.
- An empty or whitespace-only `--constraint`, `--prefer` or `--signal` is
  refused offline, exit 1 `spec_invalid`. Before, an empty value was dropped
  silently from the `sbatch` request and a whitespace-only one was passed to
  `sbatch`. Omitted options leave the frozen spec and argv byte-identical.
- `shk pull` exits 1 `remote_failed` with `find`'s message when the remote
  enumeration of REMOTE fails (an unreadable subdirectory, for example), and
  promotes nothing. Before, the inventory check could pass with files it had
  not listed.

Fixes:

- `shk cancel --task ""` (an unset shell variable, for example) is refused
  offline, exit 1 `spec_invalid`, like `submit` and `status`. Before, it ended
  as `internal_error`.
- `shk requeue --self` and `shk release --job-id A_k` work for an element of a
  throttled array: `ArrayTaskId` is read as the first word after the key, so a
  following `ArrayTaskThrottle=N` field no longer makes the identity check
  refuse.
- Replies of the remote programs are records separated by LF only. The
  `SHK_SPEC` payload has its LF bytes flattened to spaces remotely and every
  local parser splits on LF alone, so run-directory text or a job name
  containing another line separator cannot add a record or a completion
  marker. A spec file that spans several lines is read as one record, so
  `status` reports its task count.
- On a borrowed partition the submit reply adds
  `request: {tasks, throttle, minutes}` and, when others are running and the
  request has more than 2 tasks, one factual total-work advisory in `warnings`
  (array tasks, throttle or none, minutes). The budget warning keeps its
  trigger and quotes "about 2 jobs x 2 h" as the courtesy budget only for a
  partition whose courtesy text contains it. Nothing is refused; partition
  profiles and courtesy texts are unchanged.
- `allocation --hostlist` and `resources --partition` say `repeatable` in
  their help.
- Tests: a state matrix in `tests/test_slurm.py` covers the pending fallback
  and the terminal Slurm states of name resolution; the packaging fixture
  ignores the global Git configuration (commit signing, for example); the
  two-hop `bin/shk` check runs under the interpreter being tested; an OR
  expression in `--constraint` and `--prefer` is followed through the real
  submit program; `tests/test_records.py` covers the LF-only record
  separation.

Documentation:

- Remove the completed dependency-refactor implementation handoff from release
  documentation and source distributions. Add a documentation index and task
  document lifecycle guidance; retain the Slurm compatibility evidence.
- Name the main checkout's ignored `.state/<task>/` as the durable task
  storage: `git worktree remove` deletes a worktree's ignored files, so
  evidence is copied out first.
- Record limits of the current behavior: do not wrap `shk` in an outer timeout
  shorter than its own (if `shk` itself is killed, a mutation in flight is
  outcome unknown and a transfer may still be running); a failed or timed-out
  push can leave a truncated file under its final name; `already_present`
  means that the receipt beside LOCAL names the manifest, and LOCAL is not
  verified again.
- GPU campaign guidance: a passed pilot admits its configuration over the
  compatible OR set already narrowed by hard requirements; separate validation
  is for a member with a concrete open uncertainty. Borrowed partitions:
  `btrippe` has no blanket daytime prohibition, `possu` keeps its 00:00-07:00
  Pacific window.
- CPU thread budgets: a script that sets only `OMP_NUM_THREADS` stays capped
  by `OMP_THREAD_LIMIT` and the library-specific variables, and a submission
  made from inside a budgeted job inherits its variables, so a nested
  submission passes its own `--cpu-thread-budget N`.
- Write repeatable flags in the repeated form in the command reference, add
  `cpu_threads.py` to the design guide, align the policy provenance with the
  wording of the rules files, correct "snapshots do not guarantee starts" in
  both rules files, and list `--prefer`, OR feature expressions, the
  thread-budget `env` prefix and three source-confirmed Slurm behaviors as not
  observed live.
- Development and packaging changes that shipped between 0.6.0 and 0.7.0
  without an entry: `build` and `hypothesis` joined the `dev` extra;
  `tests/prepare_wheelhouse.py` prepares a per-Python wheelhouse and
  `SHK_TEST_WHEELHOUSE` became required, beside `SHK_BUILD_PYTHON`, for the
  sdist, wheel, editable and source-launcher checks; CI prepares its
  environments and wheelhouse online and then runs the suite offline; bounded
  Hypothesis property tests cover the pure parsers and reducers. A bounded
  Pydantic validation pilot was evaluated and not adopted: the runtime keeps
  no dependencies.

## 0.7.0

- Add `shk submit --prefer` to pass preferred node features to Slurm and record
  them in the frozen spec. Without it, argv and resource fields are unchanged.
  Preferred features are tried independently before the fallback constraint;
  include all hard requirements in both expressions.

- Deliver owner GPU/partition preferences in both rules and the installed skill:
  broad compatible GPU choices, hardware provenance without automatic scientific
  cohort splitting, idempotent owners recovery, parallel ready work and longer
  useful bundles with bounded resource-aware rebalancing. Partition courtesy
  and TOML keys are unchanged.

- Refresh the site-policy comparison, including explicitly requested scratch
  environments and the storage/installation guidance.

- Add a parallel GPU campaign guide and self-contained skill checklist for CPU preparation, independent first pilots, bounded dispatch, explicit work-state counts and safe ownership transfer. Documentation only; no CLI or partition policy changes.

- Document project-pinned standalone installations and project-local agent content,
  including absolute-path commands inside Sherlock allocations. Remove the skill's
  global-launcher fallback; runtime behavior, version and packaged rules stay the same.

- Give the README Quick start a minimal `~/.ssh/config` for the default
  `sherlock-plain` (login node) and `sherlock-dtn` (DTN) aliases, and state that
  `control_host` and `data_host` accept any other OpenSSH aliases as long as the
  two differ. Documentation only.

## 0.6.0

- `shk submit --cpu-thread-budget [N]` (N defaults to 1 and is at most `--cpus`)
  or project `cpu_thread_budget = N` runs sbatch under `env` with the OpenMP,
  MKL, OpenBLAS, BLIS, vecLib and NumExpr thread variables set to N per task,
  also with `APPTAINERENV_` and `SINGULARITYENV_` prefixes, and records
  `cpu_thread_policy` in the spec. They are launch defaults that a script can
  override, not an OS-thread limit; without the option or the key, argv and spec
  are unchanged. See [CPU thread budgets](docs/cpu-threads.md).
- Sherlock's login banner still leaves parsed output, but each banner line is now
  written once per process to stderr: site rule 12 (added 2026-10-19) forbids
  filtering out instruction reminders.
- Both rules files carry site rule 12: read `AGENTS.md` and the task's topic
  files at session start and after any summary or compaction, since memory or an
  earlier read is no substitute, and keep the rule in handoffs. In the cluster
  file `OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK` yields to `--cpu-thread-budget`.
  Both files were reviewed against the site files on 2026-10-21; see
  [docs/sherlock-policy.md](docs/sherlock-policy.md) for what made room.

## 0.5.0

- Operational JSON adds `schema_version: 1`; existing result keys and exits,
  help, rules and version text remain compatible.

- `status --details` retains queue, accounting and queued `scontrol` identities,
  including physical IDs, DBIndex, clusters, times, comments, UID and raw lines.
  Repeatable `--job-id` queries only the current UID, supports legacy names and
  lists one entry per selected base job in job id order; detailed ID queries read
  the queue without expired-ID filters while accounting keeps exact ID filters.
  Distinct accounting identities no longer collapse at `(JobID, Restarts)`.

  - Control records come from one `scontrol show job` per queued base job (array
    elements appear once); records outside the selection (siblings, other own
    jobs, other projects under `--all`) are ignored instead of marking the query
    incomplete, and `scontrol` times are UTC like `squeue` and `sacct`.
  - Raw queue and accounting fields are separated by the ASCII unit separator
    (0x1F), so a `|` in a comment or job name no longer poisons every name.
  - Accounting rows of jobs that never had an allocation (held or pending jobs
    cancelled before start, pending array remainders) are complete evidence, and
    a terminal one has a final zero cost; queue rows without nodes report null
    CPUs and start.
  - A failed `squeue` or `sacct` read is exit 1 `malformed_read` like plain
    status, keeping the evidence and `details.returncodes` but no name summaries;
    a failed control read alone exits 0 with `complete: false`. Each entry's
    `current.evidence_complete` covers its own job.
  - A selected name whose rows all fail to parse (for example hetjob ids `N+k`)
    is exit 1 `malformed_read` like plain status, keeping the evidence, instead
    of `new`; a name's unreadable row withdraws only its own final cost. A
    requested ID without readable rows is listed in `missing_job_ids`.
  - `duplicate_live` and `unknown_partition` apply to `shk.` names only, and
    `unexpected_preemption` is judged on the partition of each interrupted
    attempt, so legacy jobs sharing a script name or running on another group's
    partition no longer exit 6.

- Without a spec file, an array's task count is inferred only when its tasks run
  0 to max: 1-based, stepped or partly aged-out arrays have null count and missing
  tasks, a state that follows the observed tasks (no longer `failed`) and a
  nonfinal cost. Explicit task rows outrank pending accounting aggregates.
  `status --since` accepts 1 to 31 days, the widest window Sherlock's slurmdbd
  answers.

- `resources` reports Slurm configured minus allocated node capacity; OS FreeMem
  is never used. Nodes are filtered on Sherlock by their `Partitions=` list, each
  once, and keep their raw line; `complete`, `malformed`, the cadence and one
  top-level `provenance` precede `nodes`. Each node adds `schedulable` from its
  State flags (false for DOWN, DRAIN, FAIL, MAINTENANCE, NOT_RESPONDING, RESERVED
  and similar; PLANNED and COMPLETING stay true): count free capacity only there.
  A failed `scontrol` read is exit 1 `malformed_read`.

- `submit --preflight` runs `sbatch --test-only` without submitting or writing
  provenance; a Slurm refusal is exit 3 and an unreachable or timed-out
  controller is exit 1 `malformed_read` with a retry hint. `--hold` and the public
  `--submission-token` are CLI-owned options frozen with the spec; `--hold` needs
  a token, which the job sees as `SHK_SUBMISSION_TOKEN` (an inherited one is
  unset otherwise). A leading `#SBATCH --comment` is refused only when a token
  owns Comment. Submit, `--preflight` and `--dry-run` refuse `dev` offline (exit 3
  `batch_not_allowed`): Sherlock keeps it for interactive sessions; partition
  profiles gain a `batch` flag.

- Exact `release` checks UID, name, token and user hold and keeps Slurm's error
  text. `requeue --self` requires a local current allocation, Slurm PID membership
  in the physical `SLURM_JOB_ID`, the job's own `scontrol` record (the array meta
  element also returns its siblings), the current UID and name, RUNNING, a
  partition whose profile allows requeue and Requeue=1; `--expect-token` is
  optional and checked when given. An array element is requeued as
  `ArrayJobId_ArrayTaskId`, never as the bare array id; identity and policy fields
  come from the record's leading fields, never from free text such as Comment.
  Lost mutation replies
  remain unknown (exit 5) with Slurm's message; checkpoint/retry decisions stay
  outside the kit.

- `shk --executor local allocation --pid PID --job-id N_OR_N_TASK [--step-id S]`
  verifies a local worker's UID, PID membership (`pidinfo`, `listpids`), host and
  allocation and reports actual resources, topology and hashed raw records. The
  array meta element selects its own record among siblings, an array step is
  queried as `ArrayJobId_ArrayTaskId.STEP` as Slurm prints it, and timeouts or
  controller errors are retryable reads distinct from non-membership. No
  admission policy (hostlist caps, mandatory topology, affinity equality) is
  applied.

- Pull keeps incoming directories owner-writable across large file-list batches
  with the receiver-local `--chmod=Du+rwx`; the restricted DTN rsync server
  command, file bytes and file permissions are unchanged. Before resuming, a stage
  directory lacking owner access gets it back (an ordinary pull issues no chmod;
  a refused repair is exit 1 `stage_unwritable`), a stage directory another user
  owns or a symlinked stage root is refused, and child symlink targets are never
  followed or chmodded.

- Rules distinguish bounded deterministic compute controllers running in a
  Slurm allocation with `--executor local` from prohibited future agent
  sessions. Releasing a job held on a borrowed partition counts as submitting it;
  the reason for a cancellation goes to the user. Array grammar is `N[%M]`
  throughout. The skill documents allocation, release, requeue and resources.

- Both rules files are reviewed against all five site files as of 2026-10-18.
  They carry the site's new ban on SSH servers on any node (rule 5, added
  2026-10-13) and summarize the numbered rules more fully: `sherlock-plain` is a
  login node for light commands, intensive job I/O stays off the home
  filesystems, no help in extending scratch lifetime, no shell polling loops,
  large or shared environments in `$GROUP_HOME`, no probing of shared
  infrastructure, only one's own or shared directories (never merely readable
  ones) and one's own processes, and no `--resubmit` after a failure before its
  cause is found.

- The offline suite stays hermetic inside Slurm jobs: importing `tests/fakes`
  removes inherited `SLURM_*`, `SBATCH_*`, `SQUEUE_*`, `SACCT_*`, `SCANCEL_*`,
  `SHK_*` and `SHERLOCK_KIT_*` variables and exported shell functions, puts
  blocking stubs for every Slurm client on `PATH` behind each test's fakes, and
  refuses a `TMPDIR` that cannot execute files; `tests/run_suite.py` fails a run
  that reached a stub. A run inside a Sherlock job had reached the real `squeue`
  and `scontrol`.

- `docs/validation/observed-slurm.md` records the 2026-10-18 live verification on
  Slurm 25.11.8 and corrects the old DTN note.

- `shk doctor` no longer warns about leftover 0.3 `SHERLOCK_KIT_*` variables, and
  dead or duplicated code is removed. Building needs only `setuptools>=80` (no
  `wheel`) and no longer warns that the packaged data directories are absent from
  `packages`.

## 0.4.1

- Recovery commands after an unknown submit or cancel outcome preserve the
  original project directory and executor, so the status read still selects
  the right task after the caller changes directories.
- SSH master checks distinguish local permission failures, timeouts and other
  check failures from a missing master. Codex permission failures now point to
  per-command approval instead of asking the user to reopen the master.
- The skill and workstation rules explain sandbox failures, the parent
  directory needed for a first push, checking the UTC clock before status,
  malformed-read recovery and the text output of help and usage errors.
- Submission guidance requires status reconciliation after an unknown outcome
  before considering another submit.

## 0.4.0

**Breaking.** A lean rewrite: one small standard-library package, `shk`, with
Slurm as the only source of truth and no local or remote state of its own. Job
names derive from the logical task (`shk.<project>.<task slug>.<hash>`), so a
retry reuses the name and deduplication reads `squeue` and `sacct`. Remote work
runs as fixed POSIX `sh` programs over the existing OpenSSH control masters, and
`shk` never logs in.

- Removed: the attempt registry on Sherlock and its `registry_root`, attempt ids,
  `reconcile` with `--acknowledge-preemption` and `--abandon`, the private
  configuration file, borrowed-partition grants, the guard hooks and their
  adapters, the pin, projection and identity machinery (`shk policy`,
  `build_identity.json`, `SHERLOCK.md`), the frozen launcher and its state root
  (`SHERLOCK_KIT_STATE_ROOT`, `~/.local/share/sherlock-kit`), the authentication
  cooldown, the query cache and the JSON fetch manifest with producer digests.
  0.3.0 names (`shk-<hex>`) cannot collide with 0.4.0 names; 0.4.0 never reads
  the old registry.
- New: `[tool.sherlock-kit]` project configuration in `pyproject.toml` (or
  `sherlock-kit.toml`), found in the nearest directory at or above the working
  directory; `shk submit` with `--task`, `--resubmit REASON` and `--dry-run`;
  `shk status` by task, name or `--all` with `next_check_after`; `shk cancel`
  for one name; `shk push` and `shk pull` with a `SHA256SUMS` manifest
  (`shk manifest DIR`), an optional project validator and a receipt beside the
  destination; `shk rules {workstation,cluster}`; `shk install-skill`; `bin/shk`
  (mode 100755), a stdlib-only entry point that dotfiles links from its
  submodule.
- Transport: `ssh -O check` before every dial; without a usable master, exit 4
  `auth_required` (open the master) or `unavailable` (fix `~/.ssh/config`, or
  install OpenSSH). Dials are mux-only with `-oProxyCommand=false`; a transport
  failure after the check is exit 4 with the hint `run shk doctor`. On Sherlock
  the local executor runs the same programs and `push`/`pull` are refused.
- Partitions: the ten profiles carry over; listing is the authorization fact,
  borrowed partitions need `--courtesy-ack`, and the possu window and btrippe
  budget are courtesy text. `#SBATCH` lines may set anything except the
  directives `shk` owns (account, exclude, GPUs, partition, array, dependency,
  begin, job name) or start a heterogeneous job.
- Rules and skill: `src/sherlock_kit/data/rules/workstation.md` and `cluster.md`,
  rewritten from the Sherlock site files read on 2026-10-10 (purge evasion is
  account termination on the first occurrence; no agent module is named), and
  one `sherlock-kit` skill for Claude Code and Codex.
- Documentation: `docs/design.md`, `docs/sherlock-policy.md` and
  `docs/validation/observed-slurm.md` replace the 0.3.0 guides.
- Development: ruff (lint and format), mypy and pre-commit, run in CI; the
  version is the literal `sherlock_kit.__version__`, read by `pyproject.toml` as
  its dynamic version (build with `setuptools>=80`); `pip install -e '.[dev]'`
  installs the tools.

| 0.3.0 | 0.4.0 |
|---|---|
| `shk policy`, `shk policy --projection` | `shk rules workstation`, `shk rules cluster` |
| `shk policy --identity` | `shk --version` |
| `shk submit --config private.json --spec attempt.json [--apply]` | `shk submit --task T --script FILE --partition P --cpus N --mem SIZE --time DUR [--dry-run]` |
| retry naming `parent_attempt` | `shk submit ... --resubmit "<reason>"` |
| `shk status --attempt ID`, `shk reconcile --attempt ID` | `shk status --task T` or `--name NAME` |
| `shk status --all`, `shk reconcile --all` | `shk status --all` |
| `reconcile --acknowledge-preemption`, `reconcile --abandon` | none: nothing is recorded; report the anomaly, then `--resubmit` |
| `shk occupancy --config private.json --partition P` | `shk occupancy --partition P` |
| `shk fetch ... --manifest M --destination D`, `fetch --local` | `shk pull REMOTE LOCAL [--validate NAME]` |
| JSON manifest with producer digests | `SHA256SUMS` (`shk manifest DIR` or `sha256sum`) |
| private configuration, grants | `[tool.sherlock-kit]`, `--courtesy-ack` |
| `shk guard`, plugin and `sherlock-kit-operate` skills | the `sherlock-kit` skill, `shk install-skill` |
| pinned frozen install and launcher | a pip install in the project environment, or the dotfiles submodule `bin/shk` |

## 0.3.0

Slurm as the source of truth, job arrays and the full partition table. The local
SQLite ledger with its reservations, budgets and cost caps is gone: the only
durable attempt state is an attempt registry on Sherlock (`registry_root`) plus
Slurm accounting, so any POSIX workstation with the frozen toolkit and the
private configuration can operate. Every new path is tested offline by executing
the real registry program against fake `sbatch`/`sacct`/`squeue` binaries. A
live CPU pilot on `normal` on 2026-10-10 (one 4-task array, throttle 2) exercised
the registry runner, `status` through the throttled, partial and terminal phases,
`reconcile --all`, DTN fetch with the attempt sidecar and `fetch --local`; see
the acceptance document. Lost replies, `--abandon` and preemption paths remain
offline evidence. The partition-table change has no live pilot of its own.

- Registry (`sherlock_registry`, standard library, Python 3.11-3.14): the CLI
  ships the module's own source to the login node as a self-decoding
  `python3 -c` program with `submit`, `read`, `event` and `fetch-manifest`
  subcommands, so runner, reader and event writer resolve attempts with the same
  code against a query taken on the login node under the registry lock. Layout
  under `registry_root` (owned, 0700, no symlinks): `.lock`, `tasks/<key>` (the
  latest attempt of a logical task), `attempts/<id>/record.json`,
  `submitted.json`, `not_sent.json`, `ack-<epoch>.json`, `abandoned.json` and
  `resolved.json`. Every file is create-once (private temporary file plus
  `link`), nothing is read-modify-written and timestamps are stamped on the
  login node.
- Private configuration: new required key `registry_root` (absolute canonical
  POSIX path on the control host); `state_root` and `limits` are refused by the
  unknown-field message as the migration signal. Typed commands keep only
  `auth-backoff.json` and the new 60 s query cache `query-cache.json` (0600,
  its own lock, sentinel semantics, expired entries pruned on write, malformed
  or public files refused) under an explicit `transport.backoff_file` or
  `SHERLOCK_KIT_STATE_ROOT`; with neither they refuse to run instead of using
  `$HOME`. Grants keep grantee, evidence reference, validity, partitions and
  scope; a legacy limits member is ignored.
- Submission: `submit --apply` makes one runner call per attempt with a fresh
  id, records `record.json` before `sbatch` and maps the single reply line to
  `submitted` (exit 0), `not_sent` (exit 1, recorded; resubmit naming the id as
  `parent_attempt`), a translated refusal (exit 2, nothing recorded) or `unknown`
  (exit 2, `shk status --attempt ID`). Logical-task deduplication and the retry
  rule live in the registry: a retry names `parent_attempt`, and the parent must
  be `not_sent`, `abandoned` or `terminal` without a `COMPLETED` task.
- Job arrays: `resources.array = {"count": 2..1000, "throttle": 1..count}`
  emits `--array=0-<count-1>[%throttle]` and `slurm-%A_%a` logs; sacct `N_k`
  task rows and `N_[a-b%t]` pending or cancelled aggregates are reconciled per
  task and restart, reported as `tasks {count, terminal, running, pending, missing, by_state, incomplete_history}`, with cost summed over complete task
  and restart groups and `known` only when every task is terminal with complete
  accounting.
- Reconciliation: `status`/`reconcile --attempt ID` and `--all` make one cached
  reader call (one `sacct --name=shk-A,shk-B,...` on the login node; 500 open
  attempts, 50,000 rows); resolutions are `not_sent`, `abandoned`,
  `inconclusive`, `abandonable`, `identified`, `terminal`,
  `unexpected_preemption` and `error`. New `reconcile --attempt ID --abandon [--note T]` closes an attempt that stayed absent from accounting for 900 s
  without a known job id after a fresh `squeue` check on the login node;
  `--acknowledge-preemption [--note T]` now writes a per-task waiver under the
  registry lock from a fresh query and needs the network. `reconcile` writes
  `resolved.json` for fresh terminal attempts, which bounds `--all`; a
  `submitted.json` job id that differs from accounting is an `error`
  (`job_id_conflict`) and never releases. `status --local` and
  `reconcile --local` are removed.
- Fetch: the control-side manifest read is the registry's `fetch-manifest`, and
  an attempt sidecar `.NAME.shk-attempt.json` (attempt, producer, validator
  identity, manifest and its SHA256) is written durably beside the destination
  before the transaction record; `fetch --local` recovers from that sidecar
  alone, so a destination promoted by 0.2.0 needs one remote fetch first.
- Removed: `Coordinator`, SQLite, budgets, reservations, cost floor, quarantine,
  `recover`, `scheduler_cost`, legacy-profile dispatch, evidence helpers,
  `REMOTE_MANIFEST`, `state_root`, `limits`. 0.2.0 ledger attempts are not
  migrated: resolve them with the old installation, then archive
  `coordinator.sqlite3`.
- Full partition table: `sherlock_kit_data/partitions.json` adds the public
  `bigmem`, `dev`, `service` and `gpu` profiles (not preemptible, not borrowed;
  GPUs allowed on `gpu` and `dev`), the department GPU profiles `bioe` and `stat`
  (not borrowed, fairshare courtesy) and the borrowed GPU profile `possu` (grant
  required; its courtesy text confines submission to 00:00-07:00 Pacific).
  `partitions_sha256` changes accordingly; frozen attempts keep the profile they
  were admitted with. Documentation names every profile and the borrowed set
  (`btrippe`, `possu`) and states that a courtesy time window is honoured by the
  operator or agent, not checked by the toolkit.
- Policy: two projection bullets change (a lost mutation reply is resolved by
  `shk status --attempt ID` against the registry and accounting; "budgets" is
  dropped from the explicit-inputs sentence) and the decisions section describes
  the registry model. `policy_sha256` changes, so the dotfiles pin and both
  delivered projections must be regenerated before new managed admissions.
- Tests: `tests/test_registry.py` executes the runner, reader and event writer
  in-process against a temporary registry with fake Slurm binaries, including
  three concurrent runners on one logical task; `tests/fake_remote.py` drives the
  CLI the same way; `tests/test_release_metadata.py` ties the version strings,
  the projection, the documented config keys and the skill adapters, and
  `tests/test_orchestration.py` ties the constants duplicated from the registry.

## 0.2.0

Partition profiles, requeue-aware reconciliation, batch reconciliation and
partition occupancy. Every new path is tested offline against synthetic scheduler
responses, and a live owners/btrippe GPU pilot on 2026-10-09 exercised GPU
admission, one operator-issued requeue with restart-aware accounting, `--all`,
occupancy and DTN fetch (see acceptance evidence); natural preemption remains
offline evidence. All of it is engineering evidence, not scientific acceptance.

- Packaged partition profile table (`sherlock_kit_data/partitions.json`, module
  `sherlock_partitions`): `normal`, `owners` and `btrippe` with boolean
  `preemptible`/`requeue`/`borrowed`/`gpus_allowed` flags and a courtesy sentence,
  no caps. Unknown partitions are refused offline at spec check, GPUs only where
  allowed, `requeue` defaults to the profile and is refused where it forbids it.
- Admission freezes the profile and `partitions_sha256` into the attempt, consults
  a grant only for borrowed profiles (a configured `btrippe` grant no longer blocks
  `normal` submissions) and charges open or uncertified attempts at the larger of
  their estimate and stored lower bound. Dispatch emits `--requeue --open-mode=append`
  or `--no-requeue` from the frozen profile and refuses specs frozen by 0.1.0, so
  such `not_sent` attempts can no longer be dispatched and keep their reservation
  until explicitly resolved.
- Reconciliation groups accounting rows by restart: the highest restart is
  authoritative, `BOOT_FAIL` and `DEADLINE` are terminal, `PREEMPTED` ends only a
  non-requeued preemptible job, costs sum over restarts as a never-decreasing lower
  bound and are certified only with a complete restart history. Preemption or a
  restart on a non-preemptible profile is `unexpected_preemption` (exit 2,
  reservation kept) until `reconcile --attempt ID --acknowledge-preemption`.
  The submit-time tolerance is 300 seconds and the sacct cache key is per attempt.
- `status --all`/`reconcile --all` reconcile every reserved submitting/submitted/unknown
  attempt through one cached `sacct --name` list; a single attempt's contract
  violation is reported as an `error` entry. `occupancy --partition NAME` reports
  per-user running/pending jobs and running GPUs from fixed-width `squeue -O`
  output and gates nothing.
- Transport: the shared authentication cooldown arms only when OpenSSH exits 255
  with an authentication message; `auth_failure`, `record_auth_failure` and
  `cooldown_active` are public. rsync failures and deadlines raise `TransferError`
  with a bounded stderr tail instead of a traceback; `data_transfer` prepends the
  data host, refuses during a cooldown and arms it on a DTN authentication failure.
- Identity: `policy_identity()` reports `partitions_sha256` in both modes, frozen
  installs validate it, doctor and admission compare it only when a pin advertises
  it. `private_config` refuses unknown keys.
- The policy projection lists the packaged profiles verbatim. This changes
  `policy_sha256`, so the dotfiles pin and both delivered projections must be
  regenerated before new managed admissions. The package, Claude plugin and
  changelog versions are tied by `tests/test_release_metadata.py`.
- Offline in-process tests (`tests/test_cli_flows.py`) drive `status`, `--all`,
  `--acknowledge-preemption`, `submit --apply` gate ordering, remote fetch wiring
  and `occupancy` through the CLI against a faked transport.

## 0.1.0

Initial release prepared from the accepted foundation and CPU pilot.

- Canonical source-backed Sherlock policy, provenance identity and verified
  instruction projections for Claude Code and Codex.
- Bounded noninteractive OpenSSH with shared authentication cooldown and
  read-only local/explicit remote doctor.
- Typed single-allocation CPU submission, shared SQLite admission/budgets,
  durable uncertainty and identity-bound reconciliation with cached queries.
- Manifest-bound rsync transfer, frozen workload validators, atomic artifact
  promotion and durable offline recovery across toolkit updates.
- Narrow opt-in guard and namespaced first-party skills, tested with both
  actual clients. Production registration/trust is explicit.
- Explicit runtime state placement, release documentation and full POSIX CI.

Supported limits and real acceptance were in the acceptance document of the
0.1.0 to 0.3.0 trees; its live Slurm observations are now in
[observed Slurm behavior](docs/validation/observed-slurm.md). No research
code/data, borrowed-partition authorization or generic GPU recovery is
distributed.
