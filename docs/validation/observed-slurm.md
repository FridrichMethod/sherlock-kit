# Observed Sherlock and Slurm behavior

Facts seen live on Sherlock from one user's account, grouped by topic and,
where one exists, with the `shk` behavior that depends on it. They are
observations, not site guarantees; re-check a fact before building on it.
"Verified live with 0.N.0" means that a pre-release tree of 0.N.0 ran the
behavior on Sherlock; changes made between that tree and the release, and later
releases, have not been run live. 0.5.0 has two such trees: the 0.5.0
candidate and a later pre-release tree with fixes, the 0.5.0 fix tree. Sample
records that show job ids come from Slurm 25.11.8; the observations under
[job updates in place](#job-updates-in-place) and
[cancelling elements of a held array](#cancelling-elements-of-a-held-array)
come from Slurm 25.11.9. User
names, UIDs, private configuration, paths, specs, receipts and bundles are not
reproduced here;
`<token>`, `<uid>`, `<dbindex>` and `<name>` stand for the values seen.

## How the observations were made

- The runs with 0.1.0, 0.3.0, 0.4.0 and 0.5.0 were CPU only; the 0.2.0 runs
  used GPUs on `owners` and `btrippe`. With 0.4.0 and 0.5.0, `shk` ran from a
  workstation through the user's existing control and data masters and, with
  0.5.0, also inside array jobs on `owners` with the local executor.
- Workloads were synthetic (fuzzing the toolkit's own state resolver and its
  `squeue`/`sacct` row parser, fp16 matrix products with checkpoints), and no
  result here is a scientific result.
- Two 4-task arrays on `normal`, both submitted with `--array=0-3%2`, recur
  below: the 0.3.0 array ran 12-minute tasks, and the 0.4.0 array (1 CPU, 2 GB,
  20 minutes) ran the row-parser and name-resolution fuzzer for 690 CPU seconds
  per task.
- With the 0.5.0 candidate, a 2-task `--no-requeue` array on `owners`
  (48350361) was submitted held and released and ran `shk` inside its elements,
  and a single job (48350370) and a 2-task array (48350374) were submitted held
  and cancelled while held. With the 0.5.0 fix tree, a second 2-task array on
  `owners`, submitted with `--requeue` and a token, ran `shk` inside its
  elements.
- With 0.9.0, `shk update` ran from a workstation over the control master
  against a held 1-CPU job and a held 3-task array on `normal`, both cancelled
  while held; nothing ran.
- On 2026-11-25, two CPU-only runs on `dev`, 1 CPU and 1 GB each and
  authorized by the owner, ran raw `srun` from a workstation over the control
  master, with no `shk` command; [the dev partition](#the-dev-partition)
  records them with that day's read of the partition.
- On 2026-11-25, two `scontrol show partition` calls for `owners`, `gpu`,
  `bioe`, `stat` and `normal` and two `shk submit --preflight` will-run tests
  of partition sets with `owners`, authorized by the owner, ran from a
  workstation over the control master and created no job;
  [partition tiers and preemption](#partition-tiers-and-preemption) records
  them.
- On 2026-11-30, one ssh call that ran `sh_part`, `scontrol show partition`
  for `hns`, `bioe`, `stat`, `owners` and `gpu` and `sinfo -p hns`, and two
  CPU-only `shk submit --preflight` will-run tests, authorized by the owner,
  ran from a workstation over the control master and created no job;
  [partition tiers and preemption](#partition-tiers-and-preemption) records
  them.
- On 2026-11-27, one CPU-only run on `dev`, authorized by the owner, held
  1 CPU and 1 GB on one node for three minutes while two `ssh` calls from a
  workstation reached that node through a login node, over the control
  master; [a node with a running job](#a-node-with-a-running-job) records
  them.
- On 2026-11-28, authorized by the owner and CPU only, the released 0.13.0
  ran from a workstation over the control master: one batch job (1 CPU, 1 GB,
  `--time 12m`) went to the set `normal,owners` through `shk submit --hold`
  and `shk release`, after one `--preflight`, and three runs on `dev` (1 CPU
  and 1 GB each) followed the `srun` form, two of them on one node while one
  `ssh` call reached it.
  [A job submitted to a partition set](#a-job-submitted-to-a-partition-set),
  [the dev partition](#the-dev-partition) and
  [a node with a running job](#a-node-with-a-running-job) record them.
- On 2026-12-01, authorized by the owner, a tree after 0.13.0 ran
  `shk cancel --job-id` from a workstation over the control master against a
  6-element array (1 CPU and 1 GB each) on `normal` that stayed held until
  nothing of it was left, and the 0.14.0 candidate did so against two held
  4-element arrays, one submitted with `--after-corr` on the other; nothing
  ran. [Cancelling elements of a held array](#cancelling-elements-of-a-held-array)
  records both.
- A job pattern that worked: `#!/bin/bash -l`, no `#SBATCH` lines,
  `module load ...`, the toolkit wheel unzipped into `$L_SCRATCH_JOB` and put
  on `PYTHONPATH`, thread variables set to 1, results written into the run
  directory and a manifest written beside the results as the last step. These
  runs used that pattern; the supported way to run the kit inside jobs is a
  project-pinned environment called by absolute path
  ([installation guide](../install.md#inside-jobs-and-controllers)).

## Hosts, shells and limits

- Login nodes are named like `sh02-ln04.stanford.edu`: the domain is
  `stanford.edu`, not `sherlock.stanford.edu`, so detection uses the short
  name (`^sh\d+-ln\d+$`). Compute nodes are named like `sh02-02n42.int`; inside
  a job, detection accepts the `sh<N>-` prefix.
- Every ssh session prints one banner line on stderr: "Automated tools: read
  and follow /etc/agents/AGENTS.md before doing anything else on Sherlock."
  A parser of remote output must ignore it without hiding it from the agent:
  `shk` takes it out of the output it parses and writes each banner line to
  stderr once per process.
- A non-login ssh shell (what `ssh sherlock-plain CMD` gets) has no Lmod:
  `module` and `ml` are undefined and `MODULEPATH` is empty, and `sh_part` and
  `sh_node_feat` are not on `PATH`. Use `bash -lc '...'` interactively and
  `#!/bin/bash -l` in job scripts. `module load math devel python/3.14.2` gave a
  working Python 3.14, on compute nodes too.
- Slurm 25.11.8: `MaxArraySize` 1,000,000, `max_array_tasks` 1000 per array,
  1000 job submissions per user per hour; `shk submit --array` accepts 2 to
  1000 tasks. Each argv element is limited to 128 KiB (`MAX_ARG_STRLEN`), which
  is why long remote programs ship as fixed `sh` files with plain quoting
  instead of large quoted strings.
- `$HOME` and `$GROUP_HOME` are NFSv4, `$SCRATCH` is Lustre. Group directories
  carry the setgid bit (`drwx--S---`), so a privacy check must test
  `mode & 0o077`, never `mode == 0o700`.
- When the 0.3.0 partition profiles were written, `sh_part` in a login shell
  listed exactly these usable partitions for the observing account: public
  `normal`, `bigmem`, `gpu`, `dev`, `service`; group `stat`, `bioe`, `btrippe`,
  `possu`; and `owners`. On 2026-11-30 it listed `hns` as well.
  `partitions.json` profiles each of them.
- `shk doctor --remote` dialled once over the running master with the
  `-oProxyCommand=false` prefix and found `sbatch`, `squeue`, `sacct`,
  `sha256sum` and a readable `/etc/agents/AGENTS.md` on `sh02-ln04` (verified
  live with 0.4.0).

## Submission

- `sbatch --parsable` prints `N` or `N;cluster`.
- `submit --preflight` (`sbatch --test-only`) created no job and printed its
  estimate on stderr in site-local time (verified live with the 0.5.0
  candidate):
  `sbatch: Job 48350340 to start at 2026-10-22T13:24:32 a using 1 processors on nodes sh02-01n56 in partition normal`.
- `dev` rejects every batch job: `sbatch` exits 1 with
  `Batch jobs are not allowed in the 'dev' partition, which is reserved for interactive sessions (salloc/srun/sdev and OnDemand)`
  and `allocation failure: Invalid partition name specified`. `shk submit`
  refuses `dev` offline (exit 3 `batch_not_allowed`).
- `shk submit` printed the `--dry-run` argv offline, then submitted the 0.4.0
  array once (`--array=0-3%2`, `--no-requeue`, `--time=20`, `--mem=2048M`, no
  singleton for an array). While the array was live, a second submit and a
  `--resubmit REASON` were both refused with exit 3 `live`; after `done`, a
  plain submit was refused with exit 3 `done` and the hint to add
  `--resubmit REASON` once the cause is known (verified live with 0.4.0).
- `SHK_NAME` reaches the job through `--export` (verified live with the 0.5.0
  candidate), and so does `SHK_SUBMISSION_TOKEN` when a token is given
  (verified live with the 0.5.0 fix tree).
- Queue waits: `normal` CPU array tasks started within about 2 minutes, and a
  2-task CPU array on `owners` about 2 minutes after its hold was released;
  `owners` GPU jobs waited 29 and 69 minutes.

## The dev partition

`dev` takes no batch jobs ([submission](#submission)). Read on 2026-11-25
over the control master without a job:

- `scontrol show partition dev`: open to all groups, partition QoS `dev`,
  default time 1 hour, maximum 2 hours, not preemptible, 4 nodes with 112
  CPUs and 64 GPUs, `DefMemPerCPU=6400` and `MaxMemPerCPU=8000` (MB), so a
  request without `--mem` gets 6400 MB per CPU. Two 32-core nodes carry 32 A30
  MIG `1g.6gb` instances each (6 GB, feature `GPU_SKU:A30_MIG-1g.6gb`); two
  24-core nodes have no GPU.
- The site's documentation states two different per-user limits for `dev` on
  one page: "4 cores + 2 GPUs/user" in its partition table and "2 cores and
  8 GB" in a footnote. The limit that Slurm enforces was not read, so the cap
  is unconfirmed.
- `sh_dev` (also named `sdev`) is a bash script that runs `salloc` with
  `-J sh_dev -p dev -t 01:00:00 --qos normal --mem 4GB` and adds `-c`, `-G`,
  `-n` and `-N` only when they are given. Any positional argument prints its
  usage and exits 2: it opens an interactive shell and accepts no command.
- In the non-login ssh shell on a login node, `srun`, `sbatch`, `squeue`,
  `scancel` and `sacct` resolve under `/usr/bin`.

Two CPU-only runs followed the same day, from a workstation over the control
master, 1 CPU and 1 GB each, no GPU. The first ran a script to its end:

```sh
ssh -oBatchMode=yes -oProxyCommand=false sherlock-plain \
  'srun --partition=dev --time=5 --cpus-per-task=1 --mem=1G --job-name=<name> bash -l -s' < check.sh
```

- No pty was requested. The script came on stdin (`bash -l -s`), and nothing
  was staged on Sherlock.
- The whole call took 15 s, the wait for the allocation included. `srun`
  printed `srun: job N queued and waiting for resources` and
  `srun: job N has been allocated resources` on stderr, so the job id is known
  before the script prints anything.
- The script's exit status was the call's: the script ended with `exit 7`, and
  the local `ssh` returned 7; `srun` added
  `srun: error: NODE: task 0: Exited with exit code 7` on stderr. stdout and
  stderr stayed separate end to end.
- Inside the step: no tty, a login shell in which `module` and `ml` are shell
  functions and `sh_part` resolves; `$L_SCRATCH_JOB`, `$SCRATCH` and
  `$GROUP_HOME` set; `TMPDIR=/tmp`; `nproc` 1, the allocation; no GPU visible.
  The job record showed `Partition=dev`, `QOS=normal`, `BatchFlag=0`,
  `TimeLimit=00:05:00` and `AllocTRES=cpu=1,mem=1G,node=1,billing=1`.
- The `dev` compute node reached the package indexes: HTTP 200 from
  `https://pypi.org/simple/pip/`, `https://github.com/` and
  `https://conda.anaconda.org/conda-forge/noarch/current_repodata.json`;
  `https://files.pythonhosted.org/` answered 404 for its root, so it is
  reachable too.

The second run used the same command with `--immediate=60` and a script that
printed a line every 5 s for 3 minutes. 45 s after the start the local `ssh`
received SIGTERM, as a harness timeout sends it, and returned 255.

- `--immediate=60` was accepted: the job was allocated 14 s after the request
  and started normally.
- The job did not end with the local client. 75 s after the kill `squeue`
  still showed it `RUNNING`, and the two `srun` client processes of the
  command were still alive on the login node. The local side received nothing
  after the kill.
- `scancel N` with the exact job id ended it: `sacct` showed the job
  `CANCELLED by <uid>` after 1 minute 50 seconds and its step 0 `CANCELLED`.
  A read 24 s later found neither the job in `squeue` nor its `srun` clients
  on the login node. Without the cancel, the job and its client would have
  lived until the script ended or the time limit came, whichever was first
  (inferred).

`dev` takes no node request. On 2026-11-28 the same command with
`--nodelist=NODE --immediate=60`, naming the node on which another run of the
user was in progress, printed on stderr, the first two lines inside a box:

```text
srun:  WARNING: requesting nodes not allowed
srun:  The -w flag is not allowed in the 'dev' partition, ignoring.
srun: error: Unable to create step for job N: Requested nodes are busy
```

- The local `ssh` returned 1 after 62 s, and the script never ran.
- The job was allocated all the same, on the node that the request had named,
  and held 1 CPU there for 57 s. Accounting shows it `FAILED` with exit code
  `1:0`, and the job record gave `RaisedSignal:1(Hangup)` as its reason. Why
  the step was refused was not determined.
- The same command without a node request then started on that node within
  seconds. All three runs of that day landed on one node without asking for
  it, so two short CPU runs that overlap are likely, not certain, to share a
  node.

Not observed: `--gpus` on `dev` (this repository never submits GPU work while
it is developed or tested); what `--immediate` does when `dev` has no free
resources; the per-user limits of `dev` that Slurm enforces; what `srun`
prints when the allocation is granted at once (by Slurm's source, no line with
the job id at default verbosity: the `queued and waiting` and
`has been allocated` lines are only in `_wait_for_allocation_response` in
[`src/api/allocate.c`](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L1491));
and a request above the 2-hour maximum, which by Slurm's documentation of
`--time` is left pending, possibly indefinitely, instead of failing
([srun reference](https://slurm.schedmd.com/srun.html#OPT_time)), unless
`EnforcePartLimits` is `ALL` or `ANY`, which rejects it at submission
(Sherlock's value is [not determinable](#not-observed-live)).

## Commands through shk exec

Run on 2026-12-04 from a workstation over the control master with the code
released in 0.16.0 (`shk exec` from a scratch directory without a configuration), all
on one login node; CPU only.

- `shk exec -- true` took 0.1 s, three times in a row. Every call printed the
  site banner (`Automated tools: read and follow /etc/agents/AGENTS.md ...`)
  on stderr and nothing else, so stdout carried only the command's output.
- The script form (a login `bash -l -s` reading stdin) took 0.7 s and found
  `module`, `ml` and `sh_part`, with `$SCRATCH` and `$GROUP_HOME` set.
  `shk exec -- cat /etc/agents/AGENTS.md` printed the site file byte for byte
  equal to a raw ssh read of the same morning.
- `shk exec -- sh -c 'exit 7'` returned 7, and `printf 'echo hi\n' | shk exec -- bash -s` printed `hi`: argv form forwards stdin.
- `shk exec --timeout 5s -- sleep 60` returned 124 after 5.2 s. A command
  that ignores SIGTERM (`sh -c 'trap "" TERM; sleep 60'`, `--timeout 3s`)
  returned 137 after 13.1 s, with
  `shk-exec: line 1: PID Killed                  timeout "$@"` on stderr from
  the waiting `sh`. After each, `pgrep -x sleep` for the user on that login
  node found nothing.
- A `dev` run through exec
  (`shk exec --timeout 5m -- srun --partition=dev --time=2 --cpus-per-task=1 --mem=1G bash -l -s < check.sh`)
  took 19.2 s, the queue wait included, and returned the script's 0; the job
  record showed `COMPLETED` after 7 s.
- The same with `--timeout 30s` and a script that sleeps for 100 s returned
  124 after 34.2 s. `srun` printed `srun: forcing job termination` and
  `STEP N.0 ... CANCELLED ... DUE to SIGNAL Killed` on stderr. 79 s later
  `sacct` showed the job `FAILED` with exit code `0:9` after 30 s, and
  `squeue` no longer listed it: the signalled `srun` ended its allocation.

## A node with a running job

Site rule 5 names the way to a compute node: `ssh` to it from a login node
while a job of the user runs there. On 2026-11-27 one CPU-only run on `dev`
(1 CPU, 1 GB, `--time=5`, the `srun` form of
[the dev partition](#the-dev-partition)) printed its job id, its node and
`$L_SCRATCH_JOB`, wrote a marker file into that directory and slept 170 s.
While it ran, two calls from a workstation reached its node through the login
node of the control master, each with a local script on stdin:

```sh
ssh -oBatchMode=yes -oProxyCommand=false sherlock-plain \
  'ssh -oBatchMode=yes -oConnectTimeout=20 NODE bash -s -- ARG' < look.sh
```

The first call printed facts about its session and ended with `exit 3`:

- The login node reached the node without a password or a prompt, with
  BatchMode on both hops. The whole call took 0.5 s, and stderr held only the
  site's banner line for automated tools.
- The local `ssh` returned 3, the script's exit status.
- The session had no tty and ran a non-login, non-interactive `bash`.
  `SLURM_JOB_ID` was set to the job's id and was the only `SLURM_` variable.
  `module` and `ml` were not defined, and `$SCRATCH`, `$GROUP_HOME`,
  `$L_SCRATCH`, `$L_SCRATCH_JOB` and `TMPDIR` were unset; `squeue` resolved
  under `/usr/bin`. `bash -lc` inside the session made `module` a function and
  set `$SCRATCH`; it kept `SLURM_JOB_ID` and left `$L_SCRATCH_JOB` unset.
- The session's processes were in the job's cgroups, under
  `/slurm/uid_<uid>/job_N/step_extern` for the freezer, memory, devices,
  cpuset and cpu controllers, while the job's own step was under
  `/slurm/uid_<uid>/job_N/step_0`. `nproc` printed 1, and the allowed CPU list
  was the job's one CPU: what a session runs shares the job's allocation.
- `ps -u <uid>` listed the job's own processes, the step's shell and its
  children, beside those of the session.
- The node-local job directory was listed and its marker file read by the
  path that the job had printed for `$L_SCRATCH_JOB`.
- The node, a CPU node of `dev`, has no `nvidia-smi`.

The second call asked to sleep until 20 s after the end of the job's script:

- The job's script ended at 11:20:42 UTC, and accounting gives 11:20:43 as
  the job's end. The session was closed with it: the local `ssh` returned at
  11:20:43 with 255 and `Connection to NODE closed by remote host.` on
  stderr, and the line after the sleep was never printed. A session does not
  outlive its job.
- `shk status --job-id N --details`, read once 21 s later, showed the job
  `COMPLETED` with exit code `0:0` after 178 s; the two sessions changed
  neither its state nor its exit code.

On 2026-11-28 two such runs of the user (1 CPU and 1 GB each) overlapped on
one node: the first had run for three minutes when the second started, and
one call of the form above reached the node 11 s after that start.

- The session joined the job that had started later. `SLURM_JOB_ID` was that
  job's id, and the session's processes were under
  `/slurm/uid_<uid>/job_N/step_extern` of that job for the freezer, memory,
  devices, cpuset and cpu controllers.
- This is the default that
  [Slurm's `pam_slurm_adopt` documentation](https://slurm.schedmd.com/pam_slurm_adopt.html)
  describes: a connection from a login node, whose source job the module
  cannot locate, falls under `action_unknown`, and its default `newest` picks
  the newest job on the node. Sherlock's setting was not read, and the later
  job also had the higher job id, so one look does not tell the two orders
  apart.
- `ps -u <uid>` listed the processes of both jobs, and `/proc/PID/cgroup`
  named the job of each: the earlier job's processes under its own
  `job_N/step_0`, beside those of the job that the session had joined.
- The call took about a second and returned 0; both runs ended `COMPLETED`
  with exit code `0:0`.

Not observed: a node without a job of the user, which by the site's
documentation refuses the connection with
`Access denied by pam_slurm_adopt: you have no active jobs on this node`; a
node that runs more than two jobs of the user, or two tasks of one array; a
batch job instead of an
`srun` allocation; a multi-node job; GPUs in a session, since this repository
never submits GPU work while it is developed or tested; a session that
exceeds the job's memory; `ssh` from one compute node to another; and
`srun --jobid` as another way into a running job.

## Holds, release and submission tokens

- A held job reads `JobState=PENDING Reason=JobHeldUser Priority=0 Comment=<token>`
  in `scontrol`. `shk release` with a wrong token gave exit 3
  `control: SHK_REFUSED token`; with the right one exit 0 (verified live with
  the 0.5.0 candidate).
- The `sacct` Comment field was empty for pending, running and cancelled jobs
  while `scontrol` and `squeue` `%k` showed the token: Sherlock's accounting
  keeps no job comment. The token is visible as a Comment only while the job is
  in the controller, so `status --details` shows it only in queue and control
  records; the frozen spec in the run directory keeps it. Slurm also records
  the sbatch command line, which carries the token, as `SubmitLine` (in control
  records, and in `sacct` where slurmdbd stores it).

## Arrays

- In the 0.3.0 array, while two tasks ran, the two tasks held by the throttle
  had **no sacct row at all** (no `N_[2-3]` aggregate) and appeared in `squeue`
  only as `N_[2-3%2] PENDING JobArrayTaskLimit`. `shk status` counts them as
  pending from the `squeue` aggregate. Polled minutes apart during the 0.4.0
  array, it reported 2 running and the 2 throttle-held tasks pending with none
  missing, then 2 completed and 2 pending, then `done` with 4 `COMPLETED`, exit
  codes `0:0` and `cpu_seconds` 2833 marked final, with no anomaly and no
  restart (verified live with 0.4.0).
- Started array tasks are sacct rows `N_k`, each with its own physical id
  (`JobIDRaw`); the **last task to leave the array keeps the array id as its
  physical id**. In the 0.3.0 array, tasks 0 to 2 got new physical ids and
  task 3 kept the array id. A 2-task array released from a hold split at once:
  task 0 got a new physical id and task 1 kept the array id, the meta record.
  Group by the base id before `_`, never by `JobIDRaw`.
- A held pending array is one `sacct` aggregate row `48350374_[0-1]`, while
  `squeue` lists its tasks `48350374_0` and `48350374_1`.
- A cancelled array that never split is one `squeue` row without a task suffix
  (`48350374`), and `scontrol` shows `ArrayJobId=48350374 ArrayTaskId=4294967294`.
- Array task CPU cost summed per task: 738 + 738 + 728 + 728 = 2,932
  CPU-seconds for the 0.3.0 array, complete only once every task was terminal.
  `shk status` marks the cost final only when `sacct` holds every task in its
  terminal state.
- The account's history also holds legacy, non-`shk` arrays whose tasks ran on
  several partitions (`stat`, `gpu`, `bioe`) with non-contiguous observed
  indices; no legacy name contained `|`. Without a spec file, `shk status`
  infers an array's task count only when the seen tasks are exactly 0 to the
  largest index.

## Accounting

- sacct ANDs its filters: never combine `--jobs` and `--name` in one query.
- `sacct --duplicates` gives one row per requeue: the same `JobID`, distinct
  `DBIndex`, `Restarts` 0, 1, ... (an `owners` job: `REQUEUED` `Restarts=0`
  `ElapsedRaw=914`, then `COMPLETED` `Restarts=1` `ElapsedRaw=363`).
- A held pending job in `sacct --jobs`, with the `status --details` fields:
  `48350370|48350370|sherlock|<dbindex>|PENDING|normal|0|0||2026-10-18T17:34:05|Unknown|Unknown|0|0:0|None assigned|<uid>||<name>`.
- Cancelled while held, `sacct` about three minutes later:
  `48350370|48350370|sherlock|<dbindex>|CANCELLED by <uid>|normal|0|0||2026-10-18T17:34:05|None|2026-10-18T17:36:26|0|0:0|None assigned|<uid>||<name>`:
  AllocCPUS 0, ElapsedRaw 0, empty AllocTRES, Start `None`, NodeList
  `None assigned`, End set. `squeue` for the same held-then-cancelled jobs
  while the controller still held them:
  `48350374|48350374|CANCELLED|normal|0:00|1|2026-10-18T17:34:14|2026-10-18T17:36:33|2026-10-18T17:36:33||<uid>|<token>|<name>`:
  `%C` echoes the requested CPUs, `%S` and `%e` are both the cancel time and
  `%N` is empty, although nothing was allocated. `status --details` therefore
  reports null queue CPUs and start for a job without nodes, and treats such
  accounting rows as complete, with a final zero cost once terminal.
- A windowed name query (`sacct --name=NAME -S now-30days -E now`) returned no
  rows for the held-then-cancelled jobs, while `--jobs=ID` with the same
  window returned them. Inference: windowed `sacct` selects by eligible time,
  and a job held until it was cancelled was never eligible. Once the controller
  purges such a job, a lookup by name sees neither `squeue` nor `sacct` rows, so
  the name reads as `new` (or `stale` with spec files).
- `sacct -S now-31days` worked; `now-45days` and `now-60days` failed with
  `sacct: error: Too wide of a date range in query` (exit 1), so a status window
  much beyond 30 days fails on Sherlock; `shk status --since` accepts 1 to 31
  days.
- `scontrol` prints site-local times (`SubmitTime=2026-10-18T10:33:37`), while
  `squeue` and `sacct` under `TZ=UTC` print `2026-10-18T17:33:37`.

## Requeue and preemption

- `scontrol requeue` on `owners`, issued once after fifteen 60 s checkpoints,
  reported `CANCELLED ... DUE TO JOB REQUEUE` two seconds later. Neither the
  batch shell nor the Python workload saw a SIGTERM window, and the final
  checkpoint write never happened: the restart resumed from the last periodic
  checkpoint and recomputed under a minute of work. Jobs that may be requeued
  must checkpoint periodically, not rely on signal handlers.
- `shk requeue --self` in an element of a `--no-requeue` array refused without
  mutating at the Requeue=0 policy check (verified live with the 0.5.0
  candidate). In a 2-task `--requeue` array on `owners` with a token, a wrong
  token refused at the token check, and the right one requeued the element
  `ARRAYJOBID_1`: accounting then held a `REQUEUED` attempt (Restarts 0) and a
  `COMPLETED` attempt (Restarts 1) for task 1 and one `COMPLETED` attempt for
  task 0, and `shk status` reported no anomaly on `owners` (verified live with
  the 0.5.0 fix tree).

## Waiting with wake events

Two CPU-only jobs, each released from a hold after the first read of a
`shk wait --interval 1m` that ran in the background, each change made with
`scancel --batch --signal` after the first read of the wait meant to see it
(verified live with 0.15.0).

- A 2-element array on `normal`: with `--wake-on start --wake-on task-failed`
  the wait ended `changed` with `start` at the first read that showed both
  elements running, 3 min 47 s after they started: while the array pended,
  the delay had doubled to 4 minutes. A second wait with
  `--wake-on task-failed` ended `changed` with `task-failed` at its next read,
  37 s after element 0 ended FAILED (exit 1), with element 1 still running and
  the name `live`. A third wait without `task-failed` ended `failed`, with
  `events` `{}`, at its first read after element 1 completed.
- A job on `owners` that ran `shk requeue --self`: the reply was `requeued`
  and Slurm logged `CANCELLED ... DUE TO JOB REQUEUE` in the same second. A
  wait with `--wake-on requeue`, started while the job ran, had no event at
  its reads 34 s and 95 s after the requeue (the task pending again,
  `max_restart` 0) and ended `changed` with `requeue` at the read 216 s after
  it (`max_restart` 1, the task still pending). The two middle read times
  follow from the wait's backoff rule and its read count; the wait prints
  only its last read. The second attempt started 116 s later on another node;
  a wait started after the wake with `--wake-on start --wake-on requeue` ended
  with `start` alone, and the next one `settled` with the name `done` and no
  anomaly. Accounting held a REQUEUED attempt (Restarts 0) and a COMPLETED one
  (Restarts 1) whose Submit was 12 s after the requeue. This bounds the lag
  between a requeue and accounting's row for the new attempt at 95 to 216 s,
  consistent with the 121 s to eligibility
  [seen on Marlowe](observed-marlowe.md#second-attempt).

## Partition tiers and preemption

Read on 2026-11-25 from a workstation over the control master, with
`scontrol show partition` for `owners`, `gpu`, `bioe`, `stat` and `normal`, and
on 2026-11-30 for `hns`, `bioe`, `stat`, `owners` and `gpu`, with `sh_part` and
`sinfo -p hns`; no job was created. The values of the four partitions read on
both dates were the same. `scontrol show config` and `sacctmgr show qos` were
not run: site rule 9 says not to probe system configuration, and `slurm.md` names
`sh_part`, `sinfo` and `scontrol show partition` as the discovery commands.

| Partition | PriorityTier | PreemptMode | GraceTime | MaxTime | QoS | Nodes | GPUs | Nodes also in `owners` |
|---|---|---|---|---|---|---|---|---|
| `owners` | 1 | REQUEUE | 0 | 2-00:00:00 | owners | 1641 | 1032 | all |
| `gpu` | 10 | OFF | 0 | 2-00:00:00 | gpu | 49 | 200 | 0 of 49 |
| `bioe` | 1000 | OFF | 0 | 7-00:00:00 | owner | 5 | 20 | 5 of 5 |
| `stat` | 1000 | OFF | 0 | 7-00:00:00 | owner | 6 | 8 | 6 of 6 |
| `hns` | 1000 | OFF | 0 | 7-00:00:00 | owner | 95 | 12 | 95 of 95 |
| `normal` | 10 | OFF | 0 | 7-00:00:00 | N/A | 267 | 0 | 0 of 267 |

GPUs are the partition's GPU TRES. AllowQos is `normal,system` for `owners`
and `gpu`, `normal,high_p,system` for `bioe`, `stat` and `hns`, and
`normal,long,system` for `normal`. TRESBillingWeights are the same on all six
(`CPU=1,Mem=0.25G,GRES/gpu=15.0`). MaxMemPerCPU is 25600 on `hns` and 8000 on
`bioe` and `stat`. The 12 GPUs of `hns` sit on 3 of its 95 nodes (two nodes
with four L40S 48 GB each, one with four H100 SXM5 80 GB); the other 92 report
no GPU.

What follows for a partition set, with the Slurm source facts under
[jobs submitted to several partitions](#jobs-submitted-to-several-partitions):

- The members of a pending set are tried in this order: `bioe`, `stat` and
  `hns` (tier 1000), then `gpu` and `normal` (tier 10), then `owners` (tier 1).
- Only `owners` is preemptible, and it is requeued with no grace time. A job
  of a set that starts in `gpu`, `bioe`, `stat`, `hns` or `normal` is not
  preemptible there, under the partition-tier preemption that these values
  describe (PreemptType was not read).
- `gpu` and `normal` share no node with `owners`, so a record pending in `gpu`
  or `normal` cannot preempt an `owners` job. Every `bioe`, `stat` and `hns`
  node is also an `owners` node, so a record pending in one of them can preempt
  `owners` jobs on those 5, 6 and 95 nodes, the caller's own included: Slurm has
  no same-user exemption (source-confirmed). Such a preemption is not
  observed.
- `owners` and `gpu` stop at 2 days; `bioe`, `stat`, `hns` and `normal` allow
  7 days. A set that mixes them with `--time` above 2 days is rejected whole or loses
  `owners` and `gpu`, depending on `EnforcePartLimits`, which was not read.
- The department partitions are small for GPUs: 20 in `bioe`, 8 in `stat`, 12
  in `hns`.

Two will-run tests followed on 2026-11-25: `shk submit --preflight`
(`sbatch --test-only`) with `--cpus 1 --mem 2G --time 20m --gpus 1`. Neither
created a job. Both carried `--requeue --open-mode=append`, the default of a
set with `owners`, and both returned 0:

| `--partition` | Estimate line on stderr |
|---|---|
| `owners,gpu` | `sbatch: Job N to start at 2026-11-26T17:49:54 a using 1 processors on nodes sh04-01n12 in partition gpu` |
| `owners,gpu,bioe,stat` | `sbatch: Job N to start at 2026-11-30T15:34:54 a using 1 processors on nodes sh03-16n12 in partition bioe`, then `sbatch:   Preempts: N` |

So Sherlock's creation-time checks accept a list that includes `owners`, with
`--requeue` and a GPU request. The estimate names the member of the highest
tier, `gpu` before `owners` and `bioe` before the rest, not the member with
the earliest start: the set with `bioe` got the later estimate. The will-run
test of that set names one job that the request would preempt on a `bioe`
node; whose job it is was not read.

On 2026-11-30 two more, CPU only (`--cpus 1 --mem 1G --time 20m`, no GPU),
returned 0 and created no job: `hns` alone with `--no-requeue`, estimated
on an `hns` node, and `owners,bioe,stat,hns` with `--requeue`, estimated on a
`stat` node. Sherlock's creation-time checks accept `hns` in both forms.

Not observed: a request with GPUs that names `hns`, a real submission to it,
PreemptType, `EnforcePartLimits`, the QOS limits, and a job of a set that
starts in `owners`.

### Submit limits for a partition set

Two Sherlock `shk submit --preflight` checks on 2026-12-01 UTC used the same
101-element array (`--array=0-100`), script and resource request. Each element
requested one GPU, two CPUs, 24 GiB and 80 minutes with the same GPU constraint.
For `owners,gpu`, `sbatch --test-only` refused the request with
`QOSMaxSubmitJobPerUserLimit`. For `owners` alone it returned 0. Both receipts
reported `job_submitted: false`. The comparison shows which request passed at
that time. Current usage affects how many more elements a user can submit; the
receipts hold neither the value of the limit nor the tasks already queued.

## A job submitted to a partition set

On 2026-11-28 one CPU-only batch job went to the set `normal,owners` through
`shk submit --hold` with a token, from a workstation over the control master
and with the released 0.13.0: 1 CPU, 1 GB, `--time 12m`, and a script that
printed its own job record and slept 8 minutes.

- The will-run test before it, `shk submit --preflight` of the same request
  without the hold, returned 0 and named `normal`, the member of the higher
  tier:
  `sbatch: Job N to start at 2026-11-28T08:03:53 a using 1 processors on nodes sh02-02n43 in partition normal`,
  3 hours 32 minutes after the test.
- The real `sbatch` accepted the list: `shk submit` replied `submitted` with
  the job id, exit 0. Its argv carried `--partition=normal,owners`,
  `--requeue --open-mode=append` (the default of a set with `owners`),
  `--dependency=singleton`, `--comment=<token>` and `--hold`.
- While the job was pending, held and after `shk release`, `squeue` and
  `scontrol show job` printed the list, `normal,owners`, which is the typed
  order and the order of the tiers at once, and the job record showed
  `Requeue=1`. After the release `sacct` printed the list too:
  `N|N|sherlock|<dbindex>|PENDING|normal,owners|0|0||2026-11-28T12:33:21|Unknown|Unknown|0|0:0|None assigned|<uid>||<name>`,
  with AllocCPUS 0 and Start `Unknown` before a start. While the job was held,
  the windowed read by name returned no accounting row, as for the held jobs
  under [accounting](#accounting). `shk status --task` reported `live`,
  `current.partition` `normal,owners` and `ran_on` `[]`.
- The job started 2 minutes 47 seconds after the release, in `normal`, on
  another node than the estimate had named and more than three hours before
  the estimated time: the estimate is not a prediction.
- Once the job ran, all three printed the run partition alone: `squeue` and
  `sacct` `RUNNING` with `normal`, and `scontrol show job` `Partition=normal`,
  from inside the job too, where `SLURM_JOB_PARTITION` was `normal`.
  `shk status` reported `current.partition` `normal` and, with `--task`,
  `ran_on` `["normal"]`; `--job-id` gave the same partition without `ran_on`.
- The job ended `COMPLETED` with exit code `0:0` after 497 s, and its finished
  rows in `squeue` and `sacct` kept `normal`. One
  `shk wait --timeout 30m --interval 2m` returned `settled` at its fourth
  read, and `shk status` then reported `done`, no anomaly and a final cost of
  497 CPU seconds.

Not observed: a job of a set that starts in `owners`, the one member that
requeues (this job started in `normal`, so nothing here exercises a
preemption, a requeue onto another member or `shk requeue --self` in a set); a
real submission of a set with GPUs; an array submitted to a set; and a set job
cancelled while pending.

## Job updates in place

`shk update` ran on Slurm 25.11.9 against two held jobs on `normal`: a 1-CPU,
1 GB job with a 20-minute limit and a 3-task array submitted with
`--array 3%1`, both pending throughout (verified live with 0.9.0).

- `--time 10m` on the job with `TimeLimit=00:20:00` (`TimeMin=N/A`):
  `scontrol update` exited 0, the record showed `TimeLimit=00:10:00`, and the
  reply was `updated` with the records `before` and `after` and
  `slurm_messages` null. The same call again was `unchanged`: `after` was `[]`
  and nothing was dispatched.
- Refusals before any dispatch, all exit 3: `--time 30m` (an increase) was
  `remote_refused` with the message `update: SHK_REFUSED time`, a wrong
  `--expect-token` `update: SHK_REFUSED token`, `--partition owners` (the other
  requeue class) `update: SHK_REFUSED requeue` and `--throttle 2` on the job
  that is not an array `update: SHK_REFUSED array`. `--partition btrippe` was
  `borrowed_not_allowed`, offline.
- `--partition normal` on the job already there was `unchanged`.
- Slurm itself refused two updates. `--partition normal,bigmem` for the 1 GB
  job: `scontrol update` exited 1 with
  `Job violates accounting/QOS policy (job submit limit, user's size and/or time limits)`,
  and the record kept `Partition=normal`. `--constraint NOT_A_FEATURE_XYZ`:
  `scontrol update` exited 1 with `Invalid feature specification`, and the
  record was unchanged. Both replies were exit 5 with `action: unknown`, a
  `detail` that named the `scontrol` exit, Slurm's text and the records that
  did not show the value, and the `next` command
  `shk status --job-id N --details`; run after the partition refusal, it showed
  the unchanged job. An update that Slurm rejects is therefore exit 5 followed
  by a read, never a silent success.
- After the time update and the refused partition move, `status --details`
  still showed `Reason=JobHeldUser` and `Priority=0`: the job stayed held.
- Before any features update the record showed `Features=(null)` and no
  `Prefer` field (null in the reply).
  `--constraint CPU_MNF:AMD --prefer CPU_GEN:GEN` gave `updated`, with
  `Features=CPU_MNF:AMD` and `Prefer=CPU_GEN:GEN` in the record.
  `--constraint 'CPU_MNF:AMD|CPU_MNF:INTEL'` alone afterwards gave `updated`:
  Features showed the OR expression as given, and the earlier Prefer value
  stayed.
- The held array was fully pending: one meta record with
  `ArrayTaskId=0-2%1` and `ArrayTaskThrottle=1`. `--throttle 2` gave
  `updated`, and the record showed `ArrayTaskId=0-2%2` and
  `ArrayTaskThrottle=2`; the same call again was `unchanged`. `--time 15m` on
  the array gave `updated`, from `00:20:00` to `00:15:00`.
- Sherlock's job_submit modify hook let the time, features and throttle
  updates pass: each record showed the requested value, and no `updated`
  reply carried a Slurm message.

## Cancelling elements of a held array

`shk cancel --job-id N --expect-name NAME --expect-token TOKEN --indices LIST --pending --never-started`
ran against a 6-element array on `normal`, submitted with `--array 6`, `--hold`
and a token and never released (`scancel --version` printed `slurm 25.11.9`).

- `--indices 1,3 --dry-run`, one minute after the submission, planned both as
  `match`: the array's one record, `PENDING`, `Restarts=0`, identity `verified`,
  history `never_started`, cluster `sherlock`, accounting complete.
- A wrong `--expect-token` was exit 3 `identity_mismatch` (first difference
  `token`) and dispatched nothing.
- `--indices 1,3` was exit 0: `scancel` printed
  `scancel: Terminating job N_[1,3]` and nothing else, and the second read of
  the same call had no record and no accounting row of either index. Both were
  `cancelled`, with `reply` `terminating_array_record` and history
  `never_started`.
- Afterwards the array was otherwise unchanged. `squeue` listed elements 0, 2, 4
  and 5 as `PENDING`; the record had `ArrayTaskId=0,2,4-5`,
  `Reason=JobHeldUser`, `Priority=0` and `Restarts=0`; `sacct` had one row,
  `N_[0,2,4-5]`, `PENDING`.
- The same request for 1, 3 and 9, which was never part of the array, was
  `nothing_dispatched`, exit 0, with each index `unknown` (`no_record`).
- A `--dry-run` of 0-5, more than five minutes after the cancellation, showed 1
  and 3 as `no_record` with empty `attempts` and `accounting_complete` true, and
  the others as `match`.
- `--indices 0,2,4-5` emptied the record:
  `scancel: Terminating job N_[0,2,4-5]`, all four `cancelled` and
  `never_started`. The record then was `CANCELLED` with
  `ArrayTaskId=4294967294`, no node and StartTime and EndTime set to the time
  of the request; the one accounting row was `N_[0,2,4-5]`,
  `CANCELLED by <uid>`, with no start, no node and 0 s elapsed, and indices 1
  and 3 had no row. `shk status --job-id` reported `failed`, with 4 elements
  `CANCELLED`.
- A `--dry-run` of 0-5, more than five minutes after that, showed all six as
  `no_record` with empty `attempts` and `accounting_complete` true, while the
  controller still held the emptied record: the bracketed accounting row belongs
  to no single element.
- The run directory held only the two provenance files and no Slurm log.

### A held array that waits for another

Two 4-element arrays A and B on `normal`, each submitted with `--array 4`,
`--hold` and a token and never released; B also with `--after-corr A`, which
reached `sbatch` as `--dependency=aftercorr:A`. `A_K` and `B_K` are elements.

- One minute after its submission each element of B had a record of its own:
  B_0, B_1 and B_2 with new job ids, B_3 with the id of B and `ArrayTaskId=3`.
  All four showed `Dependency=aftercorr:A_*(unfulfilled)`, `Reason=JobHeldUser`
  and `Priority=0`. A had one record, `ArrayTaskId=0-3` and
  `Dependency=(null)`. `sacct` had the rows `A_[0-3]` and `B_3` and none of
  B_0, B_1 and B_2.
- `--indices 0,1` on A planned both as `skip` (`dependents`), with the reply's
  `dependents` naming B_0 for 0 and B_1 for 1. Without `--dry-run` the same
  request was `nothing_dispatched`, exit 0, both `skipped`.
- `--indices 1` on B: `scancel: Terminating job B_1`, `cancelled` with `reply`
  `terminating_own_record` and history `never_started`; the second read found
  its record `CANCELLED`. Its StartTime and EndTime were the time of the
  request.
- `--indices 0,1` on A then named B_0 alone in `dependents`, skipped 0 and
  dispatched 1: `scancel: Terminating job A_[1]`, `cancelled`,
  `terminating_array_record`. Afterwards A's record had `ArrayTaskId=0,2-3`,
  and B_0, B_2 and B_3 were `PENDING` with the dependency unchanged.
- `--indices 0,2-3` on B printed one line per element (`Terminating job B_3`,
  `B_0`, `B_2`), all `cancelled` with `terminating_own_record`. The same
  request on A, which had no `dependents` any more, printed
  `Terminating job A_[0,2-3]`.
- At the end every record was `CANCELLED`. The accounting rows were `A_[0,2-3]`
  and `B_3`, `CANCELLED by <uid>` with no start and no node, and there was
  still none of B_0, B_1 and B_2. `shk status --job-id` reported both arrays
  `failed`, with 3 and 4 elements `CANCELLED` and 0 CPU seconds. The run
  directories held only the provenance files and no Slurm log.

Not observed on Sherlock: an element that starts, or is preempted and requeued,
during the call, a lost reply, a job whose dependency names one element, and a
dependency that is satisfied or fails. Those rest on
[the source and an isolated cluster](#cancelling-array-elements).

## Array and step identity inside a job

The Slurm records below come from the 0.5.0 candidate's 2-task array on
`owners`, whose task 1 kept the array id 48350361 (the meta record) and whose
task 0 ran as 48350477.

- Task 0 saw `SLURM_JOB_ID=48350477 SLURM_ARRAY_JOB_ID=48350361 SLURM_ARRAY_TASK_ID=0`,
  task 1 `SLURM_JOB_ID=48350361 SLURM_ARRAY_JOB_ID=48350361 SLURM_ARRAY_TASK_ID=1`.
- `scontrol show job 48350477 --oneliner` and `show job 48350361_0` both gave
  the one record `JobId=48350477 ArrayJobId=48350361 ArrayTaskId=0`.
  `show job 48350361` (the meta physical id) gave both records, task 1 first,
  as long as the sibling was in the controller; `show job 48350361_1` gave one.
  An element is therefore named `ARRAYJOBID_TASKID`; the meta physical id is
  not a unique selector.
- A 25.11.8 CPU job record carries, among others, `JobId ArrayJobId ArrayTaskId JobName UserId=name(uid) JobState Reason Dependency Requeue=0 Restarts BatchFlag SubmitTime EligibleTime AccrueTime StartTime EndTime Partition NodeList BatchHost StepMgrEnabled=Yes NumNodes NumCPUs NumTasks CPUs/Task ReqTRES=cpu=1,mem=2G,node=1,billing=1 AllocTRES=cpu=1,mem=2G,node=1,billing=1 Command SubmitLine Comment=<token>`,
  and no `Gres=` field.
- `scontrol show step 48350477.0` (physical id of the split element) prints
  `StepId=48350361_0.0`; `show step 48350361.0` prints the steps of both
  elements (`48350361_0.0` and `48350361_1.0`); `show step 48350361_1.0`
  prints exactly one. Step records carry `StepId UserId=<uid> StartTime TimeLimit State Partition NodeList Nodes=1 CPUs=1 Tasks=1 Name Network TRES=cpu=1,mem=2G,node=1 ResvPorts CPUFreqReq Dist SrunHost:Pid TresPerTask`
  (a numeric UserId), with no `Gres=`, `NumTasks=` or `NumNodes=`.
- `scontrol listpids` takes a physical id only: `listpids 48350361_0` prints
  `"48350361_0" does not look like a jobid` (exit 1), and so does an
  `A_T.S` step. With a physical id it prints the header
  `PID JOBID STEPID LOCALID GLOBALID` and rows such as `6741 48350477 batch 0 0`,
  `6957 48350477 batch - -` and `-1 48350477 extern 0 0`, or `7349 48350477 0 0 0`
  for step 0; JOBID is always the physical id. Without an argument it lists
  every job on the node, other users' jobs included.
- `scontrol pidinfo PID`, from the batch shell and from inside an `srun` step,
  prints `Slurm JobId=48350477 ends at Sun Oct 18 11:03:22 2026` and then
  `Job remaining time is 1496 seconds`: no step suffix, and the end time is
  site-local `ctime` text.

`shk allocation` and `shk requeue --self` depend on these records: both keep
only the job's own record among its siblings and give `listpids` the physical
id; `allocation` queries an element's step as `ArrayJobId_ArrayTaskId.STEP`,
and `requeue --self` requeues an element as `ArrayJobId_ArrayTaskId` (see
[the allocation contract](../allocation.md)). In the second 2-task array,
`allocation --job-id` with the physical id and with `ArrayJobId_ArrayTaskId`
succeeded in both elements, the meta element included, and `--step-id 0`
proofs reported the steps as `ARRAYJOBID_0.0` and `ARRAYJOBID_1.0` (verified
live with the 0.5.0 fix tree).

## Node resources and timing

- `resources --partition normal` read 268 nodes (454 KB of JSON),
  `--partition owners` 1665 nodes (2.9 MB). State strings seen: `MIXED`,
  `ALLOCATED`, `IDLE`, `DOWN+NOT_RESPONDING`, `DOWN+DRAIN+NOT_RESPONDING`,
  `IDLE+DRAIN`, `MIXED+DRAIN`, `ALLOCATED+NOT_RESPONDING`, `MIXED+COMPLETING`,
  `IDLE+COMPLETING+NOT_RESPONDING`, `MIXED+PLANNED`, `IDLE+PLANNED`,
  `IDLE+COMPLETING+DRAIN+NOT_RESPONDING` and `IDLE+DRAIN+NOT_RESPONDING`.
  Down, draining or unresponsive nodes (46 on `normal`, 252 on `owners`) still
  report configured-minus-allocated capacity, so free capacity counts only
  schedulable nodes.
- One `scontrol show job ID --oneliner` took 0.03 to 0.04 s on a login node.

## Occupancy

- `squeue -O` with fixed-width fields parsed reliably for per-user use of a
  partition, including another user's running GPUs (verified live with 0.2.0 on
  `btrippe`). `shk occupancy` reads this layout.

## Transfers through the DTN

- `sherlock-dtn` accepts plain `rsync -rt --exclude=...` over the control
  master. An option that changes the remote command line was rejected:
  `--itemize-changes` failed with `invalid characters in scp command! here:%i ...`
  (the `%i` is the `--log-format=%i` that rsync adds to the remote server
  command for it on a push, where the DTN is the receiver). `--chmod` is not
  such an option: rsync 3.2.7 `--debug=CMD2` shows the same server command and
  protected args with and without `--chmod` in both directions, and with and
  without `--itemize-changes` on a pull.
- The DTN has no interactive shell; fix permissions afterwards from a login
  node.
- `shk push` of a code snapshot through `sherlock-dtn` with
  `rsync -rlt --protect-args --partial` worked (verified live with 0.4.0).
- `shk pull --validate` read `SHA256SUMS` through the control host, fetched the
  listed files with `--files-from=-` through `sherlock-dtn` (accepted),
  verified them, ran the project validator from the project root and promoted
  the stage with a receipt; pulling the same output again returned
  `already_present` (verified live with 0.4.0). Pulls of 4 files per task
  (111 KB and 100 KB) with the receiver-local `--chmod=Du+rwx` verified and
  promoted through the DTN (verified live with the 0.5.0 candidate).
- Manifest-checked pulls of 4 to 6 files (1.5 KB to 25 MB) through the DTN into
  a private stage, with a validator and an atomic rename, worked end to end
  (verified live with 0.1.0, 0.2.0 and 0.3.0).

## The test suite inside a job

- Inside a job `SLURM_*` is set and the real Slurm clients are on `PATH`; an
  offline suite that does not isolate itself reaches the real `squeue` and
  `scontrol` there. The suite must never fall through to the host's Slurm
  clients or inherit its job environment;
  [CONTRIBUTING.md](../../CONTRIBUTING.md#checks) describes how it stays
  hermetic.
- On compute nodes, with `TMPDIR` on node-local scratch or on `$SCRATCH`, the
  hermetic suite reached no Slurm client, and node-local scratch allowed
  execution (verified live with the 0.5.0 fix tree). Two test-side errors
  appeared there: the zombie-worker test found its killed worker already
  reaped, and a CLI started from `$SCRATCH` took longer than 20 s to answer.
  The tests' allowances for them, a skip when the worker is already reaped and
  60 s for a cold CLI start, have not run live.

## Not observed live

Lost replies of `shk`'s own ssh calls, duplicate submissions racing each other, natural preemption
by a node owner, an unexpected preemption on a non-preemptible partition, and
jobs on `possu`. Also not observed: `sbatch --prefer` (`shk submit --prefer`),
OR feature expressions in the `--constraint` or `--prefer` of `sbatch`, and
the `env`-prefixed `sbatch` of the CPU thread budget
(`shk submit --cpu-thread-budget`). Those rest on offline tests with fake
`ssh` and Slurm binaries.

Also not observed live, and resting on the Slurm source below and on offline
tests:

- the usability of each member of a partition list in a real submission: the
  one live job of a set,
  [a job submitted to a partition set](#a-job-submitted-to-a-partition-set),
  started in its first member;
- what `squeue` and `sacct` print as the partition of a multi-partition job
  when it is requeued or cancelled while pending, and their row order for an
  array whose tasks run in different partitions and for the attempts of a
  requeued job (pending, running and finished are observed for that one job);
- the estimate line with a cluster clause;
- an accepted `--test-only` without an estimate;
- `shk resources --summary` on live node records, and the `CLASS:` feature
  prefix;
- GPU types and MIG types in the `Gres` and `CfgTRES` of a live GPU node;
- a job of a set with `owners` that starts in `owners`, a real submission of a
  set with GPUs, and an attempt of a set job requeued onto another member;
- a natural preemption and the accounting state of its attempt (`PREEMPTED`
  by the source), and a node-failure requeue (`NODE_FAIL` by the source); the
  live `REQUEUED` attempts under
  [requeue and preemption](#requeue-and-preemption) came from
  `scontrol requeue`, by hand and through `shk requeue --self`;
- a record pending in `bioe`, `stat` or `hns` that preempts `owners` jobs, the
  caller's own included;
- a submission that names `hns`, a request with GPUs there and the GPU node
  features in a constraint: the
  [partition read](#partition-tiers-and-preemption) and two CPU-only will-run
  tests are the evidence for `hns`;
- `shk cancel --job-id` and `scancel --ctld` on anything but
  [held arrays](#cancelling-elements-of-a-held-array), such as elements that
  are starting, which rests on
  [the source and an isolated cluster](#cancelling-array-elements);
- an `--after-corr` dependency that is satisfied or fails: the one observed was
  [between held arrays](#a-held-array-that-waits-for-another).

PreemptType, `EnforcePartLimits` and the limits of the partition QOS were not
read either: the [partition read](#partition-tiers-and-preemption) ran
`scontrol show partition` only (site rule 9), and it shows the priority tiers,
PreemptMode, GraceTime and MaxTime of six partitions.

Sherlock's `EnforcePartLimits` and `AccountingStorageEnforce` values, its
job_submit plugin, its partition priority tiers and its associations are not
determinable from the source. The will-run test of a partition list is
therefore an attended, read-only check.
See the [partition tests](#partition-tiers-and-preemption), the
[101-element array comparison](#submit-limits-for-a-partition-set) and the
[CPU job](#a-job-submitted-to-a-partition-set). For example:

```sh
shk submit --task multi-partition-probe --script job.sh --partition gpu,bioe,stat --cpus 1 --mem 2G --time 20m --gpus 1 --preflight
```

It runs `sbatch --test-only`: no job, no run directory, no GPU work. Exit 0
means that the request passed Slurm's creation-time checks with the list; with
a parsed estimate, the partition named in `estimate.partition` can run it, and
that is a member or the Alternate of a drained or inactive member; exit 3
keeps Slurm's reason in `preflight.stderr`. Exit 0 does not show that a
real multi-partition `sbatch` is accepted, nor that each member is usable: the
will-run branch returns before the per-partition node-selection test of a real
submission
([`src/slurmctld/job_mgr.c`, lines 4298-4306](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4298)
and
[lines 4389-4391](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4389)),
so the check proves neither. One real submission of `normal,owners` was
accepted and ran in `normal`
([a job submitted to a partition set](#a-job-submitted-to-a-partition-set));
that every member of a list is usable stays unverified live. A real submission
that Slurm rejects is exit 5 (outcome unknown) in `shk submit`, as for any
`sbatch` error.

`shk update` is observed live only as recorded under
[job updates in place](#job-updates-in-place). Not observed: a partition move
that Slurm accepts, and what it does to the job's accrue time and age factor,
and an update of an array with a started task (its split records and the
throttle reply while finished ones remain in the controller). These rest on the
Slurm source at tag `slurm-25-11-9-1` ([job updates](#job-updates)) and on
offline tests with a fake `scontrol`. Not determinable from the source: what
the modify hook of Sherlock's job_submit plugin does with a partition move, and
the `EnforcePartLimits`, `AccountingStorageEnforce` and `PriorityFlags` values
and accrue limits (`MaxJobsAccrue`, `GrpJobsAccrue`) that decide whether a
partition move is checked against partition limits and whether it resets the
age factor.

The following are confirmed in the official Slurm source at tag
`slurm-25-11-9-1` and are likewise not observed live:

- `scontrol show job` prints `ArrayTaskThrottle=N` directly after a numeric
  `ArrayTaskId` when the array has a run limit
  ([`src/scontrol/info_job.c`, lines 186-192](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L186)).
  `shk requeue --self` and `shk release` therefore read `ArrayTaskId` as the
  first word after the key. Whether a split element on Sherlock carries the
  limit has not been seen.
- A batch job can survive a failed submission reply. The client returns an
  error when the controller send or receive fails
  ([`src/api/submit.c`, lines 81-84](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/submit.c#L81)),
  `sbatch` turns an unhandled submission error into a nonzero exit
  ([`src/sbatch/sbatch.c`, lines 313-315](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sbatch/sbatch.c#L313)),
  and the controller sends the success response of a batch submission,
  discards that send's result and has no rollback on that path
  ([`src/slurmctld/proc_req.c`, lines 3451-3464](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L3451)).
  `shk submit` therefore reports a `sbatch` that ran without printing a strict
  job id as outcome unknown (exit 5), never as a refusal.
- `sbatch --wait` returns the submitted job's exit code after printing the job
  id ([`src/sbatch/sbatch.c`, lines 355-356](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sbatch/sbatch.c#L355);
  [sbatch reference](https://slurm.schedmd.com/sbatch.html#OPT_wait)). A
  script may carry `#SBATCH --wait`, so `shk submit` reads a strict job id on
  stdout as an accepted submission whatever the exit code.

### Test-only estimates

`shk submit --preflight` reads its `estimate` from the line that
`sbatch --test-only` prints. Confirmed in the source at the same tag, or
inferred from it where a statement says so, and not observed live apart from
the lines recorded under [Submission](#submission) and
[partition tiers and preemption](#partition-tiers-and-preemption):

- One `info()` call prints it, with the format
  `"Job %u to start at %s%s%s a using %u processors on nodes %s in partition %s"`
  and the arguments job id, time text, `" on cluster "` or `""`, the cluster
  name or `""`, processor count, node list and partition name
  ([`src/api/allocate.c`, lines 641-647](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L641)).
  The `a` before `using` is a literal of the format string from 25.05.0 on;
  24.11 and older print the same line without it and without the cluster
  clause
  ([`src/api/allocate.c` at `slurm-24-11-0-1`, line 568](https://github.com/SchedMD/slurm/blob/slurm-24-11-0-1/src/api/allocate.c#L568)).
  The cluster clause appears only with `--clusters`, `SBATCH_CLUSTERS`,
  `SLURM_CLUSTERS` or a federation
  ([lines 632-639](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L632)).
- The line goes to stderr only, as `sbatch: <text>`
  ([`src/common/log.c`, lines 1413-1428](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/log.c#L1413));
  `sbatch` writes nothing to stdout with `--test-only`
  ([`src/sbatch/sbatch.c`, lines 282-293](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sbatch/sbatch.c#L282)).
  `--quiet` on the command line suppresses it
  ([lines 125-131](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sbatch/sbatch.c#L125)).
- The time text comes from `slurm_make_time_str`: `localtime_r` in the
  `sbatch` process and the format `%FT%T`, with no zone
  ([`src/common/parse_time.c`, lines 657-672 and 713-717](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/parse_time.c#L657)).
  It is the local time of the process that ran `sbatch`, the login node; the
  controller sends a raw time value (inferred). Other texts are `Unknown` (time 0 or
  infinite), `None` and a run of `#`
  ([lines 666-669 and 690-697](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/parse_time.c#L666)),
  and whatever `SLURM_TIME_FORMAT` selects in the environment of `sbatch`
  ([lines 674-688](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/parse_time.c#L674)).
  `preflight.sh` unsets `SLURM_*`, so the default applies, and `#SBATCH`
  lines cannot set it; `preflight.sh` pins no `TZ`, so the zone is that of
  the session.
- The node list is a ranged hostlist built by the controller, without spaces
  ([`src/slurmctld/job_scheduler.c`, line 4595](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4595)),
  and it can be empty
  ([`src/common/node_conf.c`, lines 219-232](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/node_conf.c#L219)).
- The partition field is always one name, the partition under test
  ([`src/slurmctld/job_scheduler.c`, line 4596](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4596)).
  With several partitions the controller walks them in priority-tier order and
  stops at the first one for which the test succeeds
  ([lines 4613-4616](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4613)
  and
  [4645-4657](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4645));
  the list is sorted by PriorityTier, with ties in an order the source does
  not specify
  ([`src/slurmctld/partition_mgr.c`, lines 736-741](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/partition_mgr.c#L736)).
  The estimate is that partition's, not the earliest start over the set. A
  drained or inactive listed partition can be replaced by its Alternate
  ([`src/slurmctld/job_mgr.c`, lines 6661-6691](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L6661)),
  so the name can be one the caller did not list.
- The start is the select plugin's estimate from running jobs plus a rough
  queue-delay term for pending jobs of no lower priority in the same
  partition, never earlier than the controller's current time (inferred)
  ([`src/slurmctld/job_scheduler.c`, lines 4537-4541](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4537)
  and
  [4590-4593](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L4590)).
  It is not the backfill plan.
- The job id in the line belongs to a temporary record that the controller
  creates and purges
  ([`src/slurmctld/job_mgr.c`, lines 4202-4205](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4202)
  and
  [4301-4304](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4301)):
  it is not a submitted job.
- A rejected or failed request prints `allocation failure: <text>` and exits 1
  ([`src/sbatch/sbatch.c`, lines 288-291](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sbatch/sbatch.c#L288)),
  after any `sbatch: error: <message>` lines from the controller's reply
  ([`src/slurmctld/proc_req.c`, lines 2516-2521](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L2516)).
- An exit 0 without an estimate line is possible in the client code
  ([`src/api/allocate.c`, line 631](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L631);
  [`src/slurmctld/proc_req.c`, lines 2528-2532](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L2528)),
  though the 25.11 controller does not appear to produce it for an ordinary
  single job
  ([`src/slurmctld/job_mgr.c`, lines 4298-4306](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4298)).
- Look-alikes: debug lines `JobId=N to start at ... on cluster ... using ...`
  with the prefix `sbatch: debug:`, printed only at `-vv`
  ([`src/api/allocate.c`, lines 294-297 and 317-323](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L294));
  a following `Preempts: 1,2` line, indented by two spaces
  ([lines 648-662](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L648));
  job_submit plugin messages, free text with the same `sbatch: ` prefix,
  printed before the estimate
  ([lines 626-629](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L626));
  and the heterogeneous form `Job N to start at TIME using N processors on NODES`
  ([lines 740-749](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/allocate.c#L740)),
  which `shk` never meets, because it refuses heterogeneous jobs.

### Jobs submitted to several partitions

`shk submit --partition P,P...` and the partition rules of `shk status`
depend on these. One [CPU job](#a-job-submitted-to-a-partition-set)
showed the list while pending and the run partition once started, in
`squeue`, `scontrol` and `sacct`. Two
[will-run tests](#submit-limits-for-a-partition-set) compared submit-limit
enforcement on `owners,gpu` and `owners`. The rest is
confirmed in the source at the same tag, or inferred from it where a statement
says so:

- `sbatch` documents a comma-separated partition list: the job starts in the
  partition offering the earliest initiation
  ([`doc/man/man1/sbatch.1`, lines 2111-2119](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/man/man1/sbatch.1#L2111)).
- The controller keeps the list for the life of the job and writes the run
  partition first in its own record
  ([`src/slurmctld/job_scheduler.c`, lines 5682-5708](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L5682)).
  What clients get is different: the job record sent to `squeue` and
  `scontrol` holds the single partition the job runs in for every job that is
  not pending, and the list only for a pending job
  ([`src/slurmctld/job_mgr.c`, lines 10611-10614](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L10611)).
  So `squeue %P`
  ([`src/squeue/print.c`, lines 125-134](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/squeue/print.c#L125))
  and `scontrol show job`
  ([`src/scontrol/info_job.c`, lines 406-407](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L406))
  print the list while pending and one partition once started.
- The order of a pending job's list is not the typed order: the parsed list
  is sorted by priority tier
  ([`src/slurmctld/partition_mgr.c`, lines 728-742](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/partition_mgr.c#L728)),
  and the string is often rebuilt in that order at submission
  ([`src/slurmctld/job_mgr.c`, lines 4460-4464](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4460))
  and again on later events.
- Accounting: the start message carries the list while the job is pending and
  the run partition once it is not
  ([`src/plugins/accounting_storage/slurmdbd/accounting_storage_slurmdbd.c`, lines 2663-2666](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/accounting_storage/slurmdbd/accounting_storage_slurmdbd.c#L2663)).
  The row is overwritten at start
  ([`src/plugins/accounting_storage/mysql/as_mysql_job.c`, lines 738-740 and 809-811](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/accounting_storage/mysql/as_mysql_job.c#L738);
  sent from
  [`src/slurmctld/node_scheduler.c`, lines 3037-3043](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/node_scheduler.c#L3037)),
  asynchronously (inferred), and `sacct` prints the stored value
  ([`src/sacct/print.c`, lines 1554-1558](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/sacct/print.c#L1554)).
  After a requeue the new row holds the list again, and the row of the
  earlier run keeps its run partition (inferred from
  [`src/slurmctld/job_mgr.c`, lines 16916-16921](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L16916)).
- A job that leaves pending without ever running (cancelled while pending)
  shows one partition name in `squeue` and `scontrol`, whichever the
  controller's pointer last named, not where anything ran (inferred from the
  same lines 10611-10614 of `job_mgr.c`), while its accounting row keeps the
  list: the completion message sends no partition
  ([`accounting_storage_slurmdbd.c`, from line 2763](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/accounting_storage/slurmdbd/accounting_storage_slurmdbd.c#L2763)).
- Array tasks are independent records, and different tasks of one array can
  start in different partitions
  ([`src/slurmctld/job_mgr.c`, lines 3596-3597](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L3596);
  [`src/slurmctld/job_scheduler.c`, lines 1561-1575](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L1561)).
  The pending remainder keeps the list (inferred: the split happens before
  the started task's string is rebuilt,
  [`src/slurmctld/node_scheduler.c`, lines 2929-2935](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/node_scheduler.c#L2929)).
  The `%M` throttle counts the running tasks on the meta record, whatever
  member they run in
  ([`src/slurmctld/job_mgr.c`, lines 16948-16982](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L16948);
  [`doc/html/job_array.shtml`, lines 44-47](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/html/job_array.shtml#L44)).
- `--dependency=singleton` compares user id and job name only
  ([`src/slurmctld/job_scheduler.c`, lines 258-279](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L258)).
  Job name and array handling have no partition-list rule
  (inferred: none was found on the multi-partition paths that were read).
- `squeue --partition P` prints a job when P equals any member of the job's
  partition text
  ([`src/squeue/print.c`, lines 3266-3294](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/squeue/print.c#L3266)),
  so a pending job with a list is one pending record in the `shk occupancy`
  reply of every member, and a started one counts only in its run partition.
- A requeued job keeps its whole list and is queued once per member again, so
  a requeued attempt can start on another member; the requeue resets its
  begin, submit and accrue times, not the list
  ([`src/slurmctld/job_scheduler.c`, lines 5682-5686](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L5682)
  and
  [719-723](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L719);
  [`src/slurmctld/job_mgr.c`, lines 16836-16866](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L16836)).
  Requeue is the job's own flag, not a partition property: Slurm requeues a
  job on its own only when its Requeue flag is set, except a forced requeue
  after a launch failure (`PrologFlags=ForceRequeueOnFail`)
  ([`src/slurmctld/job_mgr.c`, lines 17882-17890](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L17882)).
- The accounting state of a requeued attempt names its cause. A preempted
  requeueable attempt is `PREEMPTED`, and the job returns to pending
  ([`src/slurmctld/job_mgr.c`, lines 17976-17981](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L17976);
  [`src/interfaces/preempt.c`, lines 503-524](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/interfaces/preempt.c#L503));
  a job without Requeue that is preempted under `PreemptMode=REQUEUE` is
  killed and ends `PREEMPTED`
  ([`src/slurmctld/job_mgr.c`, lines 5310-5311](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L5310)).
  A node failure leaves a `NODE_FAIL` attempt, and a restart only when Requeue
  is set
  ([lines 3013-3039](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L3013)).
  `scontrol requeue` leaves a `REQUEUED` attempt and is refused for a job
  without Requeue, also for an administrator
  ([`src/slurmctld/proc_req.c`, line 4832](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L4832);
  [`src/slurmctld/job_mgr.c`, lines 17982-17986](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L17982)
  and
  [17885-17890](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L17885)).
- Under `PreemptType=preempt/partition_prio`, whether a running job can be
  preempted, and its PreemptMode and GraceTime, follow the partition it runs
  in, not its list: it is a candidate only when that partition's tier is below
  the preemptor's and its PreemptMode is not `OFF`, and only on nodes of the
  preemptor's partition
  ([`src/plugins/preempt/partition_prio/preempt_partition_prio.c`, lines 60-72, 95-101 and 134-150](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/preempt/partition_prio/preempt_partition_prio.c#L60);
  [`src/interfaces/preempt.c`, lines 179-181](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/interfaces/preempt.c#L179)).
  Under `preempt/qos` the job's QOS decides instead
  ([`src/plugins/preempt/qos/preempt_qos.c`, lines 65-79 and 133-157](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/preempt/qos/preempt_qos.c#L65);
  [`doc/html/qos.shtml`, lines 96-104](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/html/qos.shtml#L96)).
- There is no same-user or same-group exemption from preemption: the
  exemption test covers only whether the job is preemptable,
  `min_exempt_priority`, an expanding job and the accounting-policy exemption
  ([`src/interfaces/preempt.c`, lines 90-114](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/interfaces/preempt.c#L90);
  [`doc/html/preempt.shtml`, lines 233-265](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/html/preempt.shtml#L233)).
  A record pending in a higher-tier partition can therefore preempt the same
  user's jobs on the nodes the partitions share.
- The main scheduler queues one record per job and member, sorted by whether
  it can preempt, then reservation, PriorityTier and the job's priority in that
  partition, and starts the job in the first member, in that order, that can
  start it now; there is no earliest-start comparison across members
  ([`src/slurmctld/job_scheduler.c`, lines 2179-2320](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L2179)
  and
  [1505-1510](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L1505);
  [`doc/html/priority_multifactor.shtml`, lines 36-46](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/html/priority_multifactor.shtml#L36)).
  Backfill evaluates every job and member pair and by default may reserve
  resources in each, so a pending set can hold reservations in members it
  does not start in
  ([`doc/man/man5/slurm.conf.5`, lines 4335-4349](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/man/man5/slurm.conf.5#L4335);
  [`src/plugins/sched/backfill/backfill.c`, lines 3658 and 3993-4004](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/sched/backfill/backfill.c#L3658)).
- Submission checks: one nonexistent name rejects the whole submission
  (`Invalid partition name specified`,
  [`src/slurmctld/job_mgr.c`, lines 6611-6626](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L6611)).
  A listed partition that takes no submissions is dropped from the list or
  replaced by its Alternate
  ([lines 6661-6691](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L6661)).
  Limits of one listed partition (MaxTime, node counts, memory, AllowGroups,
  AllowAccounts, AllowQos) reject the whole submission under
  `EnforcePartLimits=ALL` and only exclude that partition under `ANY` or `NO`
  ([lines 6740-6814](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L6740)
  and
  [3868-3902](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L3868);
  [`doc/man/man5/slurm.conf.5`, lines 1443-1462](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/man/man5/slurm.conf.5#L1443));
  the AllowAccounts test at submission also needs enforced associations.
  Partition-specific associations that differ between the listed partitions
  reject it
  ([`src/slurmctld/job_mgr.c`, lines 1198-1213](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L1198)),
  and association or QOS limits of any listed partition can reject it
  ([`src/slurmctld/acct_policy.c`, lines 3664-3665](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L3664)).
- Submit limits: the association and QOS check runs for every listed
  partition when the job is created, independent of `EnforcePartLimits`,
  whenever `AccountingStorageEnforce` includes limits
  ([`src/slurmctld/job_mgr.c`, lines 7491-7505](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L7491)),
  and each array task counts as one job for MaxSubmitJobsPerUser and
  MaxSubmitJobsPerAccount
  ([`src/slurmctld/acct_policy.c`, lines 3278-3279](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L3278)
  and
  [2049-2094](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L2049)).
  While pending, the job counts as submitted in the QOS of every listed
  partition; at its start the count stays only in the run partition's
  ([lines 974-1006](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L974)
  and
  [1025-1060](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L1025)),
  and its running TRES count only in the job QOS and the run partition's QOS
  ([lines 5258-5295](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L5258)).
  `sbatch --test-only` (`shk submit --preflight`) runs the site's job_submit
  plugin and these checks, the array task count included, before its will-run
  branch
  ([`src/slurmctld/proc_req.c`, lines 2476-2485](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L2476);
  [`src/slurmctld/job_mgr.c`, lines 4202-4205](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4202)).
  The [paired will-run tests](#submit-limits-for-a-partition-set) observed a
  per-user submit refusal for `owners,gpu` and acceptance for `owners`. A live
  update to `normal,bigmem` also returned `Job violates accounting/QOS policy`
  ([job updates in place](#job-updates-in-place)).

### Node records and GPU models

`shk resources --summary` reads the `GPU_SKU:` and `CLASS:` features of node
records, and `shk allocation` reports `gpu_sku_candidates` from them. Confirmed
in the source at the same tag, or inferred from it where a statement says so,
and not observed live:

- `scontrol show node NAME --oneliner` prints, in this order,
  `AvailableFeatures`, `ActiveFeatures`, `Gres`, later `CfgTRES` and
  `AllocTRES`
  ([`src/api/node_info.c`, lines 236-258 and 404-410](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/node_info.c#L236));
  `GresUsed` only with details. With glibc an unset string among the first
  four prints as `(null)`, an inference from the C library rather than from
  Slurm's source.
- `Gres` is one comma-separated element per GPU type, `gpu:TYPE:COUNT` with an
  optional `(S:...)` socket suffix, or `gpu:COUNT` when untyped
  ([`src/interfaces/gres.c`, lines 4825-4960](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/interfaces/gres.c#L4825)).
  `CfgTRES` has `gres/gpu=N` for all GPUs and `gres/gpu:TYPE=N` only for the
  typed TRES the site tracks
  ([`src/slurmctld/controller.c`, lines 3198-3223](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/controller.c#L3198)),
  so it need not list every type (inferred).
- Node features are free administrator strings with no link to GRES types in
  the source (inferred from the files that were read)
  ([`doc/man/man5/slurm.conf.5`, lines 7118-7130](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/man/man5/slurm.conf.5#L7118)).
  `GPU_SKU:<model>` is a Sherlock convention, and `CLASS:` is the prefix that
  `--by class` assumes.
- A MIG device is an ordinary `gpu` GRES whose type is optional and
  site-chosen; the documented example type is `a100_3g.20gb`
  ([`doc/html/gres.shtml`, lines 654-669](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/html/gres.shtml#L654)).
  The node record has no MIG field. Sherlock's feature inventory in
  [the policy guide](../sherlock-policy.md) lists a MIG slice as
  `A30_MIG-1g.6gb`.
- A job record without details has `NodeList` and a job-wide `AllocTRES`
  only: no per-node GPU split, no device index and no UUID
  ([`src/scontrol/info_job.c`, lines 508-515 and 556-561](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L508)).
  The index printed with details is a position in a bitmap, not a device
  UUID.

### Job updates

`shk update` depends on these. Confirmed in the source at the same tag, or
inferred from it where a statement says so, and not observed live apart from
what [job updates in place](#job-updates-in-place) records:

- One update is not atomic. The controller commits the keys of a request one
  at a time, in a fixed order whatever their order on the command line:
  ArrayTaskThrottle
  ([`src/slurmctld/job_mgr.c`, lines 12692-12698](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L12692)),
  Partition
  ([lines 13680-13690](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13680)),
  TimeLimit
  ([lines 13966-13990](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13966)),
  Features
  ([lines 14410-14416](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14410))
  and Prefer
  ([lines 14462-14468](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14462)),
  then runs `job_limits_check` on the modified job
  ([line 15062](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15062)).
  A failure jumps to the end of the function, which rolls nothing back
  ([lines 15320-15368](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15320)),
  so the keys committed before it stay applied. The throttle is stored before
  the job_submit modify hook runs
  ([lines 12738-12740](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L12738))
  and before the checks that return early, so it survives even their
  rejection.
- `JobId=<ArrayJobId>` updates the meta record and then, separately, every
  split record still in the controller, finished ones included
  ([lines 15526-15555](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15526)).
  The reply groups the per-record results by return code and keeps the first
  message of each group
  ([lines 649-650](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L649)
  and
  [779-790](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L779)).
  `scontrol` prints a failed group as `N_1-3,7: <error>` on stderr and a
  successful group's message on stdout, and exits 1 when any group failed
  ([`src/scontrol/update_job.c`, lines 1139-1174](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/update_job.c#L1139));
  its exit status is 0 or 1 only
  ([`src/scontrol/scontrol.c`, line 72](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/scontrol.c#L72)).
- A split record has no array records and skips the throttle, so a finished
  one returns `Job has already finished`
  ([`src/slurmctld/job_mgr.c`, lines 12692-12715](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L12692)):
  a throttle update exits 1 while finished split records are still in the
  controller (until MinJobAge expires), although the meta record stored the
  new throttle. Every record of an array, the meta record and each split
  record, prints the meta record's current throttle as `ArrayTaskThrottle=M`
  after `ArrayTaskId` when it is not 0, and no such field without a limit
  ([`src/scontrol/info_job.c`, lines 180-193](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L180);
  [`src/slurmctld/job_mgr.c`, lines 10536-10548](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L10536)).
- ArrayTaskThrottle is accepted only on an ArrayJobId: a regular job, a split
  task addressed by its own id and a hetjob get
  `Update of ArrayTaskThrottle is only allowed on ArrayJobId` with
  `Requested operation not supported on this system`, and nothing changes
  ([lines 15511-15523](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15511)
  and
  [15395-15398](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15395)).
  The owner may raise or lower it, and it is stored whether the meta record is
  pending, running or finished; the value is not compared with the old one or
  with any limit
  ([lines 12692-12709](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L12692)),
  and 0 removes the limit
  ([`doc/man/man1/scontrol.1`, lines 935-938](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/doc/man/man1/scontrol.1#L935)).
- The modify hook of the job_submit plugins runs on every update, once per
  record of an array, before the field checks. It can reject the update or
  rewrite the requested values, and its message reaches the client
  ([`src/interfaces/job_submit.c`, lines 220-244](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/interfaces/job_submit.c#L220);
  [`src/plugins/job_submit/lua/job_submit_lua.c`, lines 1475-1525](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/plugins/job_submit/lua/job_submit_lua.c#L1475)).
  It is not called for a finished record, and a Lua runtime error lets the
  update proceed. The message of a reply that is not an array reply is printed
  on stderr as `scontrol: error: <text>`, also on success
  ([`src/common/slurm_protocol_pack.c`, lines 8358-8369](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/slurm_protocol_pack.c#L8358)).
- After the keys are committed, `job_limits_check` can still return
  `Requested partition configuration not available now` or a QOS threshold
  error with every change kept, while a time limit above the partition's
  MaxTime, a node-count limit or a DOWN partition returns success and leaves
  the job pending
  ([`src/slurmctld/job_mgr.c`, lines 15062-15082](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15062)).
- When no reply is decoded, after a connection or timeout failure, the reply
  type stays unset, and `scontrol` prints
  `Unexpected message received for job N` and exits 1, whether or not the
  request reached the controller
  ([`src/api/update_config.c`, lines 88-124](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/update_config.c#L88);
  [`src/common/slurm_protocol_defs.h`, lines 363-373](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/slurm_protocol_defs.h#L363)).
- TimeLimit: the owner may decrease it in PENDING, RUNNING or SUSPENDED state.
  A finished job, or one whose preemption has started, gets
  `Job has already finished`; a value below the effective TimeMin gets error
  2124, `Invalid time-min specification (exceeds job's time or other limits)`;
  an equal value is a successful no-op
  ([`src/slurmctld/job_mgr.c`, lines 13966-13990](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13966);
  [`src/common/slurm_errno.c`, lines 672-673](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/slurm_errno.c#L672)).
  An increase is accepted for a PENDING job up to the MaxTime of its partition
  and refused otherwise (`Access/permission denied`)
  ([`src/slurmctld/job_mgr.c`, lines 14018-14034](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14018)),
  so refusing a pending increase is `shk` policy, not a Slurm certainty.
  Neither partition MaxTime nor QOS MaxWall can reject a decrease that only
  touches TimeLimit: the limit check that can fail runs only when the
  partition, QOS or account changes
  ([lines 13532-13561](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13532)).
- A decrease below a RUNNING job's elapsed time does not end the job inside
  the request: its end time is moved and clamped to the present
  ([lines 13997-14008](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13997)),
  and the periodic time-limit pass, every 30 s, ends it as TIMEOUT once the end
  time plus OverTimeLimit has passed
  ([lines 9459-9476](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L9459);
  [`src/slurmctld/controller.c`, lines 2848-2853](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/controller.c#L2848)).
- `scontrol` reads `TimeLimit=+N`, `TimeLimit=-N`, `TimeLimit+=N` and
  `TimeLimit-=N` as relative changes computed in the client, so
  `TimeLimit=-1` means one minute less; a plain number is minutes
  ([`src/scontrol/update_job.c`, lines 586-593 and 672-683](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/update_job.c#L586)).
  `scontrol show job` prints TimeLimit as `Partition_Limit`, `UNLIMITED`,
  `D-HH:MM:SS` or `HH:MM:SS` with seconds `00`, and TimeMin the same way or
  `N/A` when unset
  ([`src/scontrol/info_job.c`, lines 297-308](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L297);
  [`src/common/parse_time.c`, lines 820-843](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/parse_time.c#L820)).
- Partition: a real change needs a PENDING record
  (`Job is no longer pending execution`), and a byte-identical value is a
  successful no-op, compared as a string, so the same set in another order is
  a real change
  ([`src/slurmctld/job_mgr.c`, lines 12834-12841](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L12834)).
  The parsed list is sorted by PriorityTier
  ([`src/slurmctld/partition_mgr.c`, lines 729-741](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/partition_mgr.c#L729)),
  and the stored string is rebuilt from it at commit
  ([`src/slurmctld/job_mgr.c`, lines 13680-13690](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13680)).
  A member that takes no submissions (DRAIN, INACTIVE) is replaced by its
  Alternate, with no new sort or deduplication, or dropped while the request
  still succeeds
  ([lines 6647-6690](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L6647)).
- An update leaves Requeue, the dependency (`singleton`, `afterok`) and the
  begin time alone unless the request names them: each changes only in its
  own block
  ([lines 14113-14117](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14113),
  [14914](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14914)
  and
  [14971](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14971)).
  A partition change can re-resolve the job's association where
  partition-specific associations exist. A held job stays held: the priority
  changes only with `Priority=`
  ([line 14119](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14119)),
  and a user or administrator hold keeps its Reason, while a successful update
  can reset the Reason of other jobs to None
  ([lines 15083-15101](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L15083)).
- A job's GRES request (its GPUs) is checked again only when a GRES or task
  field is itself updated
  ([lines 13217-13221](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13217)),
  never against new partitions, so a GPU job moved to a partition without GPUs
  is accepted and then pends; for a single partition the scheduler marks such
  a job `BadConstraints` with priority 0
  ([`src/slurmctld/job_scheduler.c`, lines 2012-2023](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L2012))
  (inferred: the select plugin's verdict on a GRES mismatch was not traced).
- Under `AccountingStorageEnforce=limits` without
  `PriorityFlags=ACCRUE_ALWAYS`, any real partition change, a reordered list
  included, zeroes the job's accrue time
  ([`src/slurmctld/job_mgr.c`, lines 13626-13632](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L13626);
  [`src/slurmctld/acct_policy.c`, lines 5118-5170](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L5118)).
  The next scheduler pass sets it again, to the begin time without an accrue
  limit and to the present where `MaxJobsAccrue` or `GrpJobsAccrue` applies
  ([lines 4864-4873](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/acct_policy.c#L4864);
  [`src/slurmctld/job_scheduler.c`, lines 681-687](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L681)),
  so the age factor of the job's priority dips until then, or restarts.
- `Features=` and `Prefer=` are separate keys. There is no `Constraint` key:
  `scontrol` answers it with `Update of this parameter is not supported` and
  sends nothing
  ([`src/scontrol/update_job.c`, lines 999-1004 and 1084-1090](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/update_job.c#L999)).
  The value is the raw text after the first `=` of one argv element
  ([lines 586-593](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/update_job.c#L586)).
  A changed value needs a PENDING record, and an identical one is a successful
  no-op
  ([`src/slurmctld/job_mgr.c`, lines 14410-14416 and 14462-14468](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L14410)).
  Slurm stores `,` as `&`
  ([`src/slurmctld/job_scheduler.c`, lines 5125-5127](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L5125)),
  and each value takes at most 1024 bytes
  ([`src/slurmctld/job_mgr.c`, lines 7851-7862](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L7851)).
- Feature names are checked against the features of every node in the
  cluster, whatever the job's partitions and the user's access
  ([`src/slurmctld/job_scheduler.c`, lines 5632-5653](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L5632);
  [`src/common/node_features.c`, lines 141-178](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/node_features.c#L141)),
  so a name that no node of the job's partitions has is accepted, and the
  scheduler finds no node for the job
  ([`src/slurmctld/node_scheduler.c`, lines 4089-4096](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/node_scheduler.c#L4089)).
- A job with a Prefer is tried first with the Prefer alone, not with Prefer
  and Features together, and then with Features
  ([`src/slurmctld/job_scheduler.c`, lines 1105-1117 and 1120-1138](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L1105)).
- `scontrol show job` prints the stored Features of a PENDING record, with `,`
  already `&`, and `Prefer=` only when one is set
  ([`src/scontrol/info_job.c`, lines 711 and 722-724](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scontrol/info_job.c#L711));
  unset Features print as `Features=(null)`, an inference from the C library.
  For a record that is not pending it prints the expression in use, which can
  be the Prefer, and no Prefer
  ([`src/slurmctld/job_mgr.c`, lines 11132-11138](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L11132)).

### Cancelling array elements

`shk cancel --job-id` depends on these. Confirmed in the source at the same tag.
"Seen in the lab" marks what an isolated Slurm 25.11.9 cluster (one controller,
slurmdbd, three nodes) also showed. Sherlock showed what
[held arrays](#cancelling-elements-of-a-held-array) can show: the request and
its line per list or per own record, the bits that leave the array record, the
missing rows and the elements another array waits for.

- `scancel --ctld` sends one request, which the controller filters and executes
  under one job write lock
  ([`src/slurmctld/proc_req.c`, lines 5831-5857](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/proc_req.c#L5831)).
  Per record it compares the job name exactly, the base state
  (`job_state & JOB_STATE_BASE`) and the user id, after an answer for a record
  that has finished
  ([`src/slurmctld/job_mgr.c`, lines 4650-4678 and 4766-4786](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L4650)).
  It has no filter for the Comment or for Restarts. In the lab, 3557 requests
  against arrays whose elements were starting killed no element that had
  started and none outside the request.
- The client takes that path only without `--sibling`, a step and a job id
  above 0x03FFFFFF; otherwise it filters a snapshot and signals job by job
  ([`src/scancel/scancel.c`, lines 344-357](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scancel/scancel.c#L344)).
  Seen in the lab: without `--ctld`, `--state=PENDING` killed an element that
  had started since the snapshot.
- `N_[LIST]` selects an element by its own record, else by its bit in the array
  record
  ([`src/slurmctld/job_mgr.c`, lines 2465-2484](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L2465)).
  The array record loses only the listed bits; with none left it becomes
  CANCELLED, with start and end set to the time of the request
  ([lines 5512-5576](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L5512)),
  and prints `ArrayTaskId=4294967294`. While bits are left, nothing of the
  removed elements is written to accounting. Seen in the lab: no record, and no
  row of any kind, then or later, for an index removed that way.
- Base state PENDING includes a requeued element, and one whose requeue is
  still completing (`JobState=COMPLETING`): the request makes it
  CANCELLED and COMPLETING while its old processes are being ended
  ([lines 5251-5260](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L5251)).
  Seen in the lab.
- `scancel` exits 0 whatever was cancelled; with `--verbose` it names every
  listed element on stderr, as `Terminating job N_[LIST]` (out of the array
  record), `Terminating job N_k` (its own record) or
  `Kill job error on job id ID: MESSAGE`
  ([`src/scancel/scancel.c`, lines 263-315](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/scancel/scancel.c#L263)).
  A lost reply prints `Unable to signal jobs: Operation not permitted` and exits
  1, executed or not: the client returns the result of a comparison
  ([`src/api/cancel.c`, lines 115-120](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/api/cancel.c#L115)).
  Seen in the lab: a request whose client had given up ran when the stopped
  controller went on.
- Every path that takes a started job without a burst buffer back to PENDING
  raises Restarts under the same lock
  ([`src/slurmctld/job_mgr.c`, line 17995](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_mgr.c#L17995),
  and lines 3047, 6189 and 19064), and an element is split from the array
  record before it starts
  ([`src/slurmctld/node_scheduler.c`, line 2935](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/node_scheduler.c#L2935));
  no code sets a bit of the array record again.
- The request does not schedule a state save; the full save is due every 300 s
  ([`src/slurmctld/slurmctld.h`, line 93](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/slurmctld.h#L93)).
  Seen in the lab: after `kill -9` of the controller before a save, cancelled
  indices were pending again, and an element that had started ran a second time
  with Restarts=0 and one accounting row.
- A dependency on an element is lifted when the controller finds neither a
  record nor a bit of it
  ([`src/slurmctld/job_scheduler.c`, lines 3307-3322](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L3307)).
  Seen in the lab: jobs with `afterok`, `afternotok` and `after` on an index
  removed from the array record ran at once; `afterok` on a cancelled element
  with its own record became `DependencyNeverSatisfied`. An `aftercorr` partner
  of a removed index waits until the whole array has ended and fails then if it
  has a record of its own; one that shares its array's record keeps its
  dependency, which is lifted when the controller drops the array (inferred from
  [lines 3197-3221](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmctld/job_scheduler.c#L3197),
  the failure seen in the lab).
- `squeue` without `--array` folds pending elements of one array into one row
  and shows the dependency of that row
  ([`src/squeue/print.c`, lines 259-304](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/squeue/print.c#L259)).
  Seen in the lab.
- slurmdbd refuses a wide window only without a job list
  ([`src/slurmdbd/proc_req.c`, lines 1097-1099](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/slurmdbd/proc_req.c#L1097)),
  so `sacct --jobs=N` without `-S` reads every attempt.
- `scontrol requeue N` accepts an emptied array record. Seen in the lab: it ran
  the job script once more, without a task id.
- The functions of this path are the same in 25.05.2, 25.05.9, 25.11.0, 25.11.4,
  25.11.8 and 25.11.9, apart from an AdminComment argument. When a split (a start or a hold) leaves
  one index in an array record, 25.05 turns that record into the element `N_k`
  with `JobId=N` at once, so its line reads `Terminating job N_k`; 25.11 does so
  only when that index starts. The split of a pending array that waits with
  `aftercorr` did so at once on 25.11.9
  ([seen on Sherlock](#a-held-array-that-waits-for-another)). A controller accepts the protocol of its own
  series and of three older ones
  ([`src/common/slurm_protocol_pack.c`, lines 214-222](https://github.com/SchedMD/slurm/blob/slurm-25-11-9-1/src/common/slurm_protocol_pack.c#L214)),
  so a 25.11 client is answered only by 25.11 or newer.
