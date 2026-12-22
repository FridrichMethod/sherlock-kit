---
name: sherlock-kit
description: Run commands and short tests on Stanford's Sherlock cluster, run, track, update and cancel Slurm jobs and job arrays there, move data to and from Sherlock with checksummed transfers, and check partition occupancy before using borrowed partitions, all through the shk CLI. Use for any Sherlock command, job, data transfer, queue or occupancy question, or when shk reports an SSH or authentication problem.
---

# sherlock-kit (`shk`)

`shk` runs commands on Sherlock, submits and tracks Sherlock jobs by name and moves data through the DTN. Slurm is the only source of truth; `shk` keeps no local state. Operational results print one JSON document with `schema_version: 1` on stdout, except `shk exec`, which passes a command's streams and exit status through (see Exec); `shk rules`, `shk --version` and help print text, and usage errors print text on stderr (exit 2). Paths that begin with `docs/`, such as `docs/cli.md`, the full command reference, are files in the sherlock-kit repository, https://github.com/FridrichMethod/sherlock-kit.

## Setup check

1. Use the user's `shk` on PATH, normally `~/.local/bin/shk`, or the selected project environment's own executable when installed. Check `command -v shk`. Avoid `uv run shk`, which can change a project environment. Install or update only when authorized. The user installer (`sh install.sh`, or `dotfiles payloads sync shk` on a dotfiles host) updates both personal skills with the CLI. Keep a project's explicit pin unless asked to change it. For a job or controller resolve `realpath -e "$HOME/.local/bin/shk"` on Sherlock before submission, verify the executable with `--version` and use the resulting absolute path throughout, including restarts. Preserve that installation and interpreter while in use. Read replies by `schema_version` and documented keys (`docs/install.md`).
2. Run `shk --version`: `sherlock-kit X.Y.Z (FORM)`. FORM is `git <commit>` (installed from the repository), `editable <path>`, `submodule <path>`, `source <path>` (a development checkout: never use it for real work) or `unknown`. The controller extensions require shk 0.5 or newer, and `exec` 0.16.0 or newer; with an older one, or when a command or flag here is missing, follow `shk <cmd> --help` instead.
3. If no Sherlock rules are loaded in this session, read them first: `shk rules workstation` on a workstation, `shk rules cluster` on Sherlock.
4. `shk doctor` is read-only and offline (`--remote` adds one read-only call on Sherlock).
5. In Codex, a sandbox startup failure or local SSH socket `Permission denied` / `Operation not permitted` does not mean a missing master. Request per-command approval for the blocked command, then retry once; never disable the sandbox or grant writes to all of HOME. Even offline `doctor` needs control-socket access; `submit --dry-run` does not. On Sherlock, per-command approval is expected because the Codex sandbox cannot start there.

## Exit codes

| Code | Meaning | Do |
|---|---|---|
| 0 | ok | continue |
| 1 | config, spec, verification, validator, malformed reply, failed remote read | fix input errors before retrying; for `malformed_read`, follow its hint if present (one read retry after 60 s; `shk doctor --remote` checks remote tools) |
| 2 | usage error | read `shk <cmd> --help` |
| 3 | refused, and nothing was submitted, cancelled, released, requeued or updated: live duplicate, finished task without `--resubmit`, missing `--courtesy-ack`, `dev` (no batch jobs), an `#SBATCH` directive shk owns, a borrowed `update` target, a remote guard that stopped before `sbatch`, `scancel` or `scontrol` ran, a `--preflight` request that Slurm rejects, push or pull on Sherlock | read the message; change the request, not the guard |
| 4 | SSH transport or master check unavailable | Local permission denial: follow Setup check 5. `auth_required`: ask the user to run the hint (`ssh sherlock-plain`, or `ssh -fN sherlock-dtn`), then retry once. `unavailable` with a `~/.ssh/config` hint: the client config needs fixing; logging in again does not help. Other `unavailable`: run `shk doctor`, retry once after about a minute, then stop and tell the user. `timeout`: follow its hint |
| 5 | outcome unknown after a dispatched submit, cancel, release, requeue or update: `sbatch` ran without printing a strict job id, `scancel` exited nonzero, `scontrol` exited nonzero in `release` or `requeue`, `scontrol update` was dispatched and the re-read failed or did not show the requested value on every record, or the reply was lost. `detail` carries the evidence, such as `sbatch exit RC` or `scontrol update exit RC` and Slurm's text | run the `shk status` command in the reply's `next`, not before the time it names (at least 60 s); never resubmit or repeat a mutation blind |
| 6 | status ok, but the newest job of a name has an anomaly | stop and report it to the user |

## Configuration

`shk` reads `[tool.sherlock-kit]` from `pyproject.toml` (or top-level keys in `sherlock-kit.toml`) in the nearest directory at or above the working directory that has one; from elsewhere pass `--project-dir DIR`. Keys: `project` (required to submit), `remote_root` (absolute Sherlock path, required to submit and, without `--anywhere`, to push), optional `control_host`, `data_host`, timeouts and `[tool.sherlock-kit.validators]`. Unknown keys are errors. Never put secrets there. The configuration describes the project independently of which executable was selected. Prefer the `pyproject.toml` table when the project has one: in one directory it wins over `sherlock-kit.toml`.

## Exec

`shk exec` runs one command on Sherlock: from a workstation over the master on a login node, and locally on a login node or inside a job. From a workstation, reads, checks of seconds and small pure-Python installs go through it, never raw ssh. It checks nothing in the command: Short work and the rules decide what may run on a login node. It prints no JSON: stdin, stdout and stderr pass through unchanged, and over ssh Sherlock's banner arrives on stderr; never filter it.

```sh
shk exec <<'EOF'
sh_part
tail -n 80 "$SCRATCH/demo/runs/NAME/slurm-123.out"
EOF
shk exec -- cat /etc/agents/AGENTS.md /etc/agents/slurm.md
```

- Script form (no command): a login `bash -l -s` reads the script from stdin, so `module`, `ml`, `sh_part`, `$SCRATCH` and `$GROUP_HOME` work. A terminal on stdin is exit 2 before anything runs. A command in the script that reads stdin itself (`srun`, `ssh`) swallows the rest of the script, often with exit 0: give it `</dev/null`.
- Argv form (`-- CMD ARG...`): exactly that argv, with no remote expansion; stdin is forwarded too. The caller's local shell expands `$VAR` before shk sees it (on a workstation `$SCRATCH` is empty): use the script form for cluster variables and pipes.
- `--timeout DUR` bounds the call: default 120 s, forms `30s`, `90m`, `2h` or `H:MM:SS`. The remote command runs under GNU `timeout`; a local backstop ends the call if the remote side does not end, and then the remote side may still be running.
- Exit status: the remote command's; 124 (137 after the kill) when the timeout fired; 2 for a usage error; 255 when shk or ssh failed. A failure of shk's own leaves stdout empty and prints `shk: TOKEN: MESSAGE` (and `shk: hint: HINT`) on stderr: act on `auth_required` and `unavailable` as on exit 4 above. A remote command that itself exits 255 cannot be told apart from a transport failure.

## Short work

A check of seconds, an environment build, a compile, a CPU or GPU test of a few minutes or a project's test suite runs on the first rung that can hold it. Sherlock's numbered rules decide; nothing here widens them.

1. Workstation: CPU test suites, lint, `shk submit --dry-run`.
2. Login node, directly or through `shk exec`: reads, checks of seconds, small pure-Python installs; never compiling, Conda, CUDA or ML stacks.
3. One `dev` run: compiling, heavy installs, tests beyond seconds, a GPU smoke test.
4. A short batch job through `shk submit`: whatever exceeds `dev` (time, memory, the production GPU class).
5. The production job.

A `dev` run is one blocking `srun` through `shk exec` with the local script on stdin, so nothing is staged; the same line serves a workstation (over the master) and a login node (run locally), and `bash -l` gives the script `module`, `ml` and `sh_part`. Exec's `--timeout` must exceed `--time` plus a start allowance (the 120 s default would end a longer run), and the harness tool-call timeout must exceed exec's.

```sh
shk exec --timeout 15m -- srun --partition=dev --time=10 --cpus-per-task=2 --mem=4G bash -l -s < check.sh
```

- Request explicitly: `--time` in minutes close to the expected runtime (site rule 2), CPUs and memory, within `dev`'s limits (2 h at most, 1 h default; read them with `sh_part`): a request above a partition's limit can pend indefinitely. `--mem=4G` is `sh_dev`'s own default and fits both per-user caps that the site documents for `dev` ("4 cores + 2 GPUs/user" and "2 cores and 8 GB"). Never ask for a node on `dev` (`-w`, `--nodelist`): Sherlock ignores the flag there, and the run then fails without running its script.
- A GPU smoke test adds `--gpus=1`. The GPUs of `dev` are A30 MIG slices of 6 GB: they prove imports, CUDA visibility and a small forward pass, not memory fit or throughput on the production GPU, which take a short batch job on the target partition.
- One run per task: put every pending check of the task into the one script (site rule 10 asks to aggregate short tasks). Never a planned series of short runs, a retry loop or padding; one rerun after the cause of a failure is found is fine.
- One blocking, attended call: in the foreground, or as a background command that the harness tracks. Never `nohup`, a plain `&`, `tmux`, `screen` or `salloc --no-shell`. `sh_dev` takes no command and opens an interactive shell; a command given to `salloc` runs on the login node where `salloc` was invoked. Neither is the agent's path. A user may open `sh_dev` and run the agent inside it: that session is an allocation to use fully.
- Begin the script with `echo "job $SLURM_JOB_ID"`, so that N is known after a lost call: `srun` prints the job id (`srun: job N queued and waiting for resources` on stderr) only for a request that queues.
- When exec's timeout fires and `srun` exits on its signal (124), `srun` ends the job. A lost call (255, an interrupt, 137 after the kill) or a killed ssh client can leave the job and its `srun` client on the login node running until the script ends or the time limit. After any of these, wait 60 s and read the job once with `shk status --job-id N`; if it is still `live`, end it with `scancel N`, that exact id (`shk exec -- scancel N` from a workstation; `shk cancel` addresses only shk job names), and move work that does not fit a bounded call into a batch job. `--immediate=SECONDS` bounds the wait for an allocation; without it a request that cannot start pends and the call blocks.
- When `dev` cannot serve the work (more than 2 h, more than its per-user caps, the production GPU class, a call the session cannot hold), run a short batch job through `shk submit` (`--dry-run` first, then one bounded `shk wait`), aggregated to 10 useful minutes or more, for example the test suite with the first production-sized unit; never pad.
- Record the job id, node, exit status, versions and loaded modules, and timings; say whether a GPU result comes from a `dev` slice. A consuming project's own guide points at this section instead of restating where short work runs.

The observed `dev` runs and limits: `docs/validation/observed-slurm.md`, section "The dev partition".

## Submit

```sh
shk submit --task train-a --script job.sh --partition normal --cpus 4 --mem 16G --time 2h --dry-run
shk submit --task train-a --script job.sh --partition normal --cpus 4 --mem 16G --time 2h
```

- Always `--dry-run` first: it is offline and prints the job name, the sbatch argv and the frozen spec.
- The name is `shk.<project>.<task slug>.<hash>` from project, `--campaign` (default `default`) and `--task`, not from the partition. A second submit is refused (exit 3) while a job of that name is pending or running, even with `--resubmit`. A done or failed task is refused unless `--resubmit "<reason>"` names why it runs again; find the cause of a failure first. Deduplication reads only `squeue` and the last 30 days of `sacct`: older work submits again as new, without `--resubmit`, so check before rerunning it.
- Once `sbatch` has run, the reply is `submitted` (exit 0) or exit 5 `action: unknown`, never a refusal: `detail` holds `sbatch exit RC` and Slurm's text, and the staged files stay in `<run-dir>/.shk/`. A Slurm error message after dispatch does not prove that no job exists: run the `next` status command after 60 s. The attempt landed only if `current` or `history` shows a job id that the name did not have before the submit; a name whose submission never landed reads `stale` (it submits like `new`) or keeps the state of an earlier job and still needs `--resubmit`. For a definitive Slurm verdict without a job, use `--preflight` (it does not test `--prefer`).
- Partition, CPUs, memory and walltime are explicit. GPUs only with `--gpus N` on a partition that allows them; `--constraint` instead of excluding nodes. `--constraint`, `--prefer` and `--signal` go to sbatch unchanged; an empty one (an unset shell variable) is exit 1. Requeue only with `owners`, alone or in a set; the script of every job that can start on `owners` must checkpoint periodically. `dev` takes no batch jobs (exit 3): see Short work.
- `--partition` takes one partition, or compatible partitions as one comma-separated value: `--partition gpu,bioe,stat` lets Slurm start the job in whichever member can start it first. A repeated `--partition` flag is not a list: the last one wins. A set is compatible when every member is listed and takes batch jobs, none is borrowed, and, with `--gpus` above 0, every member allows GPUs. So `owners`, `gpu`, `bioe`, `stat` and `hns` combine, `normal`, `bigmem` and `service` combine too, and `btrippe` and `possu` stay alone. A set states that the job may run on any member, so it follows every member's rules and courtesy text wherever it starts. A set with `owners` is preemptible and requeues by default, so its script needs the same-command resume that `owners` needs even when the attempt starts on another member; a job that names `bioe`, `stat` or `hns`, alone or in a set, falls under their courtesy text. The rules' "Requeue only where `requeue=yes`" is read per submitted value: a set with a `requeue=yes` member is submitted requeueable and stays so on every member, `shk requeue --self` included. Only `submit` and `update` take a list (`resources` and `occupancy` take one name per flag); the spec keeps its members in `resources.partitions`. Try a list with `--preflight` first; that does not prove that a real submission is accepted or that every member is usable.
- `--preflight` (not with `--dry-run`) asks `sbatch --test-only`: no job, no provenance. A rejection is exit 3; a controller transport failure is exit 1 `malformed_read`: retry once after 60 s. The reply's `estimate` has `status` `parsed` (then `start`, `nodes` and `partition` are set), `absent` or `unparsed` (nothing is guessed); `start` is in the local time of the `sbatch` process (`start_zone` `sbatch-local`), `observed_at` in UTC. The estimate is advisory, not a reservation or a promise. For a partition list Slurm names the first partition, in its own priority order, that can run the job and estimates its start there: that is not the earliest start over the set. To compare partitions, run one preflight per partition, for a bounded set.
- `#SBATCH` lines may not set what shk owns, in any form sbatch accepts: account, exclude, GPUs or gres, TRES per task, memory or CPUs per GPU, memory per CPU, partition, array, dependency, begin, job name, hold, wait, and comment when `--submission-token` sets it; heterogeneous jobs are refused. The task count comes from `--tasks` (default 1), not from the script. The job runs in `--run-dir` (default `<remote_root>/runs/<name>`), whose `.shk/` keeps the script and spec as provenance.
- `--submission-token TOKEN` sets a public Slurm Comment, exported to the job as `$SHK_SUBMISSION_TOKEN`; `--hold` needs a token and sets a user hold for `shk release`.
- `--cpu-thread-budget [N]` (N defaults to 1 and is at most `--cpus`; or project `cpu_thread_budget = N`) launches sbatch under `env` with the OpenMP, MKL, OpenBLAS, BLIS, vecLib and NumExpr thread variables set to N, container prefixes included. These are launch defaults, not an OS-thread limit: for more threads raise N, since `OMP_THREAD_LIMIT` caps a script that sets only `OMP_NUM_THREADS`. A submission made inside a budgeted job inherits that job's thread variables through `--export=ALL`, unrecorded in its own argv and spec, so give it its own `--cpu-thread-budget N`. A controller that checks the argv must accept the `env` prefix. Details: `docs/cpu-threads.md`.
- Chain stages with `--after-ok JOBID` (repeatable; several ids separated by spaces, never commas) instead of polling. List only predecessors that are still `live`: minutes after a job ends Slurm forgets it and refuses the submit (`Job dependency problem`, exit 5) even if it succeeded, so leave out one that is `done`. Bounded deterministic compute controllers inside a Slurm allocation may call `shk --executor local` for authorized later compute stages, without a workstation; never schedule future agent/LLM sessions.

## GPU and partition preferences

These owner defaults guide agents; they do not inject CLI/TOML defaults or change site restrictions. Explicit task requirements and site policy take precedence. Discover actual features with `sh_node_feat` and partition limits with `sh_part` in a login shell. Prioritize the earliest start, and choose by expected time to completion, including queueing, startup, computation and recovery, not peak GPU speed alone. Before GPU submission, compare viable CPU and host RAM requests with one fresh `shk resources --partition P --summary --by sku --shape name:cpus=N,mem=SIZE,gpus=1` snapshot. Compare slots for eligible GPU features only. All requested GPUs, CPUs and scheduler memory must fit on the same node. Set CPUs to the useful thread count and host RAM to measured peak use plus headroom. A shape that fits more nodes can shorten the wait. Keep only the memory, kernel and dtype requirements that have real evidence, and the site rules.

Start with a broad compatible OR constraint. The discovered production candidates include:

```text
GPU_SKU:A100_PCIE|GPU_SKU:A100_SXM4|GPU_SKU:A40|GPU_SKU:H100_SXM5|GPU_SKU:H200_SXM5|GPU_SKU:L40S|GPU_SKU:RTX_3090|GPU_SKU:TITAN_V|GPU_SKU:V100_PCIE|GPU_SKU:V100S_PCIE|GPU_SKU:V100_SXM2
```

Pass the compatible subset as `--constraint 'GPU_SKU:...|GPU_SKU:...'`, with explicit partition, GPU count, CPUs, memory and walltime. This is a starting set, not a permanent allowlist: include newly discovered compatible GPUs. Avoid RTX_2080Ti and Pascal-era P100/P40/TITAN_Xp by default. TITAN_V has only 12 GB and RTX_3090 24 GB; narrow by actual memory, CUDA architecture, kernels and dtype requirements, with a concrete reason. Small MIG slices must fit the task and their partition's rules; the 6 GB A30 slice in interactive dev is not a production batch fallback.

Use `shk submit --prefer` for a soft preference over the compatible, discovered
L40, A and H families and future B or newer families. They form one preferred
tier; OR order does not rank those families. The tier is purely a
compute-capability ordering, so it applies across projects. `--prefer` is soft
only in the queue: Slurm tries it first, then the fallback `--constraint`. At
submission it is a requirement: when no node of the listed partitions has a
preferred feature and can hold the request, `sbatch` rejects the job
(`Requested node configuration is not available`, exit 5), even after a passed
`--preflight`, which tests only `--constraint`. A held job is accepted and, once
released, pends with `BadConstraints`, as does a pending job changed with
`shk update`. Check the models with
`shk resources --partition P --summary --by sku`, then widen or drop
`--prefer`. With the candidate inventory above, the preferred expression is:

```text
GPU_SKU:A100_PCIE|GPU_SKU:A100_SXM4|GPU_SKU:A40|GPU_SKU:H100_SXM5|GPU_SKU:H200_SXM5|GPU_SKU:L40S
```

Keep the broader compatible set in `--constraint` so other acceptable GPUs can
run when the preferred set is unavailable. Slurm tries `--prefer` independently
before `--constraint`, not as their intersection: the preferred set must be a
subset of the allowed hardware and both expressions must include every hard
memory, architecture or other feature requirement. Adapt both lists to the task;
add a future SKU only after discovery, never by guessing a feature or using a
family wildcard. This does not reserve GPUs, promise a start time or justify
waiting indefinitely for a preferred card. See the
[Slurm sbatch reference](https://slurm.schedmd.com/sbatch.html#OPT_prefer).

GPU models are scientifically equivalent: they may be mixed, and a job may get another model after a requeue. The model alone is no reason for new controls, cohorts, reruns or per-model qualification. Default scientific comparisons may combine compatible GPU models; record actual hardware as provenance without adding controls, cohorts or reruns solely for the SKU. This does not promise bitwise equality or certify software compatibility. Keep effective inputs, model/checkpoint, seeds, numerical settings and environment protocol fixed. Validate a real compatibility uncertainty when needed, without requiring every model/SKU combination before independent ready work progresses.

Consider authorized department partitions (bioe/stat/hns), resumable owners and public gpu using measured throughput and queue/resource evidence. A compatible set such as `--partition owners,gpu` or `--partition gpu,bioe,stat` lets Slurm start the job in whichever member can start it first (see Submit); the borrowed partitions stay alone. The members of a pending set are tried department partitions first, then gpu, then owners. A record waiting in `bioe`, `stat` or `hns` can preempt `owners` jobs on that department's nodes, your own included. A requeued job keeps its whole list and can start on another member and another GPU model. The priority tiers, MaxTime and GPU counts of these partitions as read are in `docs/validation/observed-slurm.md`, section "Partition tiers and preemption".

The kit sets no number for `owners,gpu`; Slurm does: every pending task of a set that lists `gpu` counts against the submit limits of the gpu partition QOS, per user and per account, until it starts. Sherlock's values are not verified; a 101-element preflight there hit the per-user submit limit on `owners,gpu` and passed on `owners` alone. Before a real submit of a set that lists `gpu`, run the same request with the real `--array` under `--preflight`, and send work beyond what gpu admits to `owners` alone.

A set that names `bioe`, `stat` or `hns` is sized for the department partition, not for `owners`. Read `shk occupancy --partition bioe --partition stat --partition hns` first (see Occupancy below). Bound what you can run there from your own live submissions that name the partition: the sum of min(tasks, `%M`) times GPUs per task. Raising a throttle with `shk update --throttle`, releasing a held job that names `bioe`, `stat` or `hns`, or moving a job onto them with `shk update --partition` is the same decision as a submission. Submit the rest to `owners,gpu` or `owners` as different work units, never the same unit twice. `shk resources --summary` and the `--preflight` estimate help judge where work can start, within the limits that Controller evidence and Submit state: a snapshot and an advisory estimate, neither a reservation. Borrowed btrippe/possu follow the Occupancy section below unchanged.

Before owners, alone or in a set, prove same-command idempotent recovery with durable checkpoints, complete-output verification and a log of interrupted attempts. Slurm requeue restarts a script; it does not restore application state: resume unfinished work from verified durable state. Use checkpoint advancement or newly verified units to detect repeated stalls. Apply a cutoff to `SLURM_RESTART_COUNT` only if an explicit budget covers scheduler preemptions. Do not depend on a usable preemption signal window.

## Parallel GPU campaigns

These are project-controller responsibilities; Kit keeps no campaign ledger and does not certify scientific results. Use one coordinator; hold its durable lock only for short state/intent transactions, not while waiting for workers or agents. Persist leases and PID plus process start identities, and verify unresolved launch outcomes before replacement dispatch; a stale heartbeat alone does not prove a worker stopped. The worked guide is `docs/campaign-throughput.md`.

- Freeze inputs, sources/checkpoints, numerical settings, seeds and complete per-unit budgets. Track every planned unit in preparing, ready, queued, running, unknown-held, blocked, accepted or failed states, with a unique owner, epoch, blocker and next action. Keep failed or unavailable lanes in the denominator; separate accepted outputs from all-attempt outputs.
- Run ordinary CPU preparation, feature checks and recovery tests locally in parallel. Stage required assets before dispatch. Keep mandatory allocation/environment/provenance checks in jobs. On Sherlock, installs, builds and tests run where Short work places them; never production work on `dev`. A general CPU test suite need not occupy each GPU job's startup path.
- Define admission lanes by model/source/runtime, required features, numerical settings and actual compatible hardware. Record an authorized target of unique live remote bundles and local workers, separate from hard campaign/pilot caps; the pilot cap limits only unadmitted pilots, not admitted production jobs. Reserve one first-pilot slot per unadmitted lane. Pending, held, running, unknown and auto-requeue-pending jobs retain reservations; renamed bundles or changed fingerprints do not bypass caps. Diagnose repeated technical failures or interruptions without durable progress. Honor explicit attempt and cost limits.
- Queue CPU-ready independent first pilots as they become ready, without waiting for another lane's pilot or all CPU preparation to finish. Block only lanes sharing the failed dependency. Do not prevalidate every model/GPU combination; add hardware admission when ready work needs it.
- Before scaling a lane, validate a complete production-sized unit through the real launcher/container, actual worker, native model, output checks and verified export/ingestion. Record resolved settings, source/checkpoint, actual GPU feature, full output count/hashes, walltime and peak memory. Connection, preflight, imports and allocation proof are not model runtime acceptance. A passed pilot admits its configuration over the compatible OR set already narrowed by hard requirements; validate a member separately only for a concrete open uncertainty there (less memory headroom than the pilot's GPU, or kernel, dtype or CUDA-architecture support actually in doubt for that member; a different SKU or architecture alone is no such doubt), since a pass on one GPU does not prove headroom on a smaller one.
- Use `--after-ok` as an admission gate only when predecessor success includes the required validation; an entire bundle dependency waits for its last unit. A project can gate continuation inside its bundle or release a verified held successor, within the existing release rules. Bundle sequential units to amortize queue waits and setup; recovery units need not be individual scheduler jobs. Prefer longer useful, resumable allocations when repeated queueing dominates. Do not fragment every sample into a job or inherit a two-hour cap from examples; respect actual partition/courtesy limits and measured runtime.
- Between decision points spend no turn: one background wait over every live name is the only watcher, and its end is the next decision point. A preemption or requeue is none: Slurm requeues the job and its script resumes (Wait below, production runs). At bounded decision points, follow Status and Wait below, batch due reads at least 60 seconds apart, resolve unknown outcomes from Slurm evidence first and collect immutable completed-unit exports promptly. Fill idle compatible local capacity with independently owned ready work and refill admitted remote lanes toward the authorized live-bundle target. Below target, report ready-but-unsubmitted count, age and reason; queued reservations are not running GPUs. Periodically inspect batched status/resources evidence, measured runtime and frozen requests at bounded decision points (at least 60 seconds apart) before a queue/resource-based rebalance; free-looking resources are not a start-time guarantee. A pending job moves to a partition or set that `shk update --partition` accepts (its rule is in Controller evidence below), without a cancel and resubmit. Preserve scientific budgets.
- Transfer ownership only after complete terminal/nonrestartable evidence or a durable project revocation ACK that stops old claims/writes and survives requeue. A cancellation ACK alone is insufficient. Publish the new epoch before dispatch; reject stale claims and accepted-result writes. Pending jobs and unresolved dependencies still own their units.
- Resume the same bundle command. For fixed-size seed units, skip only complete verified outputs; rerun an interrupted unit with the same seed and full budget in a new attempt, without merging partial samples. Complete low-quality predictions are not technical failures to retry for a better score.
- Give delegated work a writer, deliverable and explicit wake-up action; a message to an idle agent may not start it. Report actual running/queued/ready/blocked counts and their full denominator. Separate coordination delay from scheduler wait, and native walltime from allocation GPU-seconds; neither proves measured GPU utilization. Do not schedule future agent/LLM sessions in Slurm.

## Arrays

For many independent tasks submit one array: `--array N[%M]` runs N tasks (2 to 1000), optionally at most M at a time (`shk update --throttle M` changes M later, in any state); each task reads `$SLURM_ARRAY_TASK_ID` (0 to N-1) and logs to `slurm-%A_%a.*`. Size tasks to at least 10 minutes of real work, ideally 30; never pad with `sleep`. `--resubmit` submits all N elements again in the same run directory, and one index cannot be submitted alone: let the script exit 0 at once when that element's own verified output is complete, so that the rerun computes only what is missing.

## Status

```sh
shk status --task train-a
shk status --all
```

- At least 60 s between checks; respect `next_check_after` in every submit, status, wait, cancel, occupancy and resources reply. Read the local UTC clock before the next check instead of estimating elapsed time. One `shk status --all` (or several `--task` in one call) instead of a loop per task. Read status by hand only when needed (a wait exited, the user asks, an exit 5 `next` is due) and otherwise rarely, ideally 10 minutes or more apart. Never `watch` or loop `shk status`: to be woken when jobs end, run one `shk wait` (see Wait below).
- `--since DAYS` sets the `sacct` window, 1 to 31 days (default 30, 7 with `--all`). `--campaign` and `--run-dir` go only with `--task`; with several `--task`, give `--campaign` once for all of them or once per `--task`.
- States: `new` (no job), `live` (pending, running or completing; throttle-held array tasks count as pending), `done` (all tasks completed), `failed` (finished, at least one task not completed), `stale` (provenance files but no Slurm rows in the window; treated as `new`). Without a spec file (`--all`, `--name`, `--job-id`) an array whose seen tasks are not exactly 0..max has null task counts, and `done`/`failed` describe only the seen tasks.
- `current` describes the newest job of the name (tasks, exit codes, restarts, cost); older jobs are in `history`. An anomaly such as `unexpected_preemption` (a PREEMPTED attempt on a non-preemptible partition, or on a list of only such) or `duplicate_live` gives exit 6: stop and report. A NODE_FAIL or REQUEUED attempt, or a restart whose earlier attempt is not visible, is no anomaly; restarts show in `max_restart`, `tasks.by_state` and `tasks.incomplete_history`.
- `current.partition` is Slurm's text of the job's first row: for a job submitted with a partition list, the list while pending and the run partition once started; for an array or a requeued job, one row's text that says nothing about the other tasks or attempts. For a set, `status --task` adds `current.ran_on`, the sorted partitions in which a task or attempt started (`[]` before a start); `status --details` gives each row's partition.

## Wait

```sh
shk wait --task train-a --timeout 12h
shk wait --task train-a --task train-b --timeout 24h --interval 10m --max-pending 6h
shk wait --task sweep --timeout 24h --wake-on task-failed
shk wait --task pilot --timeout 6h --wake-on requeue --wake-on start
```

`shk wait` watches jobs so that an agent spends no turns on queued work: after a submit, either end the turn and check when the user asks, or run one bounded wait and act on its outcome. It is read-only: it dispatches no mutation and writes nothing, locally or on Sherlock.

Production runs (many jobs or arrays queued at once): leave preemption and requeue to Slurm. A requeueable job (`owners`, alone or in a set) that is preempted returns to the queue by itself and its script resumes from its checkpoint: spend no turn on it, read no status for it, and do not cancel, resubmit or move it. Queue all ready work first, then run one wait over every name, without `--wake-on requeue` or `--wake-on start`, and act only on what Slurm cannot settle: `failed` (a time limit, an error, out of memory), `anomaly`, with `--max-pending` a job that does not start or is held, and the final `settled`. Arm `task-failed` for an array only to stop a failure that the elements still to run would repeat. Restarts are not lost: every reply shows `current.max_restart` and REQUEUE_HOLD in `current.tasks.by_state`, so judge a stall (restarts without checkpoint progress) at the next wake, or have the script exit nonzero when it restarts without progress, which makes the stall a failure. Arm `requeue` only for a pilot that proves the resume, or for a job whose restarts you were asked to watch.

- Selection is that of `shk status` (`--task` or `--name`, both repeatable, or `--all`), without `--job-id` or `--details`. DUR takes the forms of `submit --time`: `2h`, `90m` or `H:MM:SS`, with no seconds form such as `30s`; any other form or an out-of-range value is exit 1 `spec_invalid`. `--timeout DUR` is required, from 1 minute to 168 hours. `--interval DUR` (default 5m, at least 1m) is the delay between reads; while no selected name runs or changes it doubles, up to the larger of 30 minutes and `--interval`. `--max-pending DUR` (at least 1m) is off unless given. The first read comes 60 s after the start, so a wait may start right after any shk reply.
- `--wake-on EVENT` (one event per flag, repeatable) also ends the wait with `changed` when a name's current job, the same job as at the read before, shows `start` (a running task where none ran), `task-failed` (more failed tasks while others run or pend; CANCELLED counts) or `requeue` (a higher `max_restart` or a new REQUEUE_HOLD; for an array, a restart count that no task had). A requeue shows once accounting lists the new attempt, about 2 minutes after the requeue. Arm only what you will act on: each wake costs a turn.
- Nothing is printed until the end: the last read's status payload plus `wait` with `outcome`, `names` (the names that decided it), `reads`, `started_at`, `timeout_at` and, with `--wake-on`, `events` at every outcome (`{"shk.demo.sweep.0123456789": ["task-failed"]}`, `{}` when none). A read that fails ends the wait with that error reply and exit code; it does not retry.

After every read the first matching outcome decides:

| `wait.outcome` | Exit | Meaning | Do |
|---|---|---|---|
| `anomaly` | 6 | the current job of a name in `wait.names` has an anomaly | stop and report it to the user |
| `failed` | 0 | a listed name is `failed`, at any read, the first included (with `--all`: one that this wait saw `live`); other names may still be live | a name in `wait.names` whose entry is missing or not `failed` had its pending job cancelled before it could start: do not pull it. Otherwise diagnose first (`shk status --task T --details` from the reply's `next_check_after` on, the Slurm logs in the run directory); resubmit with `--resubmit "reason"` only once a cause is found. A job submitted with `--after-ok` on the failed job never runs, not even after the resubmission, which has a new job id: cancel it and submit it again with `--after-ok NEWID` and `--resubmit`. Then wait again for the rest |
| `settled` | 0 | no selected name is `live` | check that every name is `done` (a `new` name settles too, and with `--all` one that failed before the first read), then pull its outputs |
| `max_pending` | 0 | with `--max-pending`, a live name's current job was pending, with no running task, at every read for at least that long | consider `shk resources --partition P --summary` and `shk update` (a partition or set it accepts, constraint or prefer, a shorter walltime), or another wait |
| `changed` | 0 | with `--wake-on`, the names in `wait.names` had the events in `wait.events`, and none of the rows above applies | `start`: the job runs; look at its early logs if useful. `task-failed`: diagnose those tasks as for `failed` while the rest keep running, and decide with the user whether to cancel what cannot succeed. `requeue`: check that the restart resumes from its checkpoint (repeated requeues without progress are a stall), and report a REQUEUE_HOLD. Arm `start` for the restart only when `current.tasks.running` is 0; above 0 the job already runs again (check its log now) or other array elements run (check at a later reply). Then wait again (below) |
| `timeout` | 0 | none of the above before `--timeout` | run another wait, or end the turn and report the state |
| (error) | 1, 4, ... | the read failed | act as the exit code table says |

- With `--task` or `--name`, a listed name that is already `failed` ends the wait at its first read: list only the names you still wait for. With `--all`, an older failure, or one before the first read, gives no `failed`.
- A held job stays `live`: without `--max-pending` the wait runs until its timeout, and `--wake-on requeue` does not wake for a hold that already exists.
- With `--wake-on`, act on `wait.events` after every outcome, besides the outcome's own action. Events compare consecutive reads of one wait, so a change before its first read (within its first minute, or between two waits) wakes no one: compare each reply with the one you last acted on (`current.tasks.running`, `current.tasks.failed`, `current.max_restart`, REQUEUE_HOLD in `current.tasks.by_state`).
- After a wake, wait again over the names you still wait for, by repeated `--task` (or `--name` with the reply's names), never `--all`, and arm only the events you will still act on: drop `task-failed` once you let a failing array finish (it still ends `failed`); after reporting a hold, keep that name only with `--max-pending`, or leave it out until the user decides. Pass the same `--max-pending` each time, never what is left of it: each wait counts it from its own first read, so a name kept after `max_pending` is reported again one bound later. It can end a wait only when `--timeout` is at least a minute longer; with shorter waits judge the pending time from the replies' `queried_at`.

Run it from an agent so that it costs no turns and still ends by itself:

- Run it as a background command that the harness itself tracks and whose exit it reports, and do nothing for it until then (Claude Code: Bash with `run_in_background`; do not read its output file while it runs). A shell `&` is not one: nothing reports its exit, and it can outlive the session. Where the harness reports no such exit (in Codex, for example, nothing wakes you when a background command ends), either run the wait in the foreground with a `--timeout` safely within the tool-call limit, leaving room for one read, or end the turn and check when the user asks; never start it with `&` and never poll its output.
- Run at most one wait at a time, over every name to watch (repeat `--task`, or `--all`). After a further submit, let the running wait end, or stop it (it is read-only) and start one wait over all names, by repeated `--task`: a restarted `--all` wait does not report a name that failed in between, so after one, check every name's state.
- Never detach a wait so that it outlives the session (`nohup`, a plain `&`, `setsid`, `disown`, a `tmux` or `screen` session left running, cron), never use it to restart or re-prompt an agent, and never schedule a later agent session. On a Sherlock login node run it only in the attended session; inside an allocation a bounded deterministic controller may run `shk --executor local wait`.
- Between stages prefer `--after-ok` dependencies to waiting.

## Inspecting a running job

Site rule 5 allows it: "To reach a compute node, `ssh` to it from a login node while you have a job running there." Use it for what the logs in the run directory and `shk status` cannot show: GPU load and memory, a process that hangs, files in the node-local job directory. NODE is the `nodes` field of the job's record under `details.queue` (or `details.accounting`) in `shk status --task T --details` (for a multi-node job a host list expression: NODE is then one host it names); never try a node that the record does not name. The same line serves a workstation and a login node, and returns the script's exit status:

```sh
shk exec -- ssh -oBatchMode=yes -oConnectTimeout=20 NODE bash -s < look.sh
```

- One bounded call per look, with every check in the one script and a tool-call timeout: `nvidia-smi`, `ps -u "$(id -u)" -o pid,etime,pcpu,rss,args`, a stack dump of your own process, `ls` or `tail` in the node-local job directory. Never `watch`, a loop, a session left open, `tmux` or `screen` (site rules 1 and 10). Look again only when something needs it, never on a schedule.
- Begin `look.sh` with `echo "job $SLURM_JOB_ID"` and compare the id with the job you meant (for an array element, with the `job_id_raw` of its record): on a node that runs several of your jobs the session joins one of them (by Slurm's default the newest). When the id differs, the look saw that job's GPUs and limits, not those of the job you meant.
- Light work only: the session runs inside the job's allocation and counts toward its limits, so a memory-heavy command there can end the job; work belongs in the job script. Inspect only your own processes and never kill one there (site rule 6): end a job with `shk cancel`.
- The session is a non-login shell without a tty. `SLURM_JOB_ID` is its only `SLURM_` variable; `module`, `ml`, `$SCRATCH`, `$GROUP_HOME`, `$L_SCRATCH_JOB` and `TMPDIR` are unset. `bash -l` there adds `module` and `$SCRATCH`, not `$L_SCRATCH_JOB`: have the job script print `$L_SCRATCH_JOB` and address that directory by its path.
- The session ends with the job, and the call then returns 255 with `Connection to NODE closed by remote host.`: after a 255 during a look, read `shk status` once, at the usual cadence, before anything else.

The observed session facts and what is not observed: `docs/validation/observed-slurm.md`, section "A node with a running job".

## Controller evidence and exact mutations

The full contracts are in `docs/cli.md` and, for `allocation`, `docs/allocation.md`.

- `shk resources --partition owners` (repeatable partition) reads per node the state, features and configured minus allocated CPUs, memory and GPUs: a snapshot, not a reservation. Count free capacity only on nodes with `schedulable: true` (null is unknown); missing facts are null with `complete: false`, and OS FreeMem never substitutes. A failed read is exit 1 `malformed_read`: retry once after 60 s. Large partitions (`owners`) return megabytes of JSON: filter it rather than reading it whole.
- `shk resources --partition gpu --partition bioe --summary [--by sku] [--by class] [--shape NAME:cpus=N,mem=SIZE[,gpus=N] ...]` prints `summary` in place of `nodes`: per requested partition (`summary.partitions`) and once over all nodes (`summary.union`) the `configured`, `allocated` and `free` CPUs, memory and GPUs, the node counts and, per shape, `slots`, how many whole requests fit, each on one node. `--by sku` and `--by class` add entries keyed by a node's exact `GPU_SKU:` or `CLASS:` values. Beside a nonzero `unknown_nodes` the numbers are lower bounds, and null is unknown, never 0. A node in several requested partitions is in each group: never add groups or breakdowns together. It reserves nothing, predicts no start and ranks nothing.
- `shk status --job-id ID --details` (repeatable ID, mutually exclusive selector) reads current UID legacy or shk jobs and keeps the raw queue, accounting and `scontrol` records under `details`. A failed `squeue` or `sacct` read is exit 1 `malformed_read`. A cost is final only when `details.missing_job_ids` is empty and the entry's `cost.final` is true. The token (Comment) is visible only while the job is in the controller: Sherlock keeps no Comment in accounting. Incomplete evidence or missing IDs is explicit; do not treat it as permission to resubmit.
- `shk release --job-id ID --expect-name NAME --expect-token TOKEN` releases only a verified exact current-UID job held by `submit --hold --submission-token TOKEN`; both expectations are required. On a borrowed partition a release needs the same occupancy check, budget and window as a submission (see Occupancy below).
- `shk requeue --self --expect-name NAME [--expect-token TOKEN]` runs only with the local executor inside the allocation, for a RUNNING job of the current UID and name on a listed, non-borrowed partition with Requeue=1, which `submit` sets by default only for a `requeue=yes` partition (`owners`), alone or in a set. An array element is requeued as `ARRAYJOBID_TASKID`, never the whole array. Lost mutation replies remain unknown (exit 5); never retry blind. Checkpoint durability and maximum retries belong to the project controller.
- `shk update --job-id N --expect-name NAME [--expect-token TOKEN] (--time DUR | --partition P[,P...] | --throttle M | [--constraint X] [--prefer X])` changes one field group per call of a verified exact current-UID job, or of a whole array by its ArrayJobId (never an element `N_TASK`):
  - `--time`, `--partition` and the features group change only a job whose every record is PENDING. `--time` only decreases the limit, never below TimeMin.
  - `--partition` takes a listed, non-borrowed partition or set of batch partitions as in Submit whose requeue default, on when a member allows requeue, equals the job's Requeue flag, whose members all allow GPUs when the job requests them and whose MaxTime is at least the job's TimeLimit: a requeueable job moves only to `owners` or a set with `owners`, any other job only to a target without it. A borrowed target is refused (see Occupancy below).
  - `--constraint` and `--prefer` go in one call (Slurm tries Prefer instead of Features, not in addition to it, so both must carry every hard requirement) and cannot clear a value. Slurm accepts a feature that no node of the job's partitions has, and the job then never starts: check the features that `shk resources --partition P` reports first.
  - `--throttle M` (1 to 1000) needs an array's ArrayJobId and works in any state.
  - When every record already shows the requested value the reply is `action: unchanged` (exit 0). Otherwise shk dispatches one `scontrol update` and takes the outcome from one re-read of every record: `updated` (exit 0), else exit 5 `unknown` with a `next` of `shk status --job-id N --details`; never retry blind. The reply carries `field`, `requested`, the `before` and `after` records and `slurm_messages`. The job keeps its job id, dependencies, begin time and hold, and the frozen spec keeps the submitted request. A partition move can lower the job's age priority for a while.
  - Anything else, such as CPUs, memory, GPUs, array size, script, dependencies, the requeue flag, clearing a constraint, or a running job's walltime, partition or features, needs `shk cancel` and a new `shk submit --resubmit "reason"`.
- `shk --executor local allocation --pid PID --job-id ID [--step-id N]` inside a job (ID `$SLURM_JOB_ID`, or `ARRAYJOBID_TASKID` for an array element) proves that a worker PID of the current UID belongs to that job (and numeric step) on this host and reports the actually allocated CPUs, GPUs and nodes; ambiguous or contradictory evidence fails (exit 1). `malformed_read` and exit 4 `timeout` say nothing about the PID: repeat the command once after 60 s before giving up the allocation. Use it instead of parsing `scontrol` or trusting environment variables. Its `gpu_sku_candidates` gives per node the `GPU_SKU:` feature `candidates` and an `ambiguous` flag: node labels, candidates for the GPU model, never the device allocated to the job and no substitute for the job's own device UUID record.
- A deterministic controller must keep all actions bounded and authorized, batch status reads at least 60 s apart and stay within its allocation. It must not invoke an LLM or schedule a later agent session.

## Data

```sh
shk push data/inputs /scratch/users/USER/project/inputs
mkdir -p results
shk pull /scratch/users/USER/project/runs/NAME/out results/NAME --validate bundle
```

- `shk push LOCAL REMOTE` copies into REMOTE (absolute, under `remote_root` unless `--anywhere`; its parent must exist) and never deletes. Pushed files keep their local modification times, so a re-push skips unchanged files. Create a missing parent first: `shk exec -- mkdir -p /scratch/users/USER/project`. Symlinks are sent as links, not as the files they point to: replace a link that leaves LOCAL with the file first. A failed or timed-out push can leave a truncated file under its final name, even over a complete older copy: rerun it to exit 0 before any job reads REMOTE.
- `shk pull REMOTE LOCAL` is payload-only. It needs `REMOTE/SHA256SUMS` and an existing parent of LOCAL, copies exactly the regular files that `SHA256SUMS` lists into a private stage beside LOCAL, verifies every hash, runs the validator named by `--validate`, then renames the stage onto LOCAL and writes a receipt. `SHA256SUMS` itself is not promoted, and an empty remote directory is not created. An existing LOCAL is kept unless `--replace`; a rerun resumes the stage. `already_present` means the receipt beside LOCAL names this manifest: LOCAL is not verified again. The replies state the contract as their last key, `payload_contract`. An error while REMOTE is enumerated is exit 1 `remote_failed`, and nothing is promoted.
- The validator is the project's argv from `[tool.sherlock-kit.validators]`; it runs from the project root with the stage directory as its last argument, exit 0 passes. It must treat the stage as read-only (whatever it writes is promoted with the data) and must not require or create an empty directory.
- The job writes the manifest as its last step: `shk manifest DIR` when shk is available there, else `(cd DIR && find . -name '.shk*' -prune -o -type f ! -name SHA256SUMS -printf '%P\0' | sort -z | xargs -0r sha256sum --) > DIR/SHA256SUMS`. DIR is the job's output directory (for example `out/` under the run directory), never the run directory itself, which holds `.shk/` and the Slurm logs still being written. The elements of an array share the run directory: each writes only its own files, for example under `out/$SLURM_ARRAY_TASK_ID/`, and the manifest of the shared `out/` is written once, after the whole array has ended; a `SHA256SUMS` below DIR's top is neither listed nor pulled. A `--resubmit` runs in the same run directory, and the manifest lists every file under DIR, leftovers of the earlier attempt included: when the rerun must not build on that attempt, submit it with a new `--run-dir`.
- Never touch or rewrite scratch files to keep them from the 90-day purge; copy what must last to `$GROUP_HOME`, Oak or the workstation.

## Occupancy and borrowed partitions

- `shk occupancy --partition btrippe` shows who uses a partition now. Run it before every submission to a borrowed partition (`borrowed=yes` in the rules' partition profiles), read the courtesy text, then submit with `--courtesy-ack`. The submit reply repeats the occupancy and courtesy text and always adds `request` (`tasks`, `throttle`, `minutes`) and `warnings`; advisories appear in `warnings` when others are running there and you already have 2 jobs there, ask for more than 2 h or ask for more than 2 tasks. They refuse nothing and do not say whether the request is within any budget: read them against the courtesy text.
- Releasing a job held on a borrowed partition counts as submitting it: `shk release` checks neither occupancy nor the clock, so run `shk occupancy` first and release only within the budget and window that a submission would need.
- `shk update` refuses a borrowed `--partition` target (exit 3) and a `--throttle` raise on a borrowed partition; lowering the throttle is allowed (any value lowers an array without one). Instead, cancel, run `shk occupancy`, then submit again with `--resubmit` and `--courtesy-ack`.
- `btrippe`: about 2 jobs x 2 h while others are active; more (for example 4 jobs x 6 h) only when the partition is idle, typically 00:00-07:00. It has no blanket daytime prohibition. `possu`: submit or release only between 00:00 and 07:00 Pacific, a few short jobs. Unlisted partitions are refused; scheduler visibility is never authorization.
- `bioe`, `stat` and `hns` are not borrowed: no `--courtesy-ack`, and shk counts, warns of and refuses nothing for their terms. Before a submission, a release or a throttle raise that names any of them, read all three in one call, `shk occupancy --partition bioe --partition stat --partition hns`: the courtesy text of stat and hns in the reply refers to bioe's. Your own `running_gpus` per partition (`partitions.P.users`, under the reply's `user`) is what the department loses; `pending_jobs` counts records, so a pending array is one record and a pending set job appears in every partition it lists. Size the request by the department terms in GPU and partition preferences above.

## Cancel

`shk cancel --task train-a` (or `--name NAME`) cancels only the live jobs of that one name, every live element of an array included, and reports their ids and `next_check_after`. `action: nothing_live` (exit 0) means that no job of that name was live and nothing was cancelled: check the name and `--campaign`. A nonzero `scancel` exit is outcome unknown (exit 5, `scancel exit RC` and Slurm's text in `detail`): read status as `next` says before cancelling again. Routine cancellation of exact verified own jobs in an authorized task may proceed; tell the user why (`shk cancel` records no reason). Ask for unclear ownership/scope, unrelated work, broad cancellation, or material irreversible loss of important progress/results. Keep current UID/name filters and unknown-outcome protection; never cancel all user jobs.

## On Sherlock

On a login node or inside an allocation `shk` uses the local executor (no ssh); `SHK_EXECUTOR=local` or `--executor local` forces it. `shk push` and `shk pull` are refused there (exit 3): the data is already on the cluster, and large internal copies run in a Slurm job. Follow `shk rules cluster`.

## Never

- Authenticate for the user, retry a login in a loop, or store passwords or MFA secrets.
- Run a command on a login host with raw ssh when `shk exec` does it.
- Run raw `sbatch`, `scancel` or `squeue` loops over ssh when `shk` covers the task, or `scancel -u $USER`.
- Poll with `watch` or a `shk status` loop, detach `shk wait` so that it outlives the session, or use a wait to re-prompt an agent.
- Kill a process on a compute node, or loop or keep open an `ssh` session to one.
- Change a job with raw `scontrol update`, over ssh or on Sherlock, instead of `shk update`.
- Resubmit after exit 5 or a failure without checking `shk status` and finding the cause.
- Wrap `shk` in an outer timeout shorter than its own (a submit can take about 3 minutes): if `shk` itself is killed, a mutation in flight is outcome unknown and a transfer may still be running.
- Submit GPU work while developing or testing sherlock-kit itself.
- Use a partition that is not listed, or a borrowed one without `shk occupancy` and `--courtesy-ack`.
- Extend scratch lifetime, scan other users' directories, or handle High Risk data.
- Use a development checkout of sherlock-kit instead of an installed `shk`.
