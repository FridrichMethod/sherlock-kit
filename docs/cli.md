# Command reference

This is the reference for the `shk` commands, their JSON replies, the project
configuration and the exit codes. `shk <command> --help` is the authoritative
flag list. [Installation and connection](install.md) covers setup; the
[design guide](design.md) explains why the commands behave as they do.

- [Synopsis](#synopsis)
- [Output](#output)
- [Exit codes](#exit-codes)
- [Configuration](#configuration)
- [Sites](#sites): Sherlock and Marlowe
- Jobs: [submit](#submit), [status](#status), [wait](#wait),
  [cancel](#cancel), [update](#update),
  [occupancy](#occupancy)
- Capacity: [resources](#resources), [resource summary](#resource-summary)
- Accounting: [usage](#usage), Marlowe only
- Inside a job: [allocation](#allocation),
  [release and requeue](#release-and-requeue),
  [controllers inside a job](#controllers-inside-a-job)
- Commands on the cluster: [exec](#exec), outside the JSON replies
- Data: [push](#push), [pull](#pull), [manifest](#manifest)
- Setup: [doctor](#doctor), [rules and install-skill](#rules-and-install-skill)

## Synopsis

```text
shk [--project-dir DIR] [--executor auto|ssh|local] [--site sherlock|marlowe] <command>
shk --version
shk doctor [--remote]
shk rules {workstation,cluster}
shk install-skill --project DIR [--client claude|codex|all] [--rules workstation|cluster] [--check] [--force]
shk occupancy --partition P [--partition P ...]
shk submit --task T [--campaign C] --script FILE --partition P[,P...] --cpus N [--cpu-thread-budget [N]] --mem SIZE --time DUR
           [--gpus N] [--tasks N] [--array N[%M]] [--constraint X] [--prefer X] [--signal S] [--requeue|--no-requeue]
           [--after-ok JOBID ...] [--after-corr JOBID ...] [--run-dir PATH] [--courtesy-ack] [--resubmit REASON] [--submission-token TOKEN] [--hold] [--dry-run|--preflight]
shk resources --partition P [--partition P ...]
              [--summary [--by sku|class ...] [--shape NAME:cpus=N,mem=SIZE[,gpus=N] ...]]
shk usage --start YYYY-MM-DD [--end YYYY-MM-DD]
shk --executor local allocation --pid PID --job-id N_OR_N_TASK [--step-id NUMERIC_STEP] [--hostlist EXPRESSION [--hostlist EXPRESSION ...]]
shk release --job-id ID --expect-name NAME --expect-token TOKEN
shk requeue --self --expect-name NAME [--expect-token TOKEN]
shk update --job-id N --expect-name NAME [--expect-token TOKEN]
           (--time DUR | --partition P[,P...] | --throttle M | [--constraint X] [--prefer X])
shk status (--task T [--task T ...] [--campaign C [--campaign C ...]] [--run-dir PATH [--run-dir PATH ...]] | --name NAME [--name NAME ...] | --all | --job-id ID [--job-id ID ...])
           [--since DAYS] [--details]
           (--campaign once for every --task, or once per --task; --run-dir once per --task, or not at all)
shk wait (--task T [--task T ...] [--campaign C [--campaign C ...]] [--run-dir PATH [--run-dir PATH ...]] | --name NAME [--name NAME ...] | --all)
         [--since DAYS] --timeout DUR [--interval DUR] [--max-pending DUR] [--wake-on EVENT [--wake-on EVENT ...]]
shk cancel (--task T [--campaign C] | --name NAME)
shk cancel --job-id N --expect-name NAME --expect-token TOKEN --indices LIST --pending [--never-started] [--dry-run]
shk push LOCAL REMOTE [--anywhere]
shk pull REMOTE LOCAL [--validate NAME] [--replace]
shk manifest DIR
shk exec [--timeout DUR] [-- CMD [ARG ...]]
```

## Output

- Operational results print one JSON document with `schema_version: 1` on
  stdout; `rules`, `--version` and help print text, and usage errors print
  text on stderr (exit 2). The `invalid_range` error of `usage` is exit 2 as
  well, but it is checked after the arguments parse and prints the JSON error
  document on stdout.
- `exec` is the one command outside the JSON replies: stdout carries the
  output of the command it runs, and `shk` adds nothing to it; see
  [exec](#exec).
- `submit`, `status`, `cancel`, `occupancy`, `resources` and
  `usage` report
  `next_check_after`, 60 s after they ran; `wait` reports that of its last
  read.
- Errors print `{"ok": false, "error": TOKEN, "message": ..., "hint": ...}`.
- A reply from a site other than Sherlock adds `"site": NAME` directly after
  `executor`; see [replies and hints off Sherlock](#replies-and-hints-off-sherlock).
- Do not wrap `shk` in an outer timeout shorter than its own
  (`command_timeout`, `transfer_timeout`): if `shk` itself is killed, a
  mutation in flight is outcome unknown without an exit 5 reply, and a transfer
  may still be running.

## Exit codes

Every command except `exec` exits with one of these codes; `exec` exits with
the status of the command it runs, or with 124, 137, 255 or 2 as
[its exit statuses](#exit-statuses-and-streams) say.

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | local error: configuration, spec, verification, validator, malformed reply, failed remote read (`malformed_read`); this includes `site_mismatch`, a Marlowe `submit` or `usage` without `account` (`config_required`) and `account_not_found` (the configured account is not one of the caller's associations) |
| 2 | usage error; also the `invalid_range` of `usage` |
| 3 | refused, and nothing was submitted, cancelled, released, requeued or updated: live duplicate, finished task without `--resubmit`, missing `--courtesy-ack`, an `#SBATCH` directive `shk` owns, an incompatible partition list (`partitions_incompatible`), an `update` to a borrowed partition (`borrowed_not_allowed`), a remote guard that stopped before `sbatch`, `scancel` or `scontrol` ran, a `cancel --job-id` whose elements cannot be matched exactly, a `--preflight` request that Slurm rejects, push or pull on Sherlock; on Marlowe also a plain `submit` that Slurm's test rejects (the preflight reply, nothing staged) and push or pull on Marlowe (`transfer_on_marlowe`); `no_rates` (`usage` on a site without a packaged rate table, decided before any remote call) |
| 4 | SSH transport or master check unavailable: `auth_required` (ask the user to open the master); `unavailable` with a local permission denial (check the sandbox; request per-command approval in Codex); `unavailable` with a `~/.ssh/config` hint (fix the client config); other `unavailable` or `timeout`, hint `run shk doctor` (run it, retry once after a minute, then stop), on Marlowe `run shk --site marlowe doctor` |
| 5 | outcome unknown after a dispatched mutation: `sbatch` ran without printing a strict job id (its exit code and stderr are in `detail`, and the staged script, spec and stderr are kept), `scancel` exited nonzero, `scontrol` exited nonzero in `release` or `requeue`, the re-read after `scontrol update` in `update` failed or does not show the requested value on every record (whatever `scontrol` returned), an element that `cancel --job-id` dispatched has no confirmed result, or the reply was lost. Run the `shk` command in the reply's `next`, not before the time it names (at least 60 s) |
| 6 | status ok, but the newest job of a requested name has an anomaly; `wait` ends there with outcome `anomaly` |

## Configuration

`[tool.sherlock-kit]` in `pyproject.toml`, else the top level of
`sherlock-kit.toml`, found with `--project-dir DIR` (exactly that directory) or
in the nearest directory at or above the working directory that has one.
Unknown keys are errors; nothing secret belongs here.

```toml
[tool.sherlock-kit]
project = "demo"
remote_root = "/scratch/users/USER/demo"

[tool.sherlock-kit.validators]
bundle = ["python", "-m", "demo.validate_bundle"]
```

| Key | Default | Used by |
|---|---|---|
| `site` | `sherlock`; `sherlock` or `marlowe` | every command that reaches a cluster; see [Sites](#sites) |
| `project` | none; `^[a-z0-9][a-z0-9-]{0,23}$` | `submit`, `status --task`, `wait --task`, `cancel --task`; `status --all` and `wait --all` list only this project's names |
| `remote_root` | none; absolute, no `..` | `submit` (default run directories, also for `status` and `wait`), `push` (unless `--anywhere`) |
| `account` | none; Marlowe only, fully matching `marlowe-[a-z]+[0-9]+` | `submit` on Marlowe, required there (`--account=` in the argv); `usage`, required |
| `control_host` | `sherlock-plain`; on Marlowe `marlowe-plain` | every remote call |
| `data_host` | `sherlock-dtn`; on Marlowe `marlowe-plain` | `push`, `pull` |
| `connect_timeout`, `command_timeout`, `transfer_timeout` | 15, 60, 3600 s | ssh and rsync |
| `cpu_thread_budget` | none (off); positive integer, at most `--cpus` | `submit` numerical thread defaults per task, overridden by `--cpu-thread-budget`; see [CPU thread budgets](cpu-threads.md) |
| `[tool.sherlock-kit.validators]` | none; `NAME = ["argv", ...]` | `pull --validate NAME` runs argv plus the stage directory, only from a configuration file you own |

These are `config_invalid` (exit 1):

- a `site` other than `sherlock` or `marlowe`;
- `account` in a Sherlock configuration ("account is set, but site sherlock
  takes no account");
- an `account` that does not fully match `marlowe-[a-z]+[0-9]+`, which
  refuses `marlowe-users` and every suffixed account;
- a `control_host` or `data_host` that is a default alias of the other site,
  such as `sherlock-dtn` in a Marlowe configuration or `marlowe-plain` in a
  Sherlock one: a copied table would otherwise talk to the other cluster;
- on Sherlock, equal `control_host` and `data_host` (Marlowe's two hosts
  default to one alias).

The hint of an unknown key lists every allowed key. A project sets its site,
account, hosts, remote root and the other keys above; partitions, QOS,
account patterns, Slurm paths, the on-cluster test, the rules and the skill
are package data that no configuration changes.

`doctor`, `rules` and `occupancy` work without a configuration. On Sherlock
(`sh<N>-ln<N>` login nodes, `SLURM_CLUSTER_NAME=sherlock`, a compute node inside a
job, or `SHK_EXECUTOR=local`) the same programs run locally and `push` and `pull`
are refused. On Marlowe they run locally where Marlowe's Slurm configuration
file (`/cm/shared/apps/slurm/var/etc/slurm/slurm.conf`) exists, that is on a
Marlowe login or compute node, and `push` and `pull` are refused there (exit 3
`transfer_on_marlowe`). That test chooses the executor for the selected site,
never the site: on a Marlowe login or compute node, a command without
`--site marlowe` and without a Marlowe configuration is a Sherlock command.
With `--executor local` or `SHK_EXECUTOR=local` such a command is exit 1
`site_mismatch`, whose hint names `--site marlowe`: a forced local executor
on a machine of another site would read that site's Slurm. `requeue --self`
and `allocation`, which need the local executor, run that check before they
refuse another executor, so on a Marlowe node without `--site marlowe` they
too are exit 1 `site_mismatch` (on a workstation they stay exit 3
`self_only` and `local_only`). Without a forced local executor every other
such command takes the ssh executor and, with no master on that node, is
exit 4 naming `sherlock-plain`: inside a Marlowe job that means that
`--site marlowe` is missing, not that a login is needed.

## Sites

`shk` ships two sites as package data: `sherlock`, the default, and
`marlowe`. A command that can reach a cluster takes its site from
`--site NAME`, else from the `site` key of the configuration it found, else
`sherlock`. No environment variable selects a site, and one configuration
names one site.

- A `--site` that names another site than the configuration found (one
  without `site` is Sherlock's) is exit 1 `site_mismatch`, before any remote
  call and for a dry run too. The message names that configuration; the hint
  says to pass `--project-dir DIR`, where DIR holds a configuration with the
  flagged site, or to drop `--site`.
- Without a configuration `--site` alone decides, so
  `shk --site marlowe doctor` checks the Marlowe master.
- `rules` and `install-skill` take the site from `--site` alone (default
  `sherlock`) and never read a configuration: in a Marlowe project
  `shk rules cluster` prints the Sherlock rules and
  `shk --site marlowe rules cluster` the Marlowe ones.
- `exec` runs on a site other than Sherlock only when `--site` names it: in
  a Marlowe project a plain `shk exec` is `site_required`; see
  [exec sites and executors](#exec-sites-and-executors).

What the site sets:

| | Sherlock | Marlowe |
|---|---|---|
| Default `control_host`, `data_host` | `sherlock-plain`, `sherlock-dtn` | `marlowe-plain` for both: rsync goes through a login node |
| `account` | refused | required by `submit`, dry run included, and by `usage` |
| Partition table | `data/partitions.json` | `data/partitions-marlowe.json`: `preempt` only |
| Rate table | none: `usage` is exit 3 `no_rates` | `data/rates-marlowe.json`, read by `usage` |
| Slurm clients | on the login `PATH` | `/cm/shared/apps/slurm/current/bin` appended to `PATH`, `SLURM_CONF` set |
| Local executor | an `sh<N>-ln<N>` login node, `SLURM_CLUSTER_NAME=sherlock`, or an `sh<N>-` compute node inside a job | Marlowe's Slurm configuration file exists on the machine |
| Before a submit is staged | nothing | Slurm's test, `sbatch --test-only` |
| `doctor --remote` | `site_instructions` for `/etc/agents/AGENTS.md` | no instructions file |
| Rules and skill | `workstation.md`, `cluster.md`; `sherlock-kit` | `marlowe-workstation.md`, `marlowe-cluster.md`; `sherlock-kit-marlowe` |

The [design guide](design.md#sites) explains these choices, and
[Installation and connection](install.md#marlowe) covers the `marlowe-plain`
alias, a project on both clusters and `shk` on a Marlowe login node.

### Replies and hints off Sherlock

For a site other than Sherlock:

- Every reply that prints `executor` adds `"site": "marlowe"` directly after
  it: both `status` forms, `wait`, the `submitted` and preflight replies of
  `submit`, `cancel`, every reply of `cancel --job-id` that lists elements,
  `occupancy`, `resources`, `usage`, `release`, `requeue`, `update` and
  `allocation`; `doctor` adds it after `executor`
  at the top level and in `remote`. A reply that prints `executor` without
  `site` came from Sherlock.
- The `dry_run` reply of `submit`, the `pushed`, `pulled` and
  `already_present` replies and the exit 5 reply of the other commands print
  neither. Error replies carry no `site` either, except
  the errors of `status --details` (a failed read, a selected name none of
  whose rows parse) and the replies of `cancel --job-id` that list elements,
  which keep the read's `executor` and `site`.
- The `shk` commands that hints name carry the selector, as in
  `run shk --site marlowe doctor`,
  `wait; check shk --site marlowe status at most once per 60 s` and
  `wait at least 60 s, then run shk --site marlowe status; never resubmit blind`,
  and messages name the site (`ACTION: Marlowe unreachable.`,
  `REMOTE is not a directory on Marlowe`).
- The exit 5 `next` is one replayable argv that carries the selector:
  `shk --project-dir DIR --site marlowe --executor KIND status SELECTOR (not before T)`,
  with `cancel --job-id N ... --indices LIST --pending --dry-run` in place of
  `status SELECTOR` for `cancel --job-id`.

Sherlock's replies, hints and `next` are those of a kit without sites.

## `submit`

`submit` submits one logical task. Without `--dry-run` or `--preflight` it makes
one read call and then at most one mutation call. On Marlowe a second read
call, Slurm's test of the request, comes between them; see
[submit on Marlowe](#submit-on-marlowe).

### Job names and states

The job name is `shk.<project>.<task slug>.<hash>` of project, campaign and
task, so every retry of a task reuses it. One read call (`squeue` and the last
30 days of `sacct`) decides the state of the name:

- `live`: always refused.
- `done` or `failed`: refused unless `--resubmit REASON`.
- `new`, or `stale` (spec files in the run directory but no Slurm rows):
  submitted; `stale` is submitted like `new`.

Then one mutation call stages the script under `<run-dir>/.shk/` and runs
`sbatch`.

### Acceptance and outcome unknown

The submission is accepted only when the stdout of `sbatch` is, trailing
newlines aside, one line holding a strict job id, `N` or `N;CLUSTER` with N a
positive decimal integer without a leading zero, matched as ASCII digits
whatever the login locale: exit 0 `submitted`, and the staged files are renamed
to the job id, whatever exit code `sbatch` returned (`sbatch --wait` returns
the job's).

Every other result once `sbatch` has started is outcome unknown, never a
refusal:

- exit 5 with `action: unknown`;
- `detail` holds `sbatch exit RC` and Slurm's stderr text when there is any;
- the staged `NAME.STAMP.sh`, `.json` and `.err` are kept under
  `<run-dir>/.shk/`;
- `next` names the `shk status` command and when to run it.

A lost reply is exit 5 too. A name whose submission never landed then reads
`stale` and submits like `new` when it has no earlier job in that 30-day
window; when it has one, it keeps that job's `done` or `failed` state and
`current.job_id` and still needs `--resubmit`. The attempt landed only if
`current.job_id` is newer than the one seen before the submit.

### Arguments and defaults

- Defaults: `--campaign default`, `--run-dir <remote_root>/runs/<name>`.
- `--array N[%M]` takes 2 to 1000 tasks.
- `--after-ok` is repeatable and takes several job ids (`--after-ok 111 222`),
  each a single `N` or `N_TASK`: `shk` writes the `--dependency` string itself,
  so a `,` or `?` list is refused.
- `--after-corr` (alias `--aftercorr`) takes one or more whole predecessor
  job IDs and is repeatable. For arrays, each downstream index can start
  when the same index succeeds in every listed upstream array. Use matching
  index sets. Slurm treats a non-array predecessor as `afterok`.
  Both options may be used together. For example, `--array 8 --after-ok 10 --after-corr 20 30` requests `--dependency=afterok:10,aftercorr:20:30`.
  Slurm stores these dependencies at submission and does not transfer files.
  Observed live: the stored `aftercorr` dependency
  [between two held arrays](validation/observed-slurm.md#a-held-array-that-waits-for-another);
  a start that satisfies one is not observed.
- `--constraint`, `--prefer` and `--signal` reach `sbatch` unchanged; one that
  is given but empty or whitespace-only (an unset shell variable, for example)
  is refused offline, exit 1 `spec_invalid`.
- `dev` is refused offline (exit 3 `batch_not_allowed`): Sherlock rejects every
  batch job there; `occupancy` and `resources` still read it. One command runs
  there outside `shk`'s job commands, `srun --partition=dev --time=MIN CMD`
  through [`shk exec`](#exec); `sh_dev` opens an interactive shell and takes
  no command. The skill's section "Short work" holds the full call from a
  workstation or a login node, its resources and the steps after a lost call.
- Borrowed partitions need `--courtesy-ack`; see [occupancy](#occupancy).

### GPU selection

For GPU selection, use a broad compatible `--constraint` and a `--prefer` subset
for L40/A/H and discovered compatible future B/newer GPUs. The optional
`--prefer` tier is purely a compute-capability ordering, so it applies across
projects. `--prefer` is soft: Slurm tries it first, then the fallback
`--constraint`, and it tries the preference independently of the fallback, so
repeat all hard requirements in both. These are explicit arguments, not TOML
defaults; see [GPU scheduling and bundles](campaign-throughput.md).

### CPU thread budget

Submission can opt in to explicit host/container numerical thread defaults with
`--cpu-thread-budget [N]` or project `cpu_thread_budget = 1`; the default when the
flag has no value is 1. This does not cap OS thread creation or replace Slurm CPU
isolation. See [CPU thread budgets](cpu-threads.md) for provenance, limits and
controller compatibility.

### Partition lists

`--partition` takes one partition, or compatible partitions as one
comma-separated value, Slurm's own syntax (`--partition gpu,bioe,stat`); a
repeated `--partition` flag is not a list (the last one wins). Only `submit`
and `update` (for a pending job) take a list: `resources` and `occupancy` take
one name per `--partition` flag and refuse a value with a comma (exit 3
`unknown_partition`). A list is given on the command line only; it is never a
TOML key.

The members of a list are checked where a single partition's profile is looked
up, before the resource checks, in this order:

1. an unlisted member, the empty one included, is exit 3 `unknown_partition`
   with the usual message for the first such member;
2. a repeated member is exit 1 `spec_invalid`;
3. a member without batch jobs is exit 3 `batch_not_allowed` with the usual
   message for the first such member;
4. a borrowed member is exit 3 `partitions_incompatible` (submit a borrowed
   partition alone): the message names every borrowed member, and the hint
   says to submit incompatible partitions separately.

A set is compatible when every member is listed and takes batch jobs, none is
borrowed, and, with `--gpus` above 0, every member allows GPUs. So `owners`,
`gpu`, `bioe`, `stat` and `hns` combine, `normal`, `bigmem` and `service`
combine too, and `btrippe` and `possu` stay alone. The combined profile is
named by the value as given: preemptible and requeue when any member is, GPUs
allowed only when every member allows them, not borrowed, batch, and no
courtesy text of its own.

Then the resource checks apply to the set:

- `--gpus` above 0 needs every member to allow GPUs (exit 3
  `gpus_not_allowed`, naming every member without them), so `normal,owners`
  is accepted without GPUs and `owners,normal` with GPUs is refused for
  `normal`;
- requeue defaults to on when a member allows it (`owners`), and the argv
  then has `--requeue --open-mode=append`; `--no-requeue` is accepted;
- `--requeue` on a set without such a member is exit 3 `requeue_not_allowed`,
  naming the set as given.

A set states that the job may run on any member, so it follows every member's
rules and courtesy text wherever it starts. A set with `owners` is preemptible
and requeues by default, so its script needs the same-command resume that
`owners` needs even when the attempt starts on another member; a job that
names `bioe`, `stat` or `hns`, alone or in a set, falls under their courtesy
text (see [occupancy](#occupancy)). A requeued job keeps its whole list and can
start on another member and another GPU model (Slurm source,
[not observed live](validation/observed-slurm.md#jobs-submitted-to-several-partitions)).
The rules' "Requeue only where `requeue=yes`" is read per submitted value: a
set with a `requeue=yes` member is submitted requeueable and stays so on every
member, `shk requeue --self` included.

What Slurm does with a partition list, and what `squeue` and `sacct` print for
one, is source-confirmed and observed live for one CPU job on `normal,owners`:
the list while pending, `normal` once it ran
([a job submitted to a partition set](validation/observed-slurm.md#a-job-submitted-to-a-partition-set));
the rest is
[not observed live](validation/observed-slurm.md#not-observed-live). Whether
Sherlock accepts a list depends on site settings that the source does not
determine, and association or QOS limits of any member can reject it:
Sherlock refused one list for one member's policy (the `normal,bigmem` move in
[job updates in place](validation/observed-slurm.md#job-updates-in-place)),
and its will-run test accepted `owners,gpu` and `owners,gpu,bioe,stat`, and
CPU only `hns` and `owners,bioe,stat,hns`
([partition tiers and preemption](validation/observed-slurm.md#partition-tiers-and-preemption)).
The kit sets no number for `owners,gpu`; Slurm does: every pending task of a
set that lists `gpu` counts against the submit limits of the gpu partition
QOS, per user and per account, until it starts (Slurm source).
Sherlock's values are not verified; a
[101-element preflight](validation/observed-slurm.md#submit-limits-for-a-partition-set)
there was refused on `owners,gpu` and accepted on `owners` alone. Try a list with
`--preflight` first, where a
rejection is exit 3 rather than the exit 5 of a real submit. Before a real
submit of a set that lists `gpu`, run the same request with the real
`--array` under `--preflight`, and send work beyond what gpu admits to
`owners` alone.

The argv holds `--partition=<value as given>` in the usual position and is
otherwise that of a single partition: the job name does not depend on the
partition, and the read, the live and duplicate guards, `singleton`, the
staging and the exit 5 handling are those of a single partition (no occupancy
is read: no member is borrowed). The frozen spec keeps `resources.partition`
as the value as given and adds `resources.partitions`, the list, only for more
than one member; in the `spec` that `--dry-run` and `--preflight` print it is
the last key of `resources` (after `prefer` when both are present), and the
staged spec file has sorted keys.

### Dry run and preflight

`--dry-run` is offline. `--preflight` is mutually exclusive and sends the same
script/resources to `sbatch --test-only` as a read: no job, run directory or
provenance is created. Its `preflight` object retains returncode, stdout and
stderr; rejection is exit 3, read failure is never unknown. It is the way to
get a definitive Slurm verdict on a request without creating a job.

### Preflight start estimate

The `--preflight` reply adds `estimate` directly after `preflight`:
`{status, start, start_zone, nodes, partition, line, observed_at}`, read from
the lines of `stderr`, then `stdout`, each split on LF only. An estimate line
is a whole line of Slurm's form

```text
Job N to start at TIME [on cluster NAME] [a] using N processors on nodes NODES in partition PARTITION
```

with or without the `sbatch: ` prefix. `status` is one of:

- `parsed` for exactly one estimate line whose TIME is `YYYY-MM-DDTHH:MM:SS`,
  and then `start`, `nodes`, `partition` and `line` are set (other lines that
  merely resemble an estimate, a debug line for example, do not change this).
- `absent` when no line is an estimate line and none holds the words
  `to start at` between spaces, and then those four are null; this covers an
  accepted call without an estimate and a rejected call, which `ok` and the
  exit code tell apart.
- `unparsed` in every other case: several estimate lines, an estimate line
  whose TIME is not an ISO time (`Unknown`, `None`, a custom or relative
  format), or no estimate line while some line holds the words (an unknown
  shape, an empty node list). Then `start`, `nodes` and `partition` are null
  and `line` is the first estimate line, else the first line holding the
  words: nothing is guessed.

The fields:

- `start` is the time as Slurm printed it, without a zone; `start_zone` is the
  constant `sbatch-local`, because Slurm formats the time in the local zone of
  the `sbatch` process on the executor host, which is the site's zone unless
  `TZ` is set in that session, and prints no offset.
- `observed_at` is UTC and equals `queried_at`; the kit converts nothing.
- `nodes` is the node list as printed, a Slurm hostlist expression, not
  expanded.
- The job id that Slurm prints in the line belongs to a temporary record: no
  key of `estimate` has it as its value (it shows only inside `line` and
  `preflight.stderr`).

The estimate is advisory, not a reservation and not a promise. For a request
with several partitions Slurm names the first partition, in its own priority
order, that can run the job, and estimates the start there: it is not the
earliest start over the set. Comparing partitions takes one preflight per
partition.

### Submission tokens and holds

`--submission-token` accepts 1-128 public characters `[A-Za-z0-9_.:-]` (first
alphanumeric), freezes it in the spec, sets Slurm Comment and exports it to the
job as `SHK_SUBMISSION_TOKEN`. `--hold` freezes a user hold and needs a token,
which `release` checks. Tokens correlate attempts and contain no secrets.

### Script directives

The script's leading `#SBATCH` lines may set anything except what `shk` owns
(`-A`/`--account`, `-x`/`--exclude`, `-G`/`--gpus*`/`--gres`,
`-p`/`--partition`, `-a`/`--array`, `-d`/`--dependency`, `-b`/`--begin`,
`-J`/`--job-name`, `-H`/`--hold`, and `--comment` when `--submission-token`
sets Comment) and a `hetjob` or `packjob` separator: heterogeneous jobs are
refused. Matching follows sbatch's own parsing, so abbreviated long options
(`--part=gpu`) and short flags bundled after value-less ones (`-Hp gpu`) count
too.

### Submit on Marlowe

- `account` is required, dry run included, and never guessed. Without it
  `submit` is exit 1 `config_required`, message "PATH: missing account:
  every Marlowe job names its project account, and shk never guesses it",
  with the hint to ask the user which base project account to charge
  (`sacctmgr show assoc user=$USER format=Account%30,QOS` on Marlowe lists
  the user's accounts), then add `account = "..."` to the named
  configuration file.
- The argv adds `--account=<account>` directly after `--partition=` and is
  otherwise built as on Sherlock. The frozen spec gains no key; its `argv`
  holds the account.
- The partition table lists `preempt` alone (preemptible, requeue, GPUs, not
  borrowed): `batch`, `hero` and every other name are exit 3
  `unknown_partition`, with the message `listed: preempt`. Requeue defaults to
  on, so the argv has `--requeue --open-mode=append`. No partition is
  borrowed, so `submit` never reads occupancy and needs no `--courtesy-ack`.
  GPUs are untyped (`-G N`) and the nodes have no GPU model features:
  [GPU selection](#gpu-selection) does not apply.
- After the read and the duplicate guards, before anything is staged, a plain
  `submit` runs Slurm's test, the call that `--preflight` makes
  (`sbatch --test-only`). When Slurm refuses, `submit` returns that preflight
  reply unchanged: `"ok": false`, `"action": "preflight"`,
  `"job_submitted": false`, Slurm's text in `preflight.stderr`, exit 3; no run
  directory is created, no file is staged and no mutation call is made. When
  Slurm accepts, staging and `sbatch` follow as described above. A controller
  transport failure in the test is exit 1 `malformed_read`, as for
  `--preflight`.
- Every Marlowe preflight reply, plain `--preflight` and the refusal of a
  submit alike, ends `estimate` with `note`: "not a wait prediction on
  Marlowe; see the Marlowe rules". The start that `sbatch --test-only` prints
  there is not a queue-wait prediction
  ([observed](validation/observed-marlowe.md#test-only-estimates-and-real-starts)).
- "Requested node configuration is not available" may also mean that no node
  is schedulable right now: read
  `shk --site marlowe resources --partition preempt --summary` before
  changing a request on that message.

## `status`

`status` reads one `squeue` and one `sacct` for all selected names (`--details`
adds one `scontrol show job` per queued base job id).

- Give `--campaign` once for every `--task` or once per `--task`, and
  `--run-dir` once per `--task` or not at all.
- `--since` defaults to 30 days (7 with `--all`) and accepts 1 to 31, because
  Sherlock's slurmdbd refuses wider `sacct` windows. The bound holds on every
  site; Marlowe accepts wider windows, and its hint says that shk reads at most
  31 days of accounting on every site.
- Partitions are looked up in the selected site's table, so on Marlowe a
  preempted and requeued attempt on `preempt` is no anomaly.
- Repeatable `--job-id N` or `N_TASK` is mutually exclusive with task, name and
  all selectors; it includes legacy names and only current UID rows, and lists
  one entry per selected base job.
- Without a spec file (always with `--all`, `--name` and `--job-id`) an array
  whose seen tasks are not exactly 0 to the largest index has null
  `array.count`, `tasks.count` and `tasks.missing`, and `done` or `failed`
  describe the seen tasks only.
- `unexpected_preemption` (exit 6): a PREEMPTED attempt on a listed
  non-preemptible partition, or on a comma list whose members are all such. A
  NODE_FAIL or REQUEUED attempt and a restart whose earlier attempt is not
  visible are not anomalies; they show in `max_restart`, `tasks.by_state` and
  `tasks.incomplete_history`.
- `current.partition` is Slurm's partition text of the job's first row; for a
  job submitted with a partition list, `status --task` adds `current.ran_on`,
  the partitions in which it started (see
  [partition and ran_on](#partition-and-ran_on)).
- `--details` returns the evidence contract described in
  [detailed status contract](#detailed-status-contract).

### Partition and `ran_on`

`current.partition` is the partition text of the first row Slurm printed for
the job, queue rows before accounting rows; the order is Slurm's and `shk` does
not fix it.

- For a single job submitted with a partition list this is the list while
  pending (in an order Slurm may change) and the run partition once started;
  for a job that ended without starting it is one member in `squeue` and the
  list in `sacct`.
- For an array, or a requeued job read from accounting only, it is one row's
  text, can change between reads and says nothing about the other tasks or
  attempts.

`current.ran_on` directly follows `partition` and is present only when status
read the frozen spec of that job (the newest spec file of the name, for that
job id, as for the task count) and its `resources.partitions` lists several
partitions: that is `status --task` with a run directory, plain or with
`--details`.

- Its value is the sorted distinct partitions of the job's started rows, that
  is every partition a task or attempt started in, and `[]` while no row shows
  a start.
- A started row is an explicit row (not an `N_[...]` aggregate) whose
  partition text is one name and which shows a start: an accounting row that
  is not `PENDING` and has AllocCPUS above 0, or a queue row in a state that
  status counts as running.
- A job that finished before accounting recorded its start also reads `[]` on
  that read, with `cost.final` false.

Without a spec (`--all`, `--name`, `--job-id`) there is no `ran_on`:
`current.partition` is the first row's text, which for an array whose tasks
started on different members names only one of them or the pending list. The
per-row partition of `status --details`, or `--task`, tells where each ran.
Every queue and accounting record of `details` keeps its partition text as
Slurm printed it, and the cost arithmetic does not depend on it.

`unknown_partition` (`shk.` names only) means that some row of the job has a
partition text, split on `,`, with a member that is not listed; the verdict
does not depend on the row order. `unexpected_preemption` also counts a
PREEMPTED row whose partition text is a comma list when every member is listed
and none is preemptible; a list with `owners` does not count.

### Detailed status contract

`status --details` adds
`details = {queue, accounting, jobs, complete, queried_at, history_window_days, missing_job_ids, missing_control_job_ids, selection, allocation_evidence_complete, history_complete, control_identities_complete, returncodes, malformed}`.

**Queue and accounting records.** Queue and accounting are lists of full
records, before summary deduplication; every record includes the original `raw`
line, whose fields are separated by the ASCII unit separator (0x1F) so that `|`
in comments and job names stays data. Their normalized fields are `job_id`,
`job_id_raw`, `cluster`, `db_index`, `state`, `partition`, `elapsed_seconds`,
`allocated_cpus`, `allocated_tres`, `submitted_at`, `started_at`, `ended_at`,
`restarts`, `exit_code`, `nodes`, `name`, `comment` and `uid`.

- Missing fields are null, numeric facts are integers, timestamps are UTC
  strings, IDs (including DBIndex) remain strings.
- Queue CPUs and start are null for a job without nodes (pending, or cancelled
  before any allocation), and a live job's end is null, because squeue prints
  requests, placeholders or predictions there.
- Sherlock's accounting `Comment` is empty, so `details` shows a submission
  token only in queue and control records while the controller holds the job;
  the frozen spec keeps it. Slurm also records the sbatch command line, which
  carries the token, as `SubmitLine` (in control records, and in `sacct` where
  slurmdbd stores it).

**Control records.** `jobs` holds current-UID `scontrol` records of queued
physical IDs as `{job_id, name, comment, uid, fields, raw}`, read with one
`show job` per base job id: an array ID prints every element the controller
still holds, records outside the selection are ignored, and each queued
physical ID needs its own record. `fields` retains original Slurm names and
string values (times in UTC), including request TRES, Features, TimeLimit,
Requeue and array identity. All records are restricted to the current UID.
`returncodes` holds each tool's exit status.

**Completeness.** A failed `squeue` or `sacct` read, or a selected name none of
whose rows parse, exits 1 `malformed_read` like plain status, with `details`
and without `names`. A failed control read, missing requested IDs, malformed
rows or missing accounting cost identity make `complete` false and retain
available facts; a failed control read alone still exits 0. Accounting rows of
jobs that never had an allocation (AllocCPUS 0, ElapsedRaw 0, no Start and no
AllocTRES, in any state such as PENDING or `CANCELLED by UID`) are structurally
complete, and a terminal one has a final zero cost. Missing allocation TRES
after a job started and restart-history gaps are incomplete.

**Selection by job id.** `--job-id` lists one entry per selected base job, in
job id order; legacy jobs often share a script name, so `duplicate_live`
(across the selected jobs) and `unknown_partition` apply to `shk.` names only.

- Each entry's `current.evidence_complete` covers its own job (accounting
  identity and allocation, control records, restart history, partial scope)
  and malformed lines that no job can be told apart from; `cost.final`
  requires it, while `complete` is the conjunction over the whole query.
- A requested ID without readable rows (a hetjob's `N+k`, for example) has no
  entry and is listed only in `missing_job_ids`, so a batch's cost is final
  only when that list is empty and every entry has `cost.final`.
- By task or name, an unreadable row withdraws only its own name's final cost.

**Arrays.** An exact array-element selection reports
`selection.partial_array_ids`, entry `scope: partial_array`, unknown
whole-array state/count/missing values, and nonfinal cost; sibling states
cannot be inferred from a selected element. Without a spec file an array's task
count is inferred only when the seen tasks are exactly 0 to the largest index;
otherwise (1-based or stepped legacy arrays, early tasks gone from the window)
`array.count`, `tasks.count` and `tasks.missing` are null, the state follows
the seen tasks and the cost is not final. A cancelled array that never split is
one squeue row without a task suffix, and names-mode `sacct` returned no rows
on Sherlock for jobs held until cancelled, so such a names-mode summary can
count one task; `--job-id` reads the accounting aggregate.

**History bound.** A complete query does not establish unlimited historical
coverage: it is bounded by `history_window_days`, and array cardinality without
provenance is inferred.

## `wait`

`wait` repeats the read that `status` makes for the same selection until the
selected names settle, one of them fails, a bound is reached or, with
`--wake-on`, a requested event happens, and prints one reply at the end. It
lets an agent wait for a job without spending a turn on each check. It is
read-only: it dispatches no mutation and writes nothing, locally or remotely.

### Options

- The selection (`--task`, `--name` or `--all`), `--campaign`, `--run-dir` and
  `--since` have the meaning, defaults and checks of [status](#status):
  `--since` defaults to 30 days (7 with `--all`) and accepts 1 to 31. `wait`
  has no `--job-id` and no `--details`.
- The global options apply as for `status`. `wait` runs with the ssh and the
  local executor, on Sherlock and on Marlowe (`shk --site marlowe wait`).
- DUR takes the forms of `submit --time`: `2h`, `90m` or `H:MM:SS`. Another
  form, or a value outside its range, is exit 1 `spec_invalid` (the token
  `--time` uses), before the first read:
  - `--timeout DUR` is required, from 1 minute to 168 hours (7 days), both
    included; without it the command is a usage error (exit 2).
  - `--interval DUR` defaults to `5m` and is at least 1 minute, with no upper
    bound.
  - `--max-pending DUR` is optional and off by default; when given it is at
    least 1 minute.
- `--wake-on EVENT` is optional and off by default. EVENT is one of `start`,
  `task-failed` and `requeue` ([events](#events)); each flag takes one event
  and the flag repeats (`--wake-on task-failed --wake-on requeue`), and an
  event given twice counts once. Another value, a comma list such as
  `start,requeue` included, or a missing value is a usage error (exit 2)
  before the first read.

### Loop

The wait takes its start time from the clock and sets `timeout_at` to the
start plus `--timeout`. It then sleeps 60 s, so that its first read comes at
least 60 s after the `shk` reply before it (a submit, a status read, an
earlier wait), and loops:

1. It reads: exactly the read that `shk status` makes for the selection, one
   remote call with one `squeue` and one `sacct`.
2. It decides, in this order; the first case that applies ends the wait:
   1. `anomaly`: the read is exit 6, an anomaly on the newest job of a listed
      name;
   2. `failed`: with `--task` or `--name`, a listed name is `failed` now, at
      any read, the first one included; with `--all`, a name is `failed` now
      and was `live` at an earlier read of this wait;
   3. `settled`: no listed name is `live`;
   4. `max_pending`, only with `--max-pending`: the current job of a live name
      has shown no running task (`current.tasks.running` 0) at every read
      since the first read that showed it so, for at least `--max-pending`
      measured from that read; a read that shows a running task starts that
      name's count again;
   5. `changed`, only with `--wake-on`: a listed name had a requested event
      since the previous read of this wait ([events](#events));
   6. `timeout`: less than 60 s remain before `timeout_at`.
3. Otherwise it sleeps for the current delay, cut to what is left before
   `timeout_at` and, with `--max-pending`, to what is left before the earliest
   live name without a running task reaches that bound (but to no less than
   60 s), and reads again.

The delay starts at `--interval`. After a read in which no listed name has a
running task and every name shows the state, current job id and task counts
of the previous read, the delay doubles, up to 30 minutes or `--interval` when
that is longer; after any other read it returns to `--interval`. A sleep cut
short by `timeout_at` or `--max-pending` leaves the delay as it is. With the
default interval, reads of a job that pends unchanged are 5, 10, 20 and then 30
minutes apart, and reads of a running job 5 minutes apart. The wait ends
before it would sleep less than 60 s, so consecutive reads are always at least
60 s apart, and it ends no later than `--timeout` plus one read.

- `settled` means only that no listed name is `live`. A name that is `done`
  is not live, and neither is a `new` or `stale` name, which has no Slurm
  rows: a wait on such names alone settles at the first read, 60 s after the
  start. Start a wait once `submit` has returned the job id; it may start
  right after that reply, or after any other, since its first read comes 60 s
  later.
- With `--task` or `--name`, a listed name whose current job is `failed`
  gives `failed` at any read, so a job that failed before the wait started,
  or in the 60 s before its first read, ends the wait at that read: list only
  the names still waited for.
- With `--all` the names are those the read lists, so an old failed job never
  gives `failed`: only a job that the wait saw live does, and a job that fails
  before the first read does not (read each name's `state` in the reply). An
  anomaly on any listed name, an old one included, ends the wait at the first
  read.
- Pending time before the wait's first read does not count toward
  `--max-pending`, and neither does pending time before the last read that
  showed a running task. The bound is checked at a read, and the wait cuts a
  sleep so that its next read falls on the earliest bound, or 60 s after the
  read before it when the bound falls sooner: with `--interval 5m`,
  `--max-pending 20m` ends at 21 minutes for a job that never starts. The
  reads come at 1, 6 and 16 minutes, the first of them starting the count;
  the delay after the third read is 20 minutes, and the sleep is cut to 5, so
  the fourth read, at 21 minutes, falls on the bound.
- An error of a read (exit 1 `malformed_read` or a configuration error, exit 4
  `auth_required`, `unavailable` or `timeout`) ends the wait with that error
  reply and exit code, without a retry; the error reply has no `wait` object.
- Nothing is printed while it waits: stdout carries one JSON reply at the end.
  `wait` writes nothing to stderr itself; the Sherlock login banner reminder
  goes there once per process, as for every command.

### Events

With `--wake-on`, each read is compared, name by name, with the read just
before it in the same wait. A name has an event at a read only when both reads
show a current job with the same `current.job_id`. The first read of a wait,
and the first read that shows a name's current job (a name that was `new` or
`stale`, a new job id under the name, a name that `--all` lists for the first
time), is that job's baseline and has no event. Only the requested events
count, and a name can have several at one read:

- `start`: `current.tasks.running` was 0 and is above 0. Every state that
  status counts as running counts, COMPLETING included. A rising count, such
  as a second array element that starts while one runs, is no new start: a
  start needs a read without a running task before it.
- `task-failed`: `current.tasks.failed` grew, that is a task ended in a
  terminal state other than COMPLETED (FAILED, CANCELLED, TIMEOUT,
  OUT_OF_MEMORY, NODE_FAIL, BOOT_FAIL, DEADLINE, PREEMPTED or REVOKED), so an
  element that the agent cancelled can give it too. It is the event of an
  array element that fails while others run or pend, when the name stays
  `live`; for a single job, and for the last task of an array, the `failed`
  outcome decides first. A requeued task, or one in REQUEUE_HOLD, is pending,
  not failed.
- `requeue`: `current.max_restart` grew, or more tasks are in REQUEUE_HOLD in
  `current.tasks.by_state`.
  - The restart count comes from accounting, which keeps one row per attempt,
    with Restarts 0, 1, and so on
    ([observed](validation/observed-slurm.md#accounting)). A requeue (a
    preemption that requeues, `scontrol requeue`, `shk requeue --self`, a node
    failure of a job with Requeue) therefore shows once accounting lists the
    new attempt; until then the read shows the task pending again with the
    same `max_restart`, and no event. On Sherlock, after one
    `shk requeue --self` on `owners`, the reads 34 s and 95 s after the
    requeue had no event and the read 216 s after it gave `requeue`, before
    the restart
    ([observed](validation/observed-slurm.md#waiting-with-wake-events)). On
    Marlowe a requeued job became eligible 121 s after the requeue
    ([observed](validation/observed-marlowe.md#second-attempt)), and windowed
    accounting appears to select jobs by eligible time
    ([inference](validation/observed-slurm.md#accounting)). So `requeue`
    comes at the first read made about 2 minutes or longer after the
    requeue, and no later than the restart's `start`. That `start` comes
    only when a read of the wait between the requeue and the restart showed
    no task of the job running; the list below gives the cases without it.
  - A task newly in REQUEUE_HOLD counts at the first read that shows it,
    whether or not `max_restart` grew. On Marlowe, MaxBatchRequeue puts a job
    in REQUEUE_HOLD
    ([Slurm source, not observed](validation/observed-marlowe.md#signals-and-requeues-in-slurms-source)).
    If `max_restart` rises later for the same held task, `requeue` comes once
    more, and the reply shows the same hold with `max_restart` one higher. A
    job held after a failed launch reads PENDING, with its reason in
    `status --details`
    ([observed in a Marlowe queue snapshot](validation/observed-marlowe.md#partitions-qos-and-accounts)),
    and gives `requeue` only through `max_restart`. Releasing a hold lowers
    the REQUEUE_HOLD count, which is no event.
  - For an array, `max_restart` is the highest restart count over its tasks,
    so `requeue` comes when a task reaches a restart count that no task of
    the job had (the array's first requeue, then each new highest count) or
    newly enters REQUEUE_HOLD; another task's requeue to a count already
    reached gives no event.

`--wake-on` adds no read and changes neither the delay nor its cuts, so an
event is seen at the first read after it. A job that pends unchanged is read
at the doubled delay, so its `start` can come up to that delay late: at most
30 minutes, or `--interval` when that is longer. Running work is read every
`--interval`.

These give no event, although the reply's cumulative fields
(`current.tasks.running`, `current.tasks.failed`, `current.max_restart` and
`current.tasks.by_state`) still show them:

- a start before the wait's first read, which comes 60 s after the wait
  starts (a Marlowe CPU job started 21 s after its submit,
  [observed](validation/observed-marlowe.md#from-the-workstation));
- any change between one wait's last read and the next wait's first read,
  which that wait takes as its baseline;
- a task that started and ended between two reads: no `start`, although a
  failure still gives `task-failed`;
- a restart that no read of the wait saw with no task of the job running: a
  task requeued and started again between two reads gives `requeue` without
  `start`, and an array element restarted while other elements run gives no
  `start`;
- a requeue whose new attempt accounting lists only after the wait's last
  read, as when the wait ends for another reason within about 2 minutes of
  the requeue: the next wait's first read can already show the new restart
  count, and often the restart, as its baseline.

The same wait started again after `changed` is not woken by what woke the
previous one, since its first read is its baseline.

### Reply

The reply is the last read's `status` reply, unchanged (`executor`, the site
fields, `user`, `host`, `queried_at`, `next_check_after`, `names` and
`truncated`), with `wait` added:

```text
"wait": {"outcome": "settled" | "failed" | "anomaly" | "max_pending" | "changed" | "timeout",
         "names": [NAME, ...], "events": {NAME: [EVENT, ...], ...}, "reads": N,
         "started_at": ISO-UTC, "timeout_at": ISO-UTC}
```

- `events` is present only with `--wake-on`, at every outcome, directly after
  `names`. It maps each name that had a requested event at the last read,
  compared with the read before it, to its events, in the order `start`,
  `task-failed`, `requeue`; its names follow the order of the reply's
  top-level `names`. It is `{}` when the last read had no event, as at a
  first read. An event seen at a read that `anomaly`, `failed`, `settled` or
  `max_pending` decided is therefore still reported. Without `--wake-on` the
  `wait` object has no `events` key and no outcome `changed`.
- `reads` counts the reads of this wait, the last one included.
- `started_at` and `timeout_at` have the format of `queried_at`
  (`YYYY-MM-DDTHH:MM:SSZ`, UTC).
- `next_check_after`, 60 s after the last read, is the earliest time for a
  `status` read by hand. A new wait may start at once: its first read comes
  60 s after it starts.

| Outcome | Ends the wait when | `wait.names` | Exit |
|---|---|---|---|
| `anomaly` | the read is exit 6 | the names whose current job has anomalies | 6 |
| `failed` | a listed name is `failed` (with `--all`, one that the wait saw `live`) | those names | 0 |
| `settled` | no listed name is `live` | `[]` | 0 |
| `max_pending` | a live name has had no running task for `--max-pending` | those names | 0 |
| `changed` | with `--wake-on`, a listed name had a requested event since the previous read | the names in `wait.events` | 0 |
| `timeout` | less than 60 s remain before `timeout_at` | `[]` | 0 |

For example, a wait with `--wake-on task-failed --wake-on requeue` on an array
in which, since the previous read, one element ran out of memory and another
was requeued to a restart count no element had, while the rest still run or
pend:

```text
"wait": {"outcome": "changed", "names": ["shk.demo.sweep.0123456789"],
         "events": {"shk.demo.sweep.0123456789": ["task-failed", "requeue"]},
         "reads": 2, "started_at": "2026-12-02T10:00:00Z", "timeout_at": "2026-12-02T22:00:00Z"}
```

Since `wait` dispatches nothing, no outcome is ever unknown: it has no exit 5.

### Waiting from an agent

An agent runs one bounded `shk wait` as a background command that its harness
tracks and whose exit it reports (in Claude Code, Bash with
`run_in_background`), so that it spends no turn while the job is queued or
running, and then acts on `wait.outcome`; the skill says what to do after each
outcome. A shell `&` is not such a command: nothing reports its exit, and it
can outlive the session. Where the harness reports no such exit (in Codex, for
example, nothing wakes the agent when a background command ends), the agent
either runs the wait in the foreground with a `--timeout` within the
tool-call limit or ends the turn and checks when the user asks; it neither
starts the wait with `&` nor polls its output. A wait that is killed loses its
reply and nothing else. At most one wait runs at a time, over every name to
watch (repeat `--task`, or `--all`); after a further submit the agent lets the
running wait end, or stops it and starts one wait over all names. A restarted
wait with `--task` reports a name that failed in between at its first read;
one with `--all` does not. With `--wake-on` the agent acts on `wait.events`
after every outcome, together with the outcome's own action, and compares each
reply with the one it last acted on (`current.tasks.running`,
`current.tasks.failed`, `current.max_restart`, REQUEUE_HOLD in
`current.tasks.by_state`), since a change before a wait's first read wakes no
one. It then starts the next wait over the names it still waits for, by
repeated `--task` or `--name`, never `--all`, with only the events it still
acts on (no `task-failed` once it lets a failing array finish, which still
ends `failed`) and with the same `--max-pending` as before, never what is
left of it: each wait counts the bound from its own first read, so a wake
postpones it for a name that still has no running task, and a name kept after
`max_pending` is reported again one bound later, while a bound cut to what is
left would end the next wait within minutes. The count restarts with every
wait, after a `timeout` too, so a wait ends `max_pending` only if its
`--timeout` is at least a minute longer than `--max-pending`; an agent whose
waits are shorter (a foreground wait within a tool-call limit) judges the
pending time from the replies' `queried_at` instead. A wait belongs
to the attended session that started it. It is never detached so that it
outlives the session (`nohup`, `setsid`, `&`, a `tmux` or `screen` session
left running, cron) and never used to prompt an agent again; see the rules.
Inside a Sherlock allocation a bounded deterministic controller may run
`shk --executor local wait` ([controllers inside a job](#controllers-inside-a-job));
no wait runs inside a Marlowe job, where it would be billed idle time: there
it runs on the workstation or in a login-node session.

## `cancel`

`cancel --task` or `--name` cancels the live jobs of one name, running ones
included; a nonzero `scancel` exit is exit 5 with `scancel exit RC` and Slurm's
stderr text in `detail`, and a lost reply is exit 5 too; both are settled by the
status read that `next` names. It always addresses the whole name; `--job-id`
addresses [chosen pending elements](#chosen-pending-elements-of-an-array) of an
array instead. The two forms share no option: one that belongs to the other
form, such as `--indices` or `--dry-run` with `--name`, is never ignored but a
usage error (exit 2) before any remote call.

### Chosen pending elements of an array

`cancel --job-id` cancels chosen elements of one own array that are still
`PENDING`, and only those: for a caller that moves work that has not started
to another job. `--job-id` is the ArrayJobId `N` (never `N_TASK`),
`--expect-name` the job name, `--expect-token` the Slurm Comment
(`shk submit --submission-token`), and `--indices` the explicit list, `3` or
`3,5-7`, at most 1000 indices. These and `--pending`, which says that no other
state is cancelled, are required. Nothing is read from a configuration besides
the executor and the site.

List first, then cancel:

```bash
shk cancel --job-id 4711 --expect-name shk.demo.train-a.0123456789 \
    --expect-token batch-7 --indices 12,20-31 --pending --never-started --dry-run >plan-4711.json
shk cancel --job-id 4711 --expect-name shk.demo.train-a.0123456789 \
    --expect-token batch-7 --indices 12,20-31 --pending --never-started >cancelled-4711.json
```

Keep both replies: for an element that shared the array's record, Slurm keeps
nothing that a later read could show.

One call is one read (`scontrol show job N`, the dependencies of the own
pending jobs, `sacct --jobs=N`), at most one `scancel --ctld`, never retried,
and one read again. `scancel` names every chosen element in one expression,
`N_[12,20-31]`, with the own UID, the job name and `--state=PENDING`, and the
controller matches all four and cancels under one lock:

- An element that starts between the first read and the request is left
  running; Slurm answers that its state is not `PENDING`.
- Indices that have not started share one Slurm record. Only the listed ones
  leave it.
- The controller has no filter for the Comment, for `Restarts` or for an
  earlier start. The token is verified in the first read, on every record; the
  history is the caller's own question, below.

It supports a `scancel` of Slurm 25.11, and of 25.05 from 25.05.2; every other
version is refused. A 25.11 client is answered only by a controller of 25.11
or newer, a 25.05 client by one of 25.05 or newer; the controller's own
version is not read. It is observed live on Sherlock (25.11.9) for
[held arrays](validation/observed-slurm.md#cancelling-elements-of-a-held-array);
elements that start during the call were seen only on an
[isolated cluster](validation/observed-slurm.md#cancelling-array-elements), and
25.05 was read at the source only.

#### PENDING now, and never started

`PENDING` says nothing about the past: a preempted and requeued element is
`PENDING` again. Every read gives each element a `history`:

| `history` | Evidence |
|---|---|
| `never_started` | the controller's record of it is `PENDING` or `CANCELLED` with `Restarts=0` and no node, and accounting was read completely and shows no row of it with a node, a restart or another state |
| `requeued` | `Restarts` above 0, or more than one accounting row; a requeue of a record that never ran counts too |
| `started` | a node, or a state or an accounting row that only a start reaches |
| `unknown` | anything else: accounting unreadable or incomplete, or no record of the element |

Start times are no evidence: Slurm also sets them on an element that was
cancelled before it started. `--never-started` skips every element whose
history in the first read is not `never_started` (one that starts and is
requeued before the request arrives is still cancelled, and shows `requeued`);
without it a requeued element that is `PENDING` is cancelled too.

#### Plan

| `plan` | `reason` |
|---|---|
| `match` | null: `PENDING`, identity verified (and never started, when asked) |
| `skip` | `running` (`COMPLETING` included), `ended`, `not_pending` (another held or requeued state), `identity_mismatch`, `history_started`, `history_requeued`, `history_unknown`, or `dependents` |
| `unconfirmed` | `no_record` (neither the controller nor accounting has it: never part of the array, or cancelled while it shared the array's record), `unreadable_record` or `conflicting_records` |

`dependents` is an element that another own pending job depends on: by naming
it, such as `--after-ok 4711_12`, or as its `--after-corr 4711` partner, the
element with the same index of the waiting array. The reply's `dependents` lists
those jobs. Cancelled out of the array's record, the element is gone for Slurm,
which then lifts the dependency, `afterok` included, and releases the job; of
`aftercorr` partners it fails those that have their own record (by default at
most 10 pending ones per array) and releases the others once the controller has
dropped `N`. Cancel the waiting jobs first. A job of another user, or one that
is submitted after the first read, is not seen. A dependency on the whole array
is not listed: `afterok:N` can no longer be satisfied.

Nothing is dispatched, and every element stays as it is, when the request is
refused:

| Exit | `error` | Cause |
|---|---|---|
| 1 | `spec_invalid` | the arguments, before any remote call; `N` above 67108863 is a federated id, for which `scancel` leaves the controller path |
| 1 | `malformed_read` | the controller did not answer the read, or `squeue` failed |
| 3 | `unsupported_slurm` | the version of `scancel` |
| 3 | `not_an_array` | `N` is a plain job or the own id of one element |
| 3 | `no_controller_record` | the controller holds no record of `N`, so nothing is pending; the reply keeps the elements |
| 3 | `cluster_unverified` | accounting does not show `N` on the site's cluster (`sherlock`, or `slurm` on Marlowe) |
| 3 | `identity_mismatch` | no record of `N` has the name, the own UID and the token; the reply keeps the elements |

#### Results

After the request, every requested element has a `result`, decided by the
second read; the exit code and the messages of `scancel` decide nothing alone.

| `result` | Meaning |
|---|---|
| `cancelled` | its own record is `CANCELLED`; or `scancel` named it as taken out of the array's record and no record or accounting row of it is left |
| `started` | it started and is running or completing |
| `ended` | it reached another terminal state, or was terminal in the first read (`before.state` tells which) |
| `identity_mismatch` | its record differs from the expectation, and it was not dispatched or the controller declined it |
| `skipped` | still there, not dispatched: `detail` is the plan's `reason` |
| `pending` | the controller refused it (`detail` has the message) and it is still `PENDING` |
| `unknown` | no evidence decides; `detail` says why |

The reply, after `schema_version` and `ok`:

```text
{"action": "dry_run" | "dispatched" | "nothing_dispatched" | "unknown", "job_id": "N",
 "name": NAME, "submission_token": TOKEN, "requested": LIST, "never_started": BOOL,
 "user": LOGIN, "uid": N, "host": HOST, "cluster": NAME | null, "slurm_client": TEXT,
 "accounting_complete": BOOL, "dependents": {INDEX: [JOBID, ...]}, "plan": {PLAN: LIST},
 "dispatched": LIST | null, "results": {RESULT: LIST}, "slurm_messages": TEXT | null,
 "executor": ..., "queried_at": ..., "next_check_after": ..., "elements": [ELEMENT, ...]}

ELEMENT = {"index": K, "plan": PLAN, "reason": REASON | null, "before": READ,
           "result": RESULT, "detail": TEXT | null, "reply": TEXT | null,
           "history": HISTORY, "after": READ | null}
READ    = {"job_id_raw": ID | null, "state": STATE | null, "restarts": N | null,
           "identity": "verified" | "name" | "uid" | "token" | null,
           "history": HISTORY, "attempts": [ROW, ...]}
```

- A LIST has the form of `--indices`. `dispatched` names the indices that were
  sent, those with `plan` `match`, and `slurm_messages` is the text of
  `scancel`, cut to 4000 characters.
- `identity` is the first field that differs, or null without a controller
  record. `state` is null for a record that is not verified.
- `attempts` are the accounting rows of the element with `state`, `restarts`,
  `submitted_at`, `started_at`, `ended_at` and `nodes`, normalized as in
  [detailed status](#detailed-status-contract).
- `reply` is what `scancel` said of the element: `terminating_array_record`,
  `terminating_own_record`, its message, or null.
- `history` is the worse of the two reads. For an index cancelled out of the
  array's record, the line of `scancel` and a complete accounting read that
  shows no start stand for the second one.
- `accounting_complete` covers both reads, and is false when accounting shows no
  row of the array at all.
- A dry run has no `dispatched`, `results` or `slurm_messages`, and its elements
  end with `before`. `nothing_dispatched` has no `slurm_messages`. The exit 3
  replies that keep the elements have `error`, `message` and `hint` in place of
  `action`.

Exit 0 is a reply in which every dispatched element has a result other than
`unknown`, which is not the same as cancelled. Exit 5 (`action` `unknown`) keeps
the whole reply and adds `detail` and `next`, which reads the unresolved indices
again with `--dry-run`. The `detail` of a dispatched element that
stays `unknown` is:

- `vanished`: no record of it is left, and no line of `scancel` that accounting
  does not contradict says that this request took it out of the array's record.
- `still_pending`: a request whose reply was lost may still run; with a complete
  reply, it was requeued or the controller restarted in between.
- `not_yet_terminal`: it started and was requeued in between, `scancel`
  accepted it, and its old processes are still being ended.
- `identity_mismatch`: its name or token changed after the first read, and no
  refusal of the controller says that it was left alone.
- `not_pending`: it is in a held or requeued state that is neither `PENDING` nor
  running.
- `second_read_failed`, `unreadable_record` or `conflicting_records`.

#### When an index may be reassigned

Reassign an index only when the reply that cancelled it shows all of:

1. `result` is `cancelled` (or `ended` with `before.state` `CANCELLED`);
2. `history` is `never_started`, for work that must not run twice;
3. `before.identity` is `verified`;

and a later `--dry-run`, at least 5 minutes after it and with
`accounting_complete`, shows the index as `no_record` with empty `attempts`, or
as `ended` with `before.state` `CANCELLED` and a `before.history` that is
neither `started` nor `requeued`. The controller does not save its state when it cancels: one that dies before its
next save, at most 300 s later, comes back with the index pending again, and it
may even have run by the time of the later read. Such a crash can also forget a
start that it had not saved, together with its accounting row, so
`never_started` holds within one life of the controller. Where a second run
would do harm, also check the marker that the job itself writes for each index.

An index that is `unknown`, or `cancelled` with `history` `unknown`, is not free
by that reply alone. One that a later `--dry-run` shows as `match` is still
pending: repeat the call. One with a record of its own settles with the next
read while the controller still holds that record, for MinJobAge after its end
(300 s by default): read again at `next_check_after`, not only after the 5
minutes. One that the controller no longer holds (it shared the array's record,
or its own record was dropped) leaves nothing more to read there: `vanished`,
`second_read_failed`, `still_pending` and gone later, `cancelled` with `history`
`unknown`, or a reply lost with `shk` itself. Two reads stand in for the three
conditions then: an earlier one, `before` in the reply or the kept dry run, with
`state` `PENDING`, `identity` `verified` and `history` `never_started`; and the
later `--dry-run` described above. With `reply` `terminating_array_record` they
show that this request cancelled it before any start. Without it they show only
that accounting knows of no start: let the job's own marker decide as well.

A repeated call is harmless. It dispatches nothing for elements that are no
longer pending, and shows an element that had its own record as `ended`, while
the controller holds that record or accounting has a final row of it, and one
that shared the array's record as `unknown` (`no_record`). Once the controller
has dropped the whole array, the call is refused with `no_controller_record`
and still lists the elements with their accounting.

Four effects reach beyond the listed elements:

- `status --task` and `wait --task` end `failed` for the reduced array: an index
  without a record or row counts as `missing`, one with a `CANCELLED` row as
  failed. Without the spec file (`--name`, `--all`, `--job-id`) an array that
  lost only indices without a row can read `done`. Judge it by its remaining
  elements: `submit --resubmit` would run every index again, the reassigned ones
  included.
- When the last index leaves the array's record, that record becomes
  `CANCELLED`: requeue elements by `N_TASK` only, since `scontrol requeue N`
  would then start one more job without a task id, and running elements are no
  longer requeued by their exit code (`RequeueExit`).
- An array with a cancelled element counts as failed for `afterok:N`.
- A `CANCELLED` element that has its own record can be requeued by its owner
  until the controller drops the record.

## `occupancy`

`occupancy` lists current use of partitions. Borrowed partitions (`btrippe`,
`possu`) need it and `--courtesy-ack` before a submission, and such a
submission reports `occupancy`, the partition's `courtesy` text,
`request = {tasks, throttle, minutes}` and `warnings`.

- `tasks` is 1 for a single job and the array count otherwise, `throttle` is
  the `%M` limit or null, and `minutes` is the requested walltime.
- Two advisories can appear in `warnings`, and neither refuses anything: the
  budget warning, when others are running there and you already have 2 jobs
  there or ask for more than 2 h; and a total-work advisory, when others are
  running there and `tasks` is greater than 2, which states the number of array
  tasks, the throttle (or that there is none) and the minutes without calling
  the request within or over any budget.
- The courtesy terms are the profile texts alone: `btrippe` has no blanket
  daytime prohibition, and `possu` keeps its 00:00-07:00 Pacific window.
- Releasing a job held there counts as submitting it: `release` checks neither
  occupancy nor the clock, so check both first.
- Each `--partition` must be listed in the selected site's table; Marlowe's
  has no borrowed partition.

The reply's `partitions` holds, for each requested partition, its `profile`,
`users` (per user `running_jobs`, `running_gpus` and `pending_jobs`) and
`totals` (the same keys over all users). `bioe`, `stat` and `hns` carry
department terms that are text only: `submit` reads no occupancy for them, and
shk counts, warns of and refuses nothing there. A set that names `bioe`, `stat`
or `hns` is sized for the department partition, not for `owners`. Read
`shk occupancy --partition bioe --partition stat --partition hns` first (the
courtesy text of the `stat` and `hns` profiles in the reply refers to
`bioe`'s):

- your own `running_gpus` per partition is what the department loses;
- `pending_jobs` counts records, so a pending array is one record and a
  pending set job appears in every partition it lists;
- bound what you can run there from your own live submissions that name the
  partition: the sum of min(tasks, `%M`) times GPUs per task;
- raising a throttle with `shk update --throttle`, releasing a held job that
  names `bioe`, `stat` or `hns`, or moving a job onto them with
  `shk update --partition` is the same decision as a submission;
- submit the rest to `owners,gpu` or `owners` as different work units, never
  the same unit twice.

## `resources`

`resources` reads `scontrol show nodes` once; Sherlock ships only the nodes
whose `Partitions=` list names a requested partition, each once.

- A node keeps its state, partitions, active features, configured/allocated CPU
  (CPUEfctv, else CPUTot), memory and GPU, CfgTRES/AllocTRES and its raw line
  (the evidence, so `owners` is megabytes: filter the JSON rather than read it
  whole). `complete`, `malformed`, `next_check_after` and the `provenance` of
  the derived fields come before `nodes`.
- `free_*` is configured minus allocated whatever the state (`free_memory_mb`
  from CfgTRES minus AllocTRES; OS FreeMem never substitutes).
- `schedulable` is false when the `+`-joined state has any of `DOWN`, `DRAIN`,
  `FAIL`, `MAINTENANCE`, `NOT_RESPONDING`, `RESERVED`, `INVALID_REG`,
  `FUTURE`, `UNKNOWN`, `REBOOT_ISSUED`, `REBOOT_REQUESTED`, `POWER_DOWN`,
  `POWERED_DOWN` or `POWERING_DOWN` (or their short sinfo spellings, listed in
  `provenance`), true otherwise (`PLANNED` and `COMPLETING` included) and null
  without a state: count only schedulable nodes.
- Missing facts are null and `complete: false`; a failed `scontrol` read is
  exit 1 `malformed_read` with its rc and stderr.
- Partition and QOS limits, reservations and owners preemption are not
  reflected; availability is a snapshot, not a resource reservation.
- Each `--partition` must be listed in the selected site's table. Marlowe's
  nodes have no `GPU_SKU:` or `CLASS:` feature, so there `--by sku` and
  `--by class` give one entry each, with the key `[]`.

`--summary` reports the same single read as counts instead of `nodes`: per node
class, for the union of the shipped nodes and for each requested partition,
optionally split `--by sku` or `--by class` and with slot counts for each
`--shape`. It ranks nothing; see [resource summary](#resource-summary).

### Resource summary

`resources --summary` is a separate output mode of the same single
`resources.sh` read. Without `--summary` the reply is the per-node reply
described above. In summary mode the reply holds, in this order, `complete`,
`malformed`, `executor`, `queried_at`, `next_check_after`, `provenance` (the
same object) and `summary`; there is no `nodes` key. `complete` and
`malformed` are computed as without `--summary`, and a failed read is exit 1
`malformed_read`.

- `--by` takes one value per flag, `sku` or `class` (`--by sku --by class`);
  another value is a usage error (exit 2), and repeats collapse.
- `--shape NAME:cpus=N,mem=SIZE[,gpus=N]` takes one shape per flag. NAME
  matches `[A-Za-z0-9][A-Za-z0-9_.-]{0,31}` and is unique; the keys may come in
  any order; `cpus` matches `[1-9][0-9]*`; `mem` uses the `submit --mem`
  grammar (`16G`, `16000M`; G = 1024 M); `gpus` matches `0|[1-9][0-9]*` and
  defaults to 0. A shape is one slot on one node. A bad NAME, a repeated NAME,
  an unknown, repeated or missing key or a bad value is exit 1 `spec_invalid`,
  offline.
- `--by` or `--shape` without `--summary` is exit 1 `spec_invalid`, offline,
  before any remote call. The offline checks run in this order: the
  partitions (exit 3 `unknown_partition`), then `--by` or `--shape` without
  `--summary`, then each shape in the order given.

**Node classes.** Every node line the read ships is one node, in exactly one
class. A known node has a non-null `name` and `state` and non-null configured
and allocated CPUs, memory and GPUs (so its three `free_*` values are
non-null). A countable node is known and `schedulable`; an unschedulable node
is known and not `schedulable`; every other node is unknown. A line listed in
`malformed` is an unknown node too: its `partitions` and `features` are read
from the raw line as for any record, and every other fact, `schedulable`
included, is null. It counts in `union`, in the group of every requested
partition it names, in the breakdown entry for its feature key, and in
`overlapping_nodes` when it names more than one requested partition. The
`malformed` list is the same as without `--summary`.

**Groups.** The union, each partition and each breakdown entry are a group
object:

```text
{"nodes": N, "schedulable_nodes": N, "countable_nodes": N,
 "unschedulable_nodes": N, "unknown_nodes": N,
 "cpus":      {"configured": N|null, "allocated": N|null, "free": N|null},
 "memory_mb": {"configured": N|null, "allocated": N|null, "free": N|null},
 "gpus":      {"configured": N|null, "allocated": N|null, "free": N|null},
 "slots": {"<shape NAME>": N|null, ...}}
```

- `nodes` is countable plus unschedulable plus unknown nodes.
  `schedulable_nodes` counts every node whose `schedulable` is true, known or
  not.
- `configured` and `allocated` are sums over known nodes (countable and
  unschedulable); `free` is the sum of `free_*` over countable nodes. Memory is
  in the unit of the node fields (`*_memory_mb`).
- `slots[NAME]` is, over countable nodes, the sum of
  `min(free_cpus // cpus, free_memory_mb // memory_mb, free_gpus // gpus)`, the
  GPU term only when the shape asks for GPUs. `slots` keys follow the shape
  order, and `slots` is `{}` without a shape.
- Unknown stays unknown: a value with nothing known behind it is null,
  never 0. `configured` and `allocated` are null in a group without a known node.
  `free` and every slot are null in a group without a countable node, unless
  every node of the group is a known unschedulable node (then they are 0, a
  known fact). So a group without any node (a requested partition that no
  shipped line names, or the union of an empty read) has `nodes` 0 and null
  sums and slots: the read does not show its capacity. With some known nodes
  and `unknown_nodes` above 0 the numbers are lower bounds, and `complete` is
  false.

**The summary object.** The `summary` object holds these keys in this order:

```text
"summary": {
  "rules": {"snapshot": TEXT, "countable": TEXT, "slots": TEXT, "overlap": TEXT},
  "shapes": {"<NAME>": {"cpus": N, "memory_mb": N, "gpus": N}, ...},
  "by": ["sku", "class"],
  "overlapping_nodes": N,
  "union": GROUP + breakdowns,
  "partitions": {"<partition>": GROUP + breakdowns, ...}
}
```

- `shapes` and `by` are in the order given, `by` deduplicated and `[]` without
  `--by`. `overlapping_nodes` counts the nodes that list more than one
  requested partition. `union` counts every shipped node once. `partitions`
  is in request order, deduplicated.
- A partition's group holds the nodes whose `partitions` list names it, so a
  node in two requested partitions is in both groups and once in `union`. No
  total over partition groups is printed.
- Breakdowns appear on `union` and on every partition, only for the requested
  kinds, after the group fields in the order of `by`:
  `"by_sku": [{"sku": [VALUE, ...], GROUP fields}, ...]` and
  `"by_class": [{"class": [VALUE, ...], GROUP fields}, ...]`. The key of a node
  is the sorted list of its active feature values after the prefix `GPU_SKU:`
  (`sku`) or `CLASS:` (`class`); a node without such a feature has the key
  `[]`. A node is in exactly one entry of a breakdown, the one for its exact
  key, so a node with several SKU features is in the entry for that exact set
  and gives its GPUs to no single-SKU entry. Entries are sorted by key. The
  entries of one breakdown split their group: the five node counts add up to
  the group's; for each capacity value and slot, when the group's value is a
  number the non-null entry values add up to it, and when it is null every
  entry's value is null or 0 (0 only for `free` and slots, in an entry that
  holds only unschedulable known nodes). Without `--by` there is no `by_sku` or
  `by_class` key.
- `rules` holds four fixed texts:
  - `snapshot`: "Snapshot heuristic at queried_at: configured minus allocated
    capacity. It does not model fairshare, QOS or partition limits,
    reservations, preemption or pending work, reserves nothing and predicts no
    start time."
  - `countable`: "A node is countable when its State has none of the flags
    listed in provenance.schedulable and its configured and allocated CPUs,
    memory and GPUs are all known. free and slots count countable nodes only;
    configured and allocated also count unschedulable nodes. A node with a
    missing fact is in unknown_nodes and in no sum: beside a nonzero
    unknown_nodes the numbers are lower bounds. A value with nothing known
    behind it is null, never 0: configured and allocated in a group without a
    known node, free and slots in a group without a countable node unless all
    its nodes are known unschedulable nodes."
  - `slots`: "Per countable node: the smallest of free CPUs, free memory and,
    when the shape asks for GPUs, free GPUs, each divided by the shape's amount
    and rounded down; summed over the group."
  - `overlap`: "A node that lists several partitions is in each of their
    groups, and by_sku and by_class split the same nodes in two ways: never add
    partition groups or the two breakdowns together. union counts every node
    once. Within one breakdown a node is in exactly one entry, the one for its
    exact set of feature values."
- The summary ranks nothing: no recommended partition, shape or GPU model, no
  sorting by capacity, no lowered floor.

## `usage`

`usage` estimates what the configured Marlowe project account has used and
what that costs at the packaged recharge rates, per calendar month and rate
period, for the whole account, for the caller and for the other members as
one sum:

```text
shk --site marlowe usage --start YYYY-MM-DD [--end YYYY-MM-DD]
```

It is an estimate from Slurm accounting and the packaged rates, not the bill:
the site bills the research account (PTA) monthly, and `usage` shows no
balance and no invoice. It is read-only and free: one remote read per call,
which submits nothing and writes nothing, locally or remotely. Run it at
least 60 s apart, never before the `next_check_after` of the previous reply.

### Range and errors

- Marlowe only: on Sherlock, or any site without a packaged rate table, it
  is exit 3 `no_rates`, decided before any remote call; the hint names
  `shk --site marlowe usage`.
- The account is the configuration's `account`, required as for `submit`
  (exit 1 `config_required` without it); there is no `--account`.
- `--start` (required) and `--end` (optional) are dates `YYYY-MM-DD` in the
  site's time zone, `America/Los_Angeles`, whatever the time zone of the
  machine that runs `shk`; a date stands for midnight there. `--end` is
  exclusive and defaults to now; an `--end` after today is treated as now. A
  value that is not a date is a usage error (exit 2, text on stderr).
- `--start` must lie before the end of the range; otherwise the reply is
  exit 2 `invalid_range`, a JSON error document on stdout, before any remote
  call.
- Exit 1 `account_not_found`: the configured account is not one of the
  caller's associations. An unknown account and a range without usage both
  make `sreport` print no rows; only the association check tells them apart
  ([observed](validation/observed-marlowe.md#usage-accounting)).
- Exit 1 `malformed_read`: the read is incomplete (no end marker, or a Slurm
  client exited nonzero), a record does not parse, or the login record is
  missing; as for `resources`, the hint says to retry once after 60 s.

### Segments

The range is split into segments at these site-local dates, where they fall
inside it:

- every first day of a month;
- every start and end of a period of the rate table;
- the table's `firm_until`: its `read_on` date plus one calendar month, the
  same day, clamped to the month's last day (`2026-11-23` gives
  `2026-12-23`; `2027-01-31` would give `2027-02-28`).

Each segment lies in one month and either in one rate period or outside
every period. The last segment of a range that ends now ends `"now"`. A
segment that starts on or after `firm_until` is provisional: the site gives
at least one month's notice before an increase, so the table is known to
hold only until then. The packaged table, its source page and the date it
was read are recorded in
[Marlowe policy](marlowe-policy.md#left-out-of-the-rules-files).

### What it reads

The one remote read runs `usage.sh` behind Marlowe's Slurm prelude. The
program runs its tools with `TZ` set to the rate table's time zone
(`America/Los_Angeles`), so `sreport` reads its dates as midnights there and
`sacct` prints its times there, whatever `TZ` the caller's environment holds
(one that `~/.bashrc` exports, or one that the local executor inherits on a
login node or inside a job). It prints the caller's login (`id -un`) and the
output and exit code of:

- `sacctmgr -nP show assoc where user=LOGIN account=ACCOUNT format=account`,
  the association check;
- for each segment,
  `sreport -P -t seconds -T cpu,gres/gpu cluster AccountUtilizationByUser Accounts=ACCOUNT Start=FROM End=TO`,
  with `End=now` for the last segment of a range that ends now;
- `sacct -X -D -n -P -u LOGIN -A ACCOUNT -S START -E END --format=JobIDRaw,State,AllocTRES,ElapsedRaw,Start,End`
  over the whole range: the caller's runs in this account, each run of a
  requeued job on a row of its own, whole runs selected by overlap.

### Usage and cost

- `account` is the account's sreport row (empty Login), `own` the row of the
  caller's login (`user`), and `others` the account minus `own`. Other
  members are never named: no other login or name appears in the reply.
- `own_runs` comes from `sacct`. A row without a known Start (a job that
  never started) is skipped, and a running row (End `Unknown`) ends now.
  Each run counts once in every segment that its wall-clock interval
  overlaps: its ElapsedRaw is shared among those segments in proportion to
  the overlap (all of it when Start equals End), times the `cpu` and
  `gres/gpu` counts of its AllocTRES. Runs are summed per segment and per
  first word of State (`COMPLETED`, `PREEMPTED`, `FAILED`, `CANCELLED` and so
  on). `own_runs` shows how much of the caller's usage came from preempted,
  failed and requeued runs; `own` does not use it, and the two come from
  different Slurm reads, so near the end of a range that ends now, which
  sreport rolls up hourly, they can differ.
- A segment's cost is `(gpu_seconds x gpu_hour + cpu_seconds x cpu_hour) / 3600`
  at the prices of its period: one division by 3600 of an exact numerator,
  so a cost exactly on a half cent rounds up. Each cost in `total` is the
  sum of those numerators over the segments it covers, divided once by 3600.
  Hours and money are strings rounded half up to 0.01 (hours and dollars);
  seconds are integers. Totals sum the unrounded values, so a total need not
  equal the sum of the rounded segment strings.
- A segment without a packaged rate (before the table's first period, in a
  gap between periods or after its last end) has `rate` null and every
  `cost` null. Its usage counts in the seconds and hours of `total` and in
  `unpriced_gpu_hours` and `unpriced_cpu_hours`, and `total.cost_complete` is
  false: every cost of `total` sums the priced segments only and is a lower
  bound.
- A provisional segment is priced at its period's prices; its cost counts in
  the cost of `total` and, separately, in `provisional_cost`.

### Reply keys

After `schema_version` and `ok`:

```text
{"executor": ..., "site": "marlowe", "account": ACCOUNT, "user": LOGIN,
 "range": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD" | "now"},
 "rates": {"source": URL, "read_on": DATE, "firm_until": DATE, "tier": "basic",
           "tier_text": TEXT, "currency": "USD", "covered": {"start": DATE, "end": DATE}},
 "segments": [SEGMENT, ...],
 "total": {"account": TOTAL, "own": TOTAL, "others": TOTAL, "cost_complete": BOOL},
 "warnings": [TEXT, ...], "assumptions": [TEXT, ...],
 "queried_at": ..., "next_check_after": ...}

SEGMENT = {"month": "YYYY-MM", "start": DATE, "end": DATE | "now",
           "reported": {"start": TIME, "end": TIME} | null,
           "rate": {"gpu_hour": PRICE, "cpu_hour": PRICE} | null, "provisional": BOOL,
           "account": AMOUNT, "own": AMOUNT, "others": AMOUNT,
           "own_runs": {"runs": N, "by_state": {STATE: {"runs": N, "gpu_seconds": N,
                        "cpu_seconds": N, "gpu_hours": HOURS, "cpu_hours": HOURS}, ...}}}
AMOUNT  = {"gpu_seconds": N, "cpu_seconds": N, "gpu_hours": HOURS, "cpu_hours": HOURS,
           "cost": MONEY | null}
TOTAL   = AMOUNT + {"provisional_cost": MONEY, "unpriced_gpu_hours": HOURS,
                    "unpriced_cpu_hours": HOURS}
```

- `range.end` is `--end`, or `"now"` without it or when it lies after today.
- `rates` describes the packaged table: the page it was read from
  (`source`), the date it was read (`read_on`), `firm_until`, the tier
  (`basic`; `tier_text` "Basic Access: base project account, QOS normal,
  partition preempt"), the currency and `covered`, from the start of its
  first period to the end of its last.
- `segments` are in date order. `reported` is the window that the segment's
  sreport banner names, site-local times as sreport prints them, and null
  when sreport printed no banner; for a segment that ends now, its end is the
  end of the current hour. `rate` holds the period's prices, null for an
  unpriced segment.
- `cost_complete` is false when a segment has no packaged rate.
  `provisional_cost` sums the costs of the provisional segments, and
  `unpriced_gpu_hours` and `unpriced_cpu_hours` the hours of the unpriced
  ones.
- N is an integer; PRICE, MONEY and HOURS are decimal strings, MONEY and
  HOURS with two decimals (`"3.50"`); `rate` keeps the table's prices as
  written (`"0.25"`, `"0.005"`).

`warnings` holds, in this order, with the values of the reply in place of
the uppercase words:

1. for each segment without a packaged rate, "START to END: no packaged
   rate; usage shown, not priced", with that segment's start and end;
2. once, when a segment is provisional, "usage from FIRM_UNTIL on is priced
   at the table read on READ_ON; the site may have announced a new rate
   since: check SOURCE or upgrade shk";
3. once, when a segment lies after the table's last end, "the rate table
   ends END: upgrade shk for later rates", END being `covered.end`.

`assumptions` holds five fixed sentences:

1. "An estimate from Slurm accounting and the packaged rates, not the bill;
   the site bills the research account (PTA) monthly."
2. "Every run counts for its whole elapsed time, preempted, failed and
   requeued runs included; own_runs.by_state shows their share."
3. "CPU time and GPU time are both priced, the CPUs of GPU jobs included."
4. "The 5,000 free introductory GPU-hours are not applied: they are a
   separate -free account (QOS medium, partition batch), not this account."
5. "sreport rolls usage up hourly, so the newest hour may be missing."

Report the warnings and the assumptions together with the numbers. Whether
the site bills preempted, failed and requeued runs is not known; `usage`
counts them, and `own_runs` shows their share.

## `allocation`

`allocation` verifies an explicit local worker PID, own UID, physical job/array
identity, current host and optional numeric step membership.

- It preserves actual resources, node records, raw records and hashes; missing
  counts remain null and no project resource policy is inferred.
- It refuses SSH, exited/reused PIDs and ambiguous or contradictory evidence; a
  scheduler that does not answer is a retryable read failure, never
  non-membership.
- Its `gpu_sku_candidates` list the `GPU_SKU:` features of each node record as
  candidates for the GPU model, with an `ambiguous` flag and the source fields;
  it never states which device the job got.
- On Marlowe it is `shk --site marlowe --executor local allocation ...`, and
  every entry of `gpu_sku_candidates` has empty `candidates`: Marlowe's nodes
  carry no `GPU_SKU:` feature, and their GRES is untyped.

See [the allocation contract](allocation.md) for the JSON schema.

## `release` and `requeue`

`release` checks one exact ID, current UID, expected name/token and user hold
immediately before `scontrol release`.

`requeue --self` has no arbitrary ID option. It requires:

- the local allocation (`SLURM_JOB_ID`);
- actual Slurm PID membership in that physical job;
- current UID and name, and the token only when `--expect-token` is given;
- RUNNING state;
- a listed, non-borrowed partition and Requeue=1, which `submit` sets by
  default only for a `requeue=yes` partition alone or a set with a
  `requeue=yes` member (Sherlock's `owners`, Marlowe's `preempt`).

These are read from Slurm's record of that physical job, which also names the
target: an array element is requeued as its `ArrayJobId_ArrayTaskId`, never the
bare array ID, which would requeue every element; inherited `SLURM_ARRAY_*`
variables are not trusted. The partition is the one the job runs in, so an
attempt of a set with `owners` can requeue itself on every member. On a
listed, non-borrowed partition a job without Requeue is refused `policy`; a
job on a borrowed or unlisted partition is refused `partition`.

For both commands, a refusal is exit 3 and keeps Slurm's message when a query
failed; a nonzero `scontrol` mutation is exit 5 with `scontrol ACTION exit RC`
and Slurm's message in `detail`, and a lost reply is exit 5 too. Slurm
ownership checks still apply, and concurrent user changes can race the
identity read. Checkpoint durability and retry limits belong to the caller.

## `update`

`update` changes one field group of one own job in place, after identity
checks on every record that Slurm holds for it. The job keeps its job id, so
jobs that depend on it (`--after-ok`) still wait for it.

### Field groups

| Group | Options | Slurm key | Every record | What may change |
|---|---|---|---|---|
| time | `--time DUR` | `TimeLimit` | `PENDING` | a decrease, not below `TimeMin` |
| partition | `--partition P[,P...]` | `Partition` | `PENDING` | a listed, non-borrowed partition or set whose requeue default, on when a member allows requeue, equals the job's Requeue flag |
| features | `--constraint X`, `--prefer X` or both | `Features`, `Prefer` | `PENDING` | a new nonempty value |
| throttle | `--throttle M` | `ArrayTaskThrottle` | any state | an array's run limit, 1 to 1000 |

Give exactly one group per call. Zero or several groups are exit 1
`spec_invalid`, with a hint to run one update per field: Slurm validates and
commits the keys of one `scontrol update` one at a time, without rollback, so a
request with several fields can fail with some of them applied
([source-confirmed](validation/observed-slurm.md#job-updates)). `--constraint`
and `--prefer` are one group and go in one request, because Slurm tries the
preference instead of the constraint, not as their intersection: both must
carry every hard requirement. A `--constraint` alone leaves a stored Prefer as
it is, and Slurm still tries that Prefer first.

- `--job-id` takes a plain job id or an array's ArrayJobId, `N` only. An update
  addresses the whole job or the whole array, every record that Slurm holds for
  it, so `N_TASK` is exit 1 `spec_invalid`.
- `--expect-name` is required and nonempty, any name as for `release`, and must
  equal JobName on every record.
- `--expect-token` is optional, as for `requeue`: when given it must be a valid
  token (exit 1 `spec_invalid` otherwise) and equal the Comment on every
  record.

### Offline checks

These run before any remote call, without network; each failure is exit 1
`spec_invalid` unless stated otherwise:

- `--time` takes the `submit --time` grammar (`2h`, `90m` or `H:MM:SS`, above
  zero), rounded up to whole minutes.
- `--partition` takes the checks of a `submit` value, in the order of
  [partition lists](#partition-lists): an unlisted member is exit 3
  `unknown_partition`, a repeated member exit 1 `spec_invalid`, a member
  without batch jobs exit 3 `batch_not_allowed` and an incompatible set exit 3
  `partitions_incompatible`. A single borrowed partition (`btrippe`, `possu`)
  is exit 3 `borrowed_not_allowed`, with the hint "cancel, run shk occupancy,
  then resubmit with --courtesy-ack"; a set with a borrowed member is already
  `partitions_incompatible`. The table is the selected site's: on Marlowe it
  lists `preempt` alone.
- `--constraint` and `--prefer` take a nonempty value of at most 1024 bytes,
  made of letters, digits and `_ . : + * & | ( ) [ ] -` only: whitespace never
  matches a feature and would break the one-line re-read, Slurm stores `,` as
  `&` (write `&`), and `=` could forge a field of the record. An empty value,
  which would clear the field, is not supported, and neither is the literal
  `(null)`, which Slurm prints for an unset value.
- `--throttle` takes a decimal from 1 to 1000, the per-array task maximum; 0,
  Slurm's "no limit", is not accepted.

### Remote checks

`update.sh` reads `scontrol show job N --oneliner` once and keeps the lines
that start with `JobId=`: the job's record, or every record of the array (the
meta record and every split task still in the controller, finished ones
included). Before any change it refuses with exit 3 `remote_refused`, message
`update: SHK_REFUSED <reason>` with Slurm's text where a read failed; nothing
is dispatched on any refusal. After the read (`query`), `ambiguous` and `id`
look at every record first. Then each record in turn, in the order Slurm
prints them, goes through `name`, `uid`, `token`, `state` and the checks of
the field in the order of the table, so the first record that fails one names
the reason. Last, a partition request reads each requested member, one at a
time, and checks every record's TimeLimit against its MaxTime
(`partition_query`, then `maxtime`):

| Reason | Refused when |
|---|---|
| `query` | the `show job` read failed |
| `ambiguous` | there is no record, or a record's leading fields do not parse |
| `id` | no record has JobId N; N is a split array task's own id; or a job that is not an array has several records |
| `name`, `uid`, `token` | JobName is not NAME, UserId is not the caller, or Comment is not the given token |
| `state` | time, partition, features: a record's JobState is not exactly `PENDING` |
| `time` | TimeLimit is not `[D-]HH:MM:SS` (`UNLIMITED`, `Partition_Limit`), or the requested minutes exceed it |
| `timemin` | the requested minutes are below TimeMin (`N/A` is 0) |
| `requeue` | Requeue differs from the target's requeue default, which is on when a member allows requeue |
| `gpus` | the target does not allow GPUs and the job requests them (`gres/gpu` in ReqTRES or a TresPer field) |
| `partition_query` | the `scontrol show partition` read of a target member failed |
| `maxtime` | TimeLimit exceeds a target member's MaxTime (`UNLIMITED` passes) |
| `array` | throttle: the job is not an array |
| `borrowed` | throttle: a member of a record's Partition is borrowed and the throttle would rise (no throttle is no limit, so any value lowers it) |

The partition checks hold a move to the rules of a submission: a listed,
non-borrowed partition or set whose requeue default, on when a member allows
requeue, equals the job's Requeue flag, GPUs only where the target allows
them, and a time limit within every member's MaxTime. Slurm does not check the
GPUs of a moved job and, unless partition limits are enforced at update time,
accepts a time limit above MaxTime: such a job would pend instead of being
refused. On Sherlock, where `owners` is the one `requeue=yes` partition:

- a requeueable job moves only to `owners` or a set with `owners`, any other
  job only to a target without it;
- dropping `owners` from a pending set (`owners,gpu` to `gpu`) is therefore
  cancel and resubmit for a job submitted with the default requeue;
- a job submitted `--no-requeue` to a set with `owners` cannot be moved to a
  set with `owners`, its own included: it is refused `requeue`, not
  `unchanged`, because the requeue check comes first;
- the job's current partitions are not checked, so a job pending on a
  borrowed or unlisted partition can move to a listed non-borrowed target
  with its requeue value.

### Outcome and reply

When every record already shows the requested value (the same minutes, the
same set of partitions in any order, the same Features and Prefer text, the
same throttle) the reply is `unchanged` (exit 0) and nothing is dispatched.
Otherwise `update.sh` runs exactly one `scontrol update JobId=N K=V [K=V]`,
each `K=V` one argv element (`TimeLimit=M` in whole minutes, `Partition=` the
value as given, `Features=`, `Prefer=`, `ArrayTaskThrottle=M`), never retries
it, and re-reads every record. The outcome comes from that re-read alone,
whatever `scontrol` returned:

- `updated` (exit 0) when the re-read has at least one record and every record
  shows the requested value: TimeLimit equal to the minutes, the Partition set
  equal to the requested set, Features and Prefer equal to the given values,
  ArrayTaskThrottle equal to M.
- Otherwise exit 5 with `action: unknown`: `detail` names
  `scontrol update exit RC`, Slurm's text and the records that do not show the
  requested value, or that the re-read failed, and `next` names
  `shk status --job-id N --details`. A lost reply, or one without exactly one
  terminal marker, is exit 5 too.

The exit status of `scontrol update` does not say whether the change happened
([source-confirmed](validation/observed-slurm.md#job-updates)). A throttle
stored on an array exits 1 while finished split records are still in the
controller (`Job has already finished`), and reads as `updated` with that text
in `slurm_messages`; a partition can be committed before a later check returns
an error; a job_submit plugin can reject or rewrite the request; and a lost
reply reads the same whether or not the request reached the controller. A value
that a plugin rewrote, or a drained or inactive member that Slurm replaced by
its Alternate or dropped, therefore reads as exit 5, settled by the status read
in `next`.

The reply, after `schema_version` and `ok`:

```text
{"action": "updated" | "unchanged", "job_id": "N", "name": NAME,
 "submission_token": TOKEN | null, "field": "time" | "partition" | "features" | "throttle",
 "requested": {SLURM_KEY: VALUE, ...}, "before": [RECORD, ...], "after": [RECORD, ...],
 "slurm_messages": TEXT | null, "executor": ..., "queried_at": ..., "next_check_after": ...}
```

- `requested` holds the Slurm keys and values sent: `TimeLimit` (minutes),
  `Partition`, `Features` and `Prefer` as given, or `ArrayTaskThrottle`.
- `before` holds every record of the first read and `after` every record of
  the re-read. A RECORD is `{job_id, array_task_id, state}` plus the field's
  keys as Slurm printed them: `TimeLimit` and `TimeMin`; `Partition` and
  `Requeue`; `Features` and `Prefer`; or `ArrayTaskThrottle`, null when the
  record prints none.
- For `unchanged`, `after` is `[]` and `slurm_messages` is null. For `updated`,
  `slurm_messages` keeps Slurm's stderr and stdout text when there was any: a
  nonzero exit with every record applied, or a plugin message.

### Effects and limits

- A held job stays held: an update neither releases nor sets a hold, so
  release it with `shk release` when ready (on a borrowed partition, releasing
  counts as submitting). For a job that is not held, a successful update can
  reset Reason to None until the scheduler sets it again.
- The job keeps its job id, its dependencies (`singleton`, `afterok`, `aftercorr`), its
  begin time, its QOS and its requeue flag.
- A partition move can lower the job's priority for a while: under
  `AccountingStorageEnforce=limits` without `PriorityFlags=ACCRUE_ALWAYS`, the
  move zeroes the job's accrue time, so its age factor dips until the next
  scheduler pass and restarts from the move where accrue limits
  (`MaxJobsAccrue`, `GrpJobsAccrue`) apply. Sherlock's settings are not known.
- Features are not checked per partition: Slurm checks feature names against
  the union of all node features in the cluster, so a feature that no node of
  the job's partitions has is accepted and the job never starts. Check the
  names on the job's partitions with `shk resources --partition P` first.
- A shorter time limit must still fit the work or its checkpoint scheme. Slurm
  has no "only if pending" condition: a job that starts between the read and
  the dispatch still gets the shorter limit (`after` then shows it running, and
  Slurm ends it if the limit is below its elapsed time), while a partition or
  features change then fails and reads as exit 5.
- `update` writes no file: the frozen spec under `<run-dir>/.shk/` stays the
  request as submitted, Slurm's records carry the current one, and the reply
  carries the records before and after. `status --task` therefore decides
  `current.ran_on` from the spec: a job moved from one partition to a set
  shows no `ran_on`, and a job submitted to a set keeps it.

Not supported, by design: CPUs, memory, GPUs, tasks, the array size, the
script, the signal, dependencies, the requeue flag, the begin time, the comment
or token, nice, clearing a constraint or preference, a throttle of 0, an
element `N_TASK`, and the time, partition or features of a job with a record
that is not pending (a running job, or an array with a started task). The CPU
thread budget environment is fixed at submission, a change of GPUs or memory
changes what the script can use, and a change of several fields can apply
partially. For these, cancel the job (`shk cancel`) and submit it again with
`--resubmit REASON`.

## Controllers inside a job

On Sherlock a bounded deterministic workflow manager may run inside its
allocated Slurm job and call `shk --executor local` to submit/poll authorized
later compute stages at intervals of at least 60 seconds, with no workstation
dependency; `shk --executor local wait` is such a poll. This does not
authorize scheduling future agent or LLM sessions. Controllers own their
bounded retries, checkpointing, scientific validation and accounting.
Call the project's install by its absolute path, as
[inside jobs and controllers](install.md#inside-jobs-and-controllers) shows.

Inside a Marlowe job, where every job and every attempt is billed, the
toolkit is stricter. `shk` calls are steps of the job's own work, written
`shk --site marlowe --executor local ...` and called by the absolute path of
an environment with Python 3.11 or newer: `requeue --self` before the
walltime, `allocation`, `manifest`, `status --job-id` of the job itself, and
at most a `submit` of a fixed next stage. The user's authorized bound covers
every job the script can submit and every attempt; the stage list is fixed
and finite, and no job submits its own kind again. No `shk wait` and no
status loop run inside a Marlowe job, since a job that waits is billed idle
time: stages chain with `--after-ok`, and the wait runs on the workstation or
in a login-node session. No job starts or schedules an agent or LLM session.
`requeue --self` there needs `preempt`, the one Marlowe partition whose
profile allows requeue. The Marlowe skill
(`src/sherlock_kit/data/skills/sherlock-kit-marlowe/SKILL.md`, section
"Inside a job") holds a job-script template for the walltime, and
[inside a Marlowe job](install.md#inside-a-marlowe-job) shows the commands
and which of them need `--project-dir`. One CPU-only job on Marlowe ran
`allocation`, `status --job-id`, `submit --preflight`, the template's
`requeue --self` with a second attempt, and `manifest`
([observed](validation/observed-marlowe.md#shk-inside-a-batch-job)); a
`submit` that creates a job from inside one, array elements and GPU jobs are
tested offline against Marlowe-shaped records only.

## `exec`

`exec` runs one command on the site's control host, or on this machine when
`shk` runs on the cluster, and is the one `shk` command that runs a command
the caller chooses. It is also the one command outside the JSON replies and
the exit-code table: stdin is forwarded, stdout and stderr stream through
unchanged, and the exit status is the command's.

```sh
shk exec <<'EOF'
sh_part
tail -n 80 "$SCRATCH/demo/runs/NAME/slurm-123.out"
EOF
shk exec -- cat /etc/agents/AGENTS.md /etc/agents/slurm.md
shk exec --timeout 15m -- srun --partition=dev --time=10 --cpus-per-task=2 --mem=4G bash -l -s < check.sh
shk exec -- ssh -oBatchMode=yes -oConnectTimeout=20 NODE bash -s < look.sh
shk --site marlowe exec <<'EOF'
squeue --me
EOF
```

### Forms

- Script form, without CMD: the command is `bash -l -s`, a login bash that
  reads its script from stdin, so the login environment of the cluster is
  there (on Sherlock `module`, `ml`, `sh_part`, `$SCRATCH` and
  `$GROUP_HOME`). A bare `--` without CMD is the script form too. When stdin
  is a terminal, the script form is a usage error (exit 2) before anything
  runs, since a login bash would wait for input.
- Argv form, `-- CMD [ARG ...]`: exactly that argv. It travels as one remote
  command that the remote shell splits back into the same words, as every
  `shk` call is sent, so nothing is expanded on the cluster: an argument
  such as `$HOME`, `*` or `a;b` arrives literally. stdin is forwarded in this
  form too, as in `shk exec -- bash -s < script.sh`.
- The caller's own shell expands the words before `shk` sees them: in
  `shk exec -- ls $SCRATCH` typed on a workstation, `$SCRATCH` is the
  workstation's, usually empty. Cluster variables, and pipes and
  redirections on the cluster, belong in the script form, with a quoted
  heredoc delimiter (`<<'EOF'`) so that the local shell leaves the script
  alone.

### Timeout

- `--timeout DUR` defaults to 120 seconds. DUR takes the forms of
  `wait --timeout`, `2h`, `90m` or `H:MM:SS`, and seconds such as `30s`; it
  is at least 1 second, with no upper bound. Another value is a usage error
  (exit 2).
- The cluster side bounds itself with GNU `timeout --kill-after=10s SECONDS`,
  which moves itself into a process group of its own when it can and
  signals that group with TERM when the time is up and with KILL 10 seconds
  later, so the command ends on the cluster also when the connection is
  gone. The exit status is then 124, or 137 after the KILL. The form
  depends on the executor:
  - With ssh the remote command is
    `sh -c 'timeout "$@"; exit' shk-exec --kill-after=10s SECONDS CMD ...`.
    The `sh` that waits for `timeout` is outside that process group, so it
    outlives the KILL, writes a line such as `Killed` on stderr and exits
    137, which ssh passes on. Without it `timeout` would die of the KILL
    itself, and ssh turns a remote death by signal into its own 255.
  - With the local executor the command is the bare
    `timeout --kill-after=10s SECONDS CMD ...`, and `timeout` is the local
    child that `shk` starts in a session of its own (on Marlowe the site
    environment's `sh` execs it). As the session leader it cannot leave the
    child's process group, so `timeout` and the command stay where the
    backstop and an interrupt reach them; under a waiting `sh` it would take
    itself and the command into a group of their own, which that kill
    misses. The KILL kills `timeout` too, which `exec` reports as 137
    (128 + 9).
- A local backstop: when the local child (ssh, or with the local executor
  `timeout`) still runs SECONDS plus 10, plus `connect_timeout` with ssh,
  plus 5 seconds after it started, `shk` kills the child's whole process
  group, writes a `shk: timeout: ...` line on stderr and exits 124. With ssh
  the line says that the remote side may still be running, and a hint line
  follows. An interrupt (Ctrl-C) kills that process group too. In both
  executors that is the local child's whole group: with ssh the local client
  (the remote `timeout` still bounds the command on the cluster), with the
  local executor `timeout`, the command and every process that stays in
  their group.
- An outer timeout that kills `shk` itself does not reach that process
  group: the local child runs on until `timeout` ends the command.
  Raise `--timeout` instead of wrapping `shk exec` in a shorter timeout.

### Exit statuses and streams

| Status | Meaning |
|---|---|
| the command's | the command ran and exited; a command killed by signal N gives 128 + N |
| 124 | the timeout fired: `timeout` or the local backstop |
| 137 | `timeout` sent KILL 10 seconds after TERM: the exit status of the waiting `sh` with ssh, the KILL of `timeout` itself (128 + 9) with the local executor |
| 255 | `shk` failed before or during the dial, or ssh failed (OpenSSH's own exit 255) |
| 2 | usage error, the script form with stdin on a terminal included |

- A command that itself exits 2, 124, 137 or 255 looks the same as these
  cases, as with ssh; a usage error prints `usage:` on stderr.
- stdin, stdout and stderr are those of `shk`, inherited: `exec` captures,
  parses and filters nothing and adds nothing to stdout, so the command's
  output arrives as it is written. Sherlock prints its banner line
  (`Automated tools: read and follow /etc/agents/AGENTS.md ...`) on stderr,
  and it reaches stderr unchanged.
- A failure of `shk` itself prints nothing on stdout and, on stderr, a line
  `shk: TOKEN: MESSAGE` and, when there is a hint, a line `shk: hint: HINT`.
  The tokens are those of the JSON errors: `auth_required` (no master; the
  hint is the login command for the user), `unavailable` (an unusable master
  or ssh client configuration, or a local command that cannot start),
  `config_invalid`, `site_mismatch`, `site_required` and `executor_invalid`.
  None of them dials.

### `exec` sites and executors

- With the ssh executor (on a workstation) `exec` first asks the local
  control socket (`ssh -O check`) and then dials the control host with the
  options of every `shk` call (`-oBatchMode=yes`, `-oProxyCommand=false`,
  `connect_timeout` and the rest), so it never starts a login. It never uses
  the data host; on Marlowe the one alias `marlowe-plain` is both.
- With the local executor (a login node or a job, detected as for every
  command, or `--executor local`) the same command, with the same timeout
  under a bare `timeout` (see [Timeout](#timeout)), runs on this machine.
- `exec` runs on a site other than Sherlock only when `--site` names it. A
  found configuration of another site, such as a Marlowe project, without
  `--site` is exit 255 `site_required`, with the hint
  `shk --site marlowe exec ...`, before any dial: `exec` prints no reply
  whose `site` key would show where the command ran. A `--site` that differs
  from the configuration found is `site_mismatch`, as for every command.
  Without a configuration `--site` alone decides, and without either the
  site is Sherlock.
- On Marlowe the command runs behind the site's Slurm client environment, in
  both forms and with both executors: `sh -c` with
  `data/remote/site-env.sh` appends `/cm/shared/apps/slurm/current/bin` to
  `PATH` and sets `SLURM_CONF`, then runs the bounded command, as every
  `shk` program on Marlowe does. Whether the login bash of the script form
  keeps that `PATH` on Marlowe is not observed.
- Billing: on Marlowe `exec` can run `srun`, `salloc` or `sbatch`, which
  start billed jobs, and it has no mechanical guard against them. The
  Marlowe rules keep job submission, updates and cancellation to `shk`, and
  `srun` and `salloc` to the user's authorization.

`exec` has no content policy (what to run is the rules' concern), no JSON,
no retries and no pty (`ssh -T`), and it writes no state or file, locally or
remotely.

## `push`

`push` rsyncs LOCAL/ through the DTN into an absolute REMOTE under
`remote_root` (`--anywhere` lifts that) and never deletes.

- Pushed files keep their local modification times (`rsync -t`, so a re-push
  skips unchanged files instead of rewriting them); inputs that are old
  locally can therefore be purge-eligible on scratch soon after a push.
- REMOTE's parent must already exist. For a new remote root, push a staging
  directory containing `inputs/` to the root itself, for example
  `shk push staging/ /scratch/users/USER/demo` when `/scratch/users/USER`
  exists.
- Check for exit 0 before submitting a job that needs those inputs: a failed or
  timed-out push can leave a truncated file under its final name, also where a
  complete older copy was, so rerun it to exit 0 before any job reads REMOTE.
- On Marlowe the data host is `marlowe-plain`, the login-node alias: Marlowe
  has no transfer node for rsync, and large data goes through Globus, outside
  `shk`. A push whose REMOTE has no parent fails with rsync exit 11
  (`transfer_failed`): create `remote_root` once before the first push, as
  [remote root on Marlowe](install.md#remote-root-on-marlowe) shows.

## `pull`

`pull` is payload-only: the stage, and so LOCAL, holds exactly the regular
files that `REMOTE/SHA256SUMS` lists, and the directories they imply.

- `SHA256SUMS` itself is not staged and not promoted; the receipt keeps the
  sha256 of the `SHA256SUMS` text that pull read (`manifest_sha256`).
- A manifest lists files only, so an empty remote directory is not created
  locally: a validator must not require one, and must not create one.

`pull` copies exactly the listed files into a private stage beside LOCAL,
verifies them, runs the optional validator and renames the stage onto LOCAL.
With NAME the last component of LOCAL:

- the stage is `.NAME.shk-stage` (a rerun resumes it);
- `.NAME.shk-lock` serializes concurrent pulls;
- the receipt is `.NAME.shk-receipt.json`;
- `--replace` keeps the previous copy as `.NAME.shk-old-<UTC>`.

Projects can gitignore `.*.shk-*`. LOCAL's parent must exist: pull creates
LOCAL, never its parent.

The validator runs from the project root (the directory of the configuration
file) with the stage directory as its last argument, passes with exit 0 and
must treat the stage as read-only: nothing re-verifies the stage after the
validator, and whatever it writes is promoted with the data. The kit does not
enforce this obligation.

An error while the remote side enumerates REMOTE (an unreadable subdirectory,
for example) is exit 1 `remote_failed` with `find`'s message, and nothing is
promoted.

`already_present` means that the receipt beside LOCAL names this manifest;
LOCAL itself is not verified again: the pull reads `SHA256SUMS` once more,
compares its digest with the receipt, reads no file of LOCAL and runs no
validator, so that reply rests on the receipt of the earlier pull.

The `pulled` and `already_present` replies end with the constant
`payload_contract`:

```json
{"name": "payload-only", "version": 1, "verified_against": "SHA256SUMS", "manifest_in_payload": false, "empty_directories_preserved": false, "validator_must_not_write_stage": true}
```

It describes what a pull promotes, and `validator_must_not_write_stage` states
the validator's obligation.

## `manifest`

The job writes `out/SHA256SUMS` as its last step (`shk manifest out`, or the
`sha256sum` one-liner in the skill), over its output directory, never the run
directory itself; `shk pull` verifies every file against it before the copy
appears under LOCAL. `manifest` runs inside jobs and never uses the network.

## `doctor`

`doctor` is read-only and offline: it checks Python, ssh, rsync, the
configuration and both SSH masters. `--remote` also runs one read-only program
on Sherlock.

- It checks the site of the command. A `site_mismatch` is a problem (exit 1)
  with `executor` null, `masters` `{}` and no remote run; with an invalid
  configuration it checks the defaults of the site that `--site` names.
- On Marlowe, where both hosts are `marlowe-plain`, it runs one
  `ssh -O check` and reports that state for both `masters` keys. `--remote`
  runs its program through the site's Slurm environment, and the reply has no
  `site_instructions` key and no `/etc/agents` warning.

## `rules` and `install-skill`

- Rules: `src/sherlock_kit/data/rules/workstation.md` (agents on a workstation)
  and `cluster.md` (agents on Sherlock), at most 7 KiB each, each ending with
  the partition profiles generated from `data/partitions.json`. Read them
  directly with `shk rules workstation` or `shk rules cluster` when they are
  not already loaded.
- Skill: `src/sherlock_kit/data/skills/sherlock-kit/SKILL.md`, for Claude Code
  and Codex alike.
- `install-skill` copies the agent skill into a project (`.claude/skills/` and
  `.agents/skills/`) and, with `--rules`, the rules into `.claude/rules/`
  (Codex gets a hint instead); `--check` exits 1 when a copy is missing or
  stale. Use the project environment's `shk install-skill --project .`
  (optionally `--rules workstation` or `--rules cluster`).
- When `~/.claude/rules/sherlock-kit.md` exists, `install-skill --rules` skips
  the project copy, because Claude Code already loads that file; `--force`
  copies it anyway.
- Marlowe: `shk --site marlowe rules workstation` and
  `shk --site marlowe rules cluster` print
  `src/sherlock_kit/data/rules/marlowe-workstation.md` (agents that drive
  Marlowe from a workstation) and `marlowe-cluster.md` (agents on a Marlowe
  login node), at most 7 KiB each, each ending with the partition profiles
  generated from `data/partitions-marlowe.json`. The skill is
  `src/sherlock_kit/data/skills/sherlock-kit-marlowe/SKILL.md`.
- `shk --site marlowe install-skill --project DIR` copies that skill to
  `.claude/skills/sherlock-kit-marlowe/SKILL.md` and
  `.agents/skills/sherlock-kit-marlowe/SKILL.md` and, with `--rules`, the
  Marlowe rules to `.claude/rules/sherlock-kit-marlowe.md`; that copy is
  skipped when `~/.claude/rules/sherlock-kit-marlowe.md` exists (`--force`
  copies it anyway), and the Codex hint names `shk --site marlowe rules KIND`.
  The copies of both sites live side by side in one project.
  `install-skill --help` names the Sherlock paths.
- The Marlowe paths are provisional: unlike the Sherlock rules and skill, they
  are not contract paths yet.

Sherlock's own `/etc/agents/AGENTS.md` takes precedence over the packaged
rules; [Sherlock policy](sherlock-policy.md) records where each site rule lands.
Marlowe has no such file: its documentation is the site policy, and
[Marlowe policy](marlowe-policy.md) records where each Marlowe rules sentence
comes from.
