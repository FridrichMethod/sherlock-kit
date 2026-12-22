---
name: sherlock-kit-marlowe
description: Run, track, update and cancel Slurm jobs on Stanford's Marlowe cluster (partition preempt, billed per GPU-hour and CPU-hour), run light commands on its login nodes, and move small and medium data to and from Marlowe with checksummed transfers, all through shk --site marlowe. Use for any Marlowe job, login-node command, data transfer or queue question, or when shk reports an SSH or authentication problem with Marlowe.
---

# sherlock-kit on Marlowe (`shk --site marlowe`)

`shk` submits and tracks Marlowe jobs by name, runs commands on a login node and moves data over the user's `marlowe-plain` OpenSSH master. Slurm is the only source of truth; `shk` keeps no local state. Every command except `exec`, `rules`, `--version` and help prints one JSON document with `schema_version: 1` on stdout; usage errors print text on stderr (exit 2).

Every Marlowe command is `shk --site marlowe ...`. The examples below run where the Marlowe configuration is the nearest one; elsewhere add `--project-dir DIR` after `--site marlowe`. Sherlock work uses the `sherlock-kit` skill. This skill does not restate the rules: if they are not loaded in this session, read `shk --site marlowe rules workstation` (on a workstation) or `shk --site marlowe rules cluster` (on a Marlowe login node) first. Paths in backticks such as `docs/cli.md` are files of the sherlock-kit repository, https://github.com/FridrichMethod/sherlock-kit, which holds the full command reference and the evidence behind this skill.

## Setup check

1. Use the user's `shk` on PATH, normally `~/.local/bin/shk`, or the selected project environment's own executable when installed. Check `command -v shk` and `shk --version`. Never run real work from a `source` checkout. Avoid `uv run shk`, which can change a project environment. A release whose `shk --help` lists no `--site` cannot drive Marlowe. Jobs need 0.11.0 or newer, `wait --wake-on` 0.15.0 or newer, `exec` 0.16.0 or newer. Install or update only when authorized. The user installer (`sh install.sh`, or `dotfiles payloads sync shk` on a dotfiles host) updates both personal skills with the CLI. Keep a project's explicit pin unless asked to change it. Read replies by `schema_version` and documented keys (`docs/install.md`).
2. `shk --site marlowe doctor` is read-only and offline: it checks Python, ssh, rsync, the configuration and the `marlowe-plain` master without dialing. `--remote` adds one read-only call on Marlowe.
3. In Codex, a sandbox startup failure or local SSH socket `Permission denied` / `Operation not permitted` is not a missing master: request per-command approval for the blocked command and retry once; never disable the sandbox or grant writes to all of HOME.
4. Marlowe's system Python is older than the required 3.11. Install using a persistent interpreter available on compute nodes, for instance in a micromamba login environment. Resolve `realpath -e "$HOME/.local/bin/shk"` on Marlowe and verify the executable with `--version` before submission. Use that absolute path for each job and every restart. Preserve that installation and interpreter while in use. On a login node `shk --site marlowe ...` runs Slurm locally.

## Two-cluster layout

A project on both clusters keeps its Sherlock table where it is and adds a Marlowe configuration in its own directory:

```toml
# <repo>/marlowe/sherlock-kit.toml
site = "marlowe"
project = "demo-mw"                        # distinct from the Sherlock project value
remote_root = "/scratch/m000000/USER/demo"
account = "marlowe-m000000"                # the base project account
```

- `account` is required, dry run included: the base account `marlowe-<project id>`, never guessed from `$PROJECT_ID`. Suffixed accounts, `marlowe-users` and an `#SBATCH` line that sets the account are refused.
- From the repository root, where the Sherlock table is nearest, add `--project-dir marlowe`; without it the command is exit 1 `site_mismatch`. An older shk that reads this file exits 1 `config_invalid`.
- Never put secrets, partitions, QOS or Slurm paths in the configuration; its keys are in `docs/cli.md`, section "Configuration".

## Workflow

```sh
shk --site marlowe doctor
shk --site marlowe push data/inputs /scratch/m000000/USER/demo/inputs
shk --site marlowe submit --task train-a --script job.sh --partition preempt --cpus 8 --mem 64G --gpus 1 --time 2h --dry-run
shk --site marlowe submit --task train-a --script job.sh --partition preempt --cpus 8 --mem 64G --gpus 1 --time 2h
shk --site marlowe wait --task train-a --timeout 24h --max-pending 12h
shk --site marlowe status --task train-a
mkdir -p results
shk --site marlowe pull /scratch/m000000/USER/demo/runs/NAME/out results/NAME
```

- `--dry-run` is offline and prints the job name, the `sbatch` argv (with `--account`) and the frozen spec. A real submit needs the user's authorization of the campaign, as the rules say. A CPU-only job within the owner's CPU-only allowance (Short work) needs no separate yes.
- The name is `shk.<project>.<task slug>.<hash>` from project, `--campaign` (default `default`) and `--task`. A second submit of a live name is refused (exit 3); a done or failed task needs `--resubmit "<reason>"`; find the cause of a failure first. Deduplication reads `squeue` and the last 30 days of `sacct`.
- Partition, CPUs, memory and walltime are explicit; GPUs only with `--gpus N` (an untyped `-G N`). `preempt` is the only listed partition (any other is exit 3 `unknown_partition`); its jobs get `--requeue` and append every attempt to the same Slurm log. Many independent tasks go in one array, `--array N[%M]`.
- A plain submit first runs Slurm's test (`sbatch --test-only`); a refusal is exit 3 with nothing staged and the preflight reply (`"action": "preflight"`, Slurm's text in `preflight.stderr`): change the request. `Requested node configuration is not available` means typed GRES, `--tmp`, more GPUs on one node than it has, or no schedulable node right now: read `shk --site marlowe resources --partition preempt --summary` (a snapshot, not a reservation; `--shape NAME:cpus=N,mem=SIZE,gpus=N` counts how many such requests fit) before changing the request. A controller transport failure is exit 1 `malformed_read`, not a refusal.
- `submit` reports `submitted` (exit 0) with `job_id`. Report the job id, then end the turn and check when the user asks, or run one bounded wait (Waiting).
- Read status by hand only as the rules allow, never before `next_check_after` (a wait's reply carries it too), and one `shk --site marlowe status --all` instead of a read per task; never `watch` or loop status: `shk --site marlowe wait` watches instead. States: `new`, `live` (pending, running or completing), `done`, `failed`, `stale` (provenance but no Slurm rows in the window; treated as `new`). `current` is the newest job of the name: `current.tasks.by_state` counts Slurm states, `current.max_restart` the restarts.
- `shk --site marlowe cancel --task train-a` cancels only the live jobs of that name; `action: nothing_live` (exit 0) means that there was none and nothing was cancelled. `shk --site marlowe update --job-id N --expect-name NAME --time DUR` lowers a pending job's walltime, and `--throttle M` changes an array's throttle. `shk --site marlowe release` frees only a hold that `submit --hold` set, never a job held after a requeue (the rules say how to recover that).

## Waiting

`shk --site marlowe wait` is one bounded, read-only watch, so that an agent spends no turns on a queued job (details: `docs/cli.md`, section `wait`).

- It selects names as status does (`--task` or `--name`, both repeatable, or `--all`, with `--since`; `--campaign` and `--run-dir` go only with `--task`) and needs `--timeout DUR` (1 minute to 168 hours). It reads every `--interval DUR` (default 5m, at least 1m; doubled, up to 30 minutes or the interval if longer, while nothing runs or changes); its first read comes 60 s after it starts, so it may start right after any reply. DUR takes the forms of `submit --time`.
- `--max-pending DUR` also ends it for a live name whose current job has been pending, with no running task, for that long. `--wake-on EVENT` (one of `start`, `task-failed`, `requeue` per flag, repeatable) also ends it with `changed` when a name's current job gets a running task after none, more failed tasks, or a higher `current.max_restart` or a new REQUEUE_HOLD task; the first read is the baseline.
- Its one reply is the last status read plus `wait` (`outcome`, `names`, with `--wake-on` `events`, `reads`, `started_at`, `timeout_at`); `wait.events` maps each name with an event at the last read to its events, at every outcome.

Act on `wait.outcome`, and on `wait.events` after any outcome besides that outcome's action:

- `settled` (no name live): check that each is `done`, then pull.
- `failed` (with `--all`, only a name the wait saw live): when the entry of a name in `wait.names` is missing or not `failed`, its pending job was cancelled before it could start, so do not pull; else diagnose first; resubmit only with a found cause and within the authorization. A job submitted with `--after-ok` on the failed job never runs, not even after the resubmission, which has a new job id: within the same authorization cancel it and submit it again with `--after-ok NEWID` and `--resubmit`.
- `anomaly` (exit 6): stop and report.
- `max_pending`: read `current.tasks.by_state` (a REQUEUE_HOLD job stays live: report it as the rules say) and `shk --site marlowe resources --partition preempt --summary`, and consider a shorter walltime with `shk --site marlowe update`.
- `start`: the job runs. `task-failed`: diagnose those elements as for `failed` while the rest run; every running element is billed, so decide with the user whether to cancel what cannot succeed.
- `requeue`: compare `current.max_restart` with the authorized retry bound and, once the job runs again, check that it resumed from its checkpoint: arm `start` when `current.tasks.running` is 0; above 0, the job already runs again (check its log now) or other elements run (check at a later reply). If it pends, read `shk --site marlowe status --task T --details` once for a hold reason and report a REQUEUE_HOLD or a launch-failure hold as the rules say (a later `requeue` for it is the same hold).
- `timeout`: run another wait or end the turn. Any other exit is the read's error: act on its code.

Production runs (many jobs or array elements queued at once): leave preemption and requeue to Slurm. Requeue stays on and the script stops itself at the authorized retry bound, so a requeue needs no turn, no status read and no cancel or resubmit. Queue the authorized work first, then run one wait over every name, without `--wake-on requeue` or `--wake-on start` and with `--max-pending` as the backstop for a held job, and act only on what Slurm cannot settle: `failed` (a time limit, an error, out of memory, the retry bound), `anomaly`, `max_pending` and the final `settled`. Every reply shows `current.max_restart` and REQUEUE_HOLD in `current.tasks.by_state`: compare them with the bound at the next wake. Arm `requeue` only for a pilot that proves the resume, or for a job whose restarts you were asked to watch.

Then wait again over the names still waited for, by repeated `--task`, never `--all` (it reports no failure before its first read), arming only the events you will act on (no `task-failed` once you let a failing array finish); keep a held name only with `--max-pending`, or leave it out until the user decides. Pass the same `--max-pending` each time, never what is left of it; it can end a wait only if that wait's `--timeout` is at least a minute longer, so with shorter waits judge the pending time from the replies' `queried_at`. Compare each reply with the last one you acted on (`current.tasks.running`, `current.tasks.failed`, `current.max_restart`, REQUEUE_HOLD): a change before a wait's first read wakes no one.

Run the wait as a background command that the harness tracks and whose exit it reports (Claude Code: Bash `run_in_background`); where nothing reports that exit (Codex), run it in the foreground with a `--timeout` within the tool-call limit, or end the turn; never start it with `&` and never poll its output. Run at most one wait, over every name to watch; after a further submit, let it end, or stop it and start one wait over all names by repeated `--task`, listing only the names still waited for: it reports a name that failed in between at its first read, and an `--all` wait does not, so after an `--all` wait read every name's `state` in its reply. Never detach it so that it outlives the session (`nohup`, a plain `&`, `setsid`, `disown`, `tmux`, `screen`, cron) or use it to re-prompt an agent.

## Exec

`shk --site marlowe exec` runs one command on Marlowe: from a workstation over the `marlowe-plain` master on a login node, and locally on a login node or inside a job. From a workstation, light reads and checks and (owner) environment builds go through it, never raw ssh. It checks nothing in the command: Short work and the rules decide what may run on a login node. It prints no JSON: stdin, stdout and stderr pass through unchanged; never filter them.

```sh
shk --site marlowe exec <<'EOF'
module avail uv
ls -l "$SCRATCH/$USER/demo/runs"
EOF
shk --site marlowe exec -- tail -n 80 /scratch/m000000/USER/demo/runs/NAME/slurm-123.out
shk --site marlowe exec --timeout 20m < build.sh
```

- Always write `--site marlowe`: without it exec exits 255 `site_required` when it finds a Marlowe configuration and runs on Sherlock when it finds none. Where another cluster's configuration is the nearest, add `--project-dir` (exit 255 `site_mismatch` otherwise).
- Script form (no command): a login `bash -l -s` reads the script from stdin, so `module` and cluster variables work (Lmod prints a note on stderr); a terminal on stdin is exit 2. A command in the script that reads stdin itself (`srun`, `ssh`) swallows the rest of the script, often with exit 0: give it `</dev/null`. Argv form (`-- CMD ARG...`): exactly that argv, with no remote expansion and no `module`; your local shell expands `$VAR` before shk sees it, so use the script form for cluster variables and pipes. Both forms forward stdin and have the Slurm clients on `PATH`.
- `--timeout DUR` bounds the call: default 120 s, forms `30s`, `90m`, `2h` or `H:MM:SS`. When a local backstop ends the call, the remote side may still be running.
- Exit status: the command's; 124 (137 after the kill) when the timeout fired; 2 for a usage error; 255 when shk or ssh failed (or the command itself exited 255). A failure of shk's own leaves stdout empty and prints `shk: TOKEN: MESSAGE` (and `shk: hint: HINT`) on stderr: act on `auth_required` and `unavailable` as on exit 4, and on `site_required` and `site_mismatch` by the hint.
- exec can run `srun`, `salloc` or `sbatch`, which start billed jobs, and nothing in shk stops them. Submit, update and cancel only through shk's own commands, never raw `sbatch`, `scontrol update` or `scancel` through exec; `srun` and `salloc` only with the user's authorization, CPU-only ones too (the CPU-only allowance in Short work covers jobs through `submit` only).

## Short work

No development, debug or test partition is documented on Marlowe, and `preempt` is the only partition in the packaged table (the site has three). Run a check, build or test on the first of these that can hold it:

- CPU work and test suites: on the workstation first (owner). CPU-only work of a Marlowe task that the workstation cannot hold runs on Marlowe (owner), on a login node or in a CPU-only job as below, not on Sherlock: a task lives on one cluster.
- A Marlowe login node, in a session there or (owner) through `shk --site marlowe exec` from a workstation session: short, light commands, compiling and (owner) environment builds. Site: login nodes "are for editing, compiling, submitting jobs, and moving data. Short, light commands are fine; heavy or long-running work is not." Large environments go under `/projects/PROJECT` or scratch, not the small home. A login node has no GPU. From a workstation, run each build or check as one blocking, attended call (in the foreground or as a background command that the harness tracks) with an exec `--timeout` above its duration and a tool-call timeout above that; never `nohup`, a plain `&`, `setsid`, `tmux` or `screen`. After a lost or killed call (an exec timeout, 124 or 137, included), check on that login node, through `shk --site marlowe exec` over the same master (`hostname`, `ps -u USER -f`), that it has ended before you start it again.
- Checks that create no job: `shk --site marlowe submit ... --dry-run` (offline) and `--preflight` (Slurm's verdict; its start time is not a wait prediction).
- CPU-only work beyond a login node: CPU-only `preempt` jobs through `shk --site marlowe submit` (owner). Such a job, each array element counted as one, needs no separate yes while it requests at most 32 CPU-hours (CPUs x walltime, for example 8 CPUs x 4 h) and the Marlowe task's requested CPU-hours, all its jobs and every attempt counted, stay at most 200. Larger CPU work, and any GPU, needs a yes to a stated bound, each GPU round its own.
- A GPU smoke test: one short authorized `preempt` job through `shk --site marlowe submit`, with every pending check bundled into its script. Ask for its bound first, tasks x GPUs and CPUs x walltime x (1 + retries), for example 1 x (1 GPU and 8 CPUs) x 10 min x (1 + 1); each round needs its own yes, and no bound stands for later rounds. At the site's recharge rates such a job costs a few cents per attempt. Keep the walltime short: a preempted test restarts from the top as another billed attempt.
- No interactive allocation: an agent has no terminal to hold one.
- Never submit GPU work while developing or testing sherlock-kit itself. Develop and test it on Marlowe with `--dry-run`, `--preflight` and held jobs, never a job that runs unless the owner authorizes it.

## Exit codes

Every command except exec:

| Code | Meaning | Do |
|---|---|---|
| 0 | ok | continue |
| 1 | configuration, spec, verification, validator, malformed reply or failed remote read | fix the input; for `site_mismatch` follow its hint (`--project-dir` to the Marlowe configuration, or the missing `--site marlowe` inside a job); for `malformed_read` follow its hint (one read retry after 60 s) |
| 2 | usage error | read `shk <cmd> --help` |
| 3 | refused, and nothing was submitted, staged, cancelled, released, requeued or updated | read the message; change the request, not the guard |
| 4 | SSH transport or master check unavailable | `auth_required`: ask the user to run the hint (`ssh marlowe-plain`), then retry once. `unavailable` with a `~/.ssh/config` hint: the client config needs fixing; logging in again does not help. Local permission denial: Setup check 3. Other `unavailable`: run `shk --site marlowe doctor`, retry once after about a minute, then stop and tell the user. `timeout`: follow its hint |
| 5 | outcome unknown after a dispatched submit, cancel, release, requeue or update; `detail` carries the evidence | run the reply's `next` (a status read) as given, not before the time it names (at least 60 s); never resubmit or repeat a mutation blind |
| 6 | status ok, but the newest job of a name has an anomaly | stop and report it to the user |

Errors print `{"ok": false, "error": TOKEN, "message": ..., "hint": ...}` without a `site` key, except the errors of `status --details`, which keep the read's `executor` and `site`; hints that name an shk command carry the selector.

## Job scripts

- `module` works under a plain `#!/bin/bash`, the Slurm clients are on PATH, no GPU is visible without `--gpus`, and compute nodes reach the internet. `TMPDIR` is `/tmp`; job-local space is `/local_scratch/$USER.$SLURM_JOB_ID`, wiped when the job ends: copy what must survive to scratch. The job environment is captured from a login shell, so keep login startup files light and quiet: a failing capture can leave a job requeued and held.
- The job runs in `--run-dir` (default `<remote_root>/runs/<name>`), which keeps `.shk/<name>.<jobid>.sh` and `.json`. `$SHK_NAME` holds the job name and `$SHK_SUBMISSION_TOKEN` the token of `--submission-token`; no variable names the site. `#SBATCH` lines may not set what shk owns (account, exclude, GPUs or gres, TRES per task, memory or CPUs per GPU, memory per CPU, partition, array, dependency, begin, job name, hold, wait).
- Preemption restarts the script from the top: checkpoint and resume as the rules say, and stop at the authorized retry bound, for example `[ "${SLURM_RESTART_COUNT:-0}" -le 3 ] || exit 1` near the top. `SLURM_RESTART_COUNT` is unset in the first attempt and counts every restart: preemptions, failed launches and self-requeues alike.

## Inside a job

- shk calls inside a Marlowe job are steps of the job's own work: `requeue --self` before the walltime, `allocation`, `manifest`, `status --job-id` of the job itself, and at most a `submit` of a fixed next stage. The bound the user authorized covers every job the script can submit and every attempt; the stage list is fixed and finite, and no job submits its own kind again. No `shk wait` and no status loop inside a job (a job that waits is billed idle time): chain stages with `--after-ok` and wait from the workstation or a login-node session. Array elements never submit the next stage (each would submit it, and `$SLURM_JOB_ID` names one element): submit it once from outside with `--after-ok ARRAYJOBID`. Never start or schedule an agent or LLM session from a job.
- Write every call as `shk --site marlowe --executor local ...` by the absolute path from Setup check 4. The explicit executor makes a wrong machine fail instead of dialing. In a job, an exit 4 that names `sherlock-plain` means a missing `--site marlowe`, not a missing login.
- `requeue --self --expect-name "$SHK_NAME"`, `allocation --pid PID --job-id ID`, `status --job-id ID`, `status --name "$SHK_NAME"` and `manifest DIR` need no configuration; `submit`, `status --task` and `cancel --task` need `--project-dir DIR` naming a Marlowe configuration on Marlowe. A restarted attempt runs an in-job `submit` again: treat its exit 3 with `error` `live`, `done` or `failed` as already submitted, and any other exit 3 as a failure. A configuration of another site at or above the run directory makes `--site marlowe` exit 1 `site_mismatch`: pass `--project-dir` naming the Marlowe configuration's directory or one without a configuration, such as the run directory.
- `requeue --self` requeues only the running job (or array element) it is called from, on `preempt`. Each requeued attempt is billed, is one of the authorized retries, and queues again like a new submission. Nothing after an accepted requeue is sure to run: checkpoint first, request last. A lost reply is exit 5: never retry blind.
- `allocation --pid PID --job-id ID [--step-id N]` proves that a PID of the current UID belongs to the job (and step) on this node and reports its CPUs, GPUs and nodes. `malformed_read` and exit 4 `timeout` say nothing about the PID: repeat the command once after 60 s before giving up the allocation. On Marlowe `gpu_sku_candidates` holds empty `candidates` (GPUs are untyped).

```bash
#!/bin/bash
# Submit with --time T --signal B:USR1@300: Slurm sends USR1 to this shell alone about 300 s
# before the time limit, never in a preemption. Every other end kills the workload at once.
shk=/path/to/selected/bin/shk   # replace with the resolved path before submission
max_restarts=3                                       # authorized retries; preemptions count too
[ "${SLURM_RESTART_COUNT:-0}" -le "$max_restarts" ] || exit 1

requeue() {
    kill -TERM "$work" 2>/dev/null                   # the workload saves a checkpoint and exits
    wait "$work"
    [ "${SLURM_RESTART_COUNT:-0}" -lt "$max_restarts" ] || exit 1
    "$shk" --site marlowe --executor local requeue --self --expect-name "$SHK_NAME"
    exit                                             # nothing after an accepted requeue is sure to run
}
trap requeue USR1

./work --resume &                                    # directly, not through srun; in the background
work=$!
wait "$work"
status=$?
trap '' USR1                                         # past the workload: finish, never requeue
exit "$status"
```

- The template covers one workload that the batch shell starts directly, not through `srun`. Choose the signal's lead (300 above) longer than a checkpoint save plus about a minute and well below `--time`: with `--time` at or under the lead every attempt requeues itself at once until the bound. Set `max_restarts` to the authorized retries, which cover the planned walltime segments plus preemptions. A job stopped at the bound ends failed with its checkpoint and is resubmitted only with the user's consent. Make a later start of a finished workload cheap (`./work --resume` exits 0 at once): a job can be started again after its work is done.
- Periodic checkpoints are the only guarantee: by Slurm's source a preemption gives the batch shell no signal before the end of its grace window, and a script must not exit by itself when its workload is signaled (Slurm's behavior: `docs/validation/observed-marlowe.md`, section "Signals and requeues in Slurm's source").

## Data

- `shk --site marlowe push LOCAL REMOTE` copies over the login-node master into REMOTE (absolute, under `remote_root` unless `--anywhere`) and never deletes. REMOTE's parent must exist (otherwise exit 1 `transfer_failed`), so create `remote_root` once before the first push: `shk --site marlowe exec -- mkdir -p /scratch/m000000/USER/demo`. Symlinks are sent as links, not as the files they point to: replace a link that leaves LOCAL with the file first. Submit a job that reads REMOTE only after push exits 0: a failed push can leave a truncated file.
- `shk --site marlowe pull REMOTE LOCAL [--validate NAME] [--replace]` needs `REMOTE/SHA256SUMS` and an existing parent of LOCAL, copies exactly the listed files into a stage beside LOCAL, verifies every hash, runs validator NAME from the `[validators]` table on the stage (its last argument, read-only), then renames the stage onto LOCAL and writes a receipt. `already_present` rests on that receipt; LOCAL is not verified again.
- The job writes the manifest over its output directory DIR (for example `out/` under the run directory, never the run directory itself) as its last step: `shk --site marlowe manifest DIR` when shk's environment is available in the job, else `(cd DIR && find . -name '.shk*' -prune -o -type f ! -name SHA256SUMS -printf '%P\0' | sort -z | xargs -0r sha256sum --) > DIR/SHA256SUMS`. The elements of an array share the run directory: each writes only its own files, for example under `out/$SLURM_ARRAY_TASK_ID/`, and the manifest of the shared `out/` is written once, after the whole array has ended; a `SHA256SUMS` below DIR's top is neither listed nor pulled. A `--resubmit` runs in the same run directory, and the manifest lists every file under DIR, leftovers of the earlier attempt included: when the rerun must not build on that attempt, submit it with a new `--run-dir`.
- On Marlowe itself push and pull are refused (exit 3 `transfer_on_marlowe`): transfers start outside Marlowe.

## Never

- Run raw `sbatch`, `scancel`, `squeue` loops or `scontrol update` when shk covers the task, or `scancel -u $USER`.
- Wrap shk in an outer timeout shorter than its own (a submit can take about 4 minutes): a mutation in flight then becomes outcome unknown.
