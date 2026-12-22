# Read-only full own-UID queue/accounting evidence, plus queued physical job identities.
for v in $(env | sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p"); do
    case $v in SLURM_CONF) ;; SBATCH_* | SQUEUE_* | SACCT_* | SLURM_*) unset "$v" ;; esac
done
mode=$1 since=$2
shift 2
u=$(id -un) uid=$(id -u)
# Fields are separated by the ASCII unit separator, so "|" in comments and job names is data.
sep=$(printf "\037")
printf "SHK_USER %s\nSHK_UID %s\nSHK_HOST %s\n" "$u" "$uid" "$(uname -n)"
specs() { # NAME RUN_DIR: count the spec files, print the newest NAME.<jobid>.json as one line
    n=0 best=0
    for f in "$2/.shk/$1".*.json; do
        [ -f "$f" ] || continue
        n=$((n + 1)) id=${f%.json}
        id=${id##*.}
        case $id in "" | *[!0-9]*) continue ;; esac
        # By time, not by id: job ids start again at FirstJobId once MaxJobId is reached.
        if [ "$best" -eq 0 ] || [ -n "$(find "$f" -newer "$2/.shk/$1.$best.json")" ]; then best=$id; fi
    done
    printf "SHK_S|%s|%s\n" "$1" "$n"
    [ "$best" -eq 0 ] || printf "SHK_SPEC|%s|%s|%s\n" "$1" "$best" "$(head -c 65536 "$2/.shk/$1.$best.json" | tr "\n" " ")"
}

selector="" prefix=""
if [ "$mode" = ids ]; then
    for id in "$@"; do selector=${selector:+$selector,}$id; done
    set -- "--jobs=$selector"
elif [ "$mode" = all ]; then
    prefix=$1
    set --
else
    while [ $# -ge 2 ]; do
        selector=${selector:+$selector,}$1
        [ "$2" = - ] || specs "$1" "$2"
        shift 2
    done
    set -- "--name=$selector"
fi
queue() {
    # Expired IDs can reject an otherwise valid squeue read. Accounting keeps its exact selector.
    if [ "$mode" = ids ]; then set -- --array; fi
    format=$(printf "%s" "%i|%A|%T|%P|%M|%C|%V|%S|%e|%N|%U|%k|%j" | tr "|" "$sep")
    env TZ=UTC LC_ALL=C SLURM_TIME_FORMAT=standard SLURM_BITSTR_LEN=0 squeue -h --local -t all -u "$u" "$@" -o "$format"
}
scope() { # own rows of the requested IDs, or of names starting with the --all prefix
    if [ "$mode" = all ]; then
        awk -F "$sep" -v uid="$uid" -v prefix="$prefix" \
            "\$11 ~ /^[0-9]+$/ && \$11 == uid && index(\$13, prefix) == 1"
    else
        awk -F "$sep" -v wanted="$selector" -v uid="$uid" \
            "BEGIN { n=split(wanted, ids, \",\") } \$11 ~ /^[0-9]+$/ && \$11 == uid { \
            for (i=1; i<=n; i++) if (\$1 == ids[i] || \$2 == ids[i] || \
            (index(ids[i], \"_\")==0 && index(\$1, ids[i] \"_\")==1)) { print; break } }"
    fi
}
out=$(queue "$@")
rc=$?
if [ "$mode" != names ]; then
    # Restrict raw evidence before any scontrol lookup, including physical array element IDs.
    out=$(printf "%s\n" "$out" | scope)
    filter_rc=$?
    # Failed scoping cannot prove an empty queue; preserve any original RPC failure.
    if [ "$rc" -eq 0 ] && [ "$filter_rc" -ne 0 ]; then rc=$filter_rc; fi
fi
[ -z "$out" ] || printf "%s\n" "$out" | sed "s/^/SHK_Q|/"
printf "SHK_RC squeue %s\n" "$rc"
# scontrol supplies held request details absent from the portable squeue format, in UTC like
# squeue and sacct. One call per base job id: show job ARRAY_ID prints every element held.
bases=$(printf "%s\n" "$out" | cut -d "$sep" -f1 | sed "s/_.*//" | sort -u)
jrc=0
for id in $bases; do
    case $id in *[!0-9]*)
        jrc=1
        continue
        ;;
    esac
    job=$(env TZ=UTC LC_ALL=C SLURM_TIME_FORMAT=standard scontrol show job "$id" --oneliner) || jrc=$?
    [ -z "$job" ] || printf "%s\n" "$job" | sed "s/^/SHK_J|/"
done
printf "SHK_RC scontrol %s\n" "$jrc"
out=$(env TZ=UTC LC_ALL=C SLURM_TIME_FORMAT=standard SLURM_BITSTR_LEN=0 sacct -n -P --delimiter="$sep" --local --allocations --duplicates -u "$u" "$@" -S "now-${since}days" -E now --format=JobID%8192,JobIDRaw%128,Cluster%256,DBIndex,State%64,Partition%128,ElapsedRaw,AllocCPUS,AllocTRES%4096,Submit,Start,End,Restarts,ExitCode,NodeList%4096,UID,Comment%4096,JobName%4096)
rc=$?
[ -z "$out" ] || printf "%s\n" "$out" | sed "s/^/SHK_A|/"
printf "SHK_RC sacct %s\nSHK_END\n" "$rc"
