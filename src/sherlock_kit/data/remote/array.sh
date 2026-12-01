# Read-only own-UID evidence of the array N: SHK_USER, SHK_UID, SHK_HOST and the local scancel
# version (SHK_VERSION), every record the controller holds of N as SHK_J| (its error text too),
# SHK_RC scontrol <rc>, each pending job that depends on a job as SHK_D|, SHK_RC squeue <rc>, every
# accounting row of N with all its attempts as SHK_A|, SHK_RC sacct <rc> and SHK_END. scontrol runs
# first: packing the records makes the controller send accounting the index list of the array
# record. squeue without --array would fold a pending element, and so its dependency, into the row
# of its array. sacct gets no -S, so no attempt is too old to be listed.
for v in $(env | sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p"); do
    case $v in SLURM_CONF) ;; SBATCH_* | SQUEUE_* | SACCT_* | SCANCEL_* | SCONTROL_* | SLURM_*) unset "$v" ;; esac
done
TZ=UTC LC_ALL=C SLURM_TIME_FORMAT=standard SLURM_BITSTR_LEN=0
export TZ LC_ALL SLURM_TIME_FORMAT SLURM_BITSTR_LEN
u=$(id -un)
# Fields are separated by the ASCII unit separator, as in details.sh.
sep=$(printf "\037")
printf "SHK_USER %s\nSHK_UID %s\nSHK_HOST %s\n" "$u" "$(id -u)" "$(uname -n)"
printf "SHK_VERSION %s\n" "$(scancel --version </dev/null)"
out=$(scontrol show job "$1" --oneliner 2>&1 </dev/null)
rc=$?
[ -z "$out" ] || printf "%s\n" "$out" | sed "s/^/SHK_J|/"
printf "SHK_RC scontrol %s\n" "$rc"
out=$(squeue -h --local --array -u "$u" -t PENDING -o "%i${sep}%E" </dev/null)
rc=$?
[ -z "$out" ] || printf "%s\n" "$out" | sed -n "/after/s/^/SHK_D|/p"
printf "SHK_RC squeue %s\n" "$rc"
out=$(sacct -n -P --delimiter="$sep" --local --allocations --duplicates -u "$u" --jobs="$1" --format=JobID%8192,Cluster%256,State%64,Restarts,Submit,Start,End,NodeList%4096,UID </dev/null)
rc=$?
[ -z "$out" ] || printf "%s\n" "$out" | sed "s/^/SHK_A|/"
printf "SHK_RC sacct %s\nSHK_END\n" "$rc"
