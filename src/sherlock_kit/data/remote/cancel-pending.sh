# shk cancel --job-id (N NAME LIST): one scancel --ctld of N_[LIST], never retried. The controller
# matches each element of LIST, the owner, NAME and the state PENDING under one lock and cancels
# only what matches; without --ctld scancel filters an earlier snapshot itself, so a SCANCEL_* or
# SLURM_* variable must not steer it. Every line of scancel is printed as SHK_ERR|, uncut (with
# --verbose one names each index), then SHK_DISPATCHED <rc>, which is 0 whatever was cancelled.
for v in $(env | sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p"); do
    case $v in SLURM_CONF) ;; SBATCH_* | SQUEUE_* | SACCT_* | SCANCEL_* | SCONTROL_* | SLURM_*) unset "$v" ;; esac
done
LC_ALL=C
export LC_ALL
out=$(scancel --ctld --verbose --user="$(id -u)" --name="$2" --state=PENDING "$1_[$3]" 2>&1 </dev/null)
rc=$?
[ -z "$out" ] || printf "%s\n" "$out" | sed "s/^/SHK_ERR|/"
printf "SHK_DISPATCHED %s\n" "$rc"
