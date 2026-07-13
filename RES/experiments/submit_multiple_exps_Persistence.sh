# exps_name=("EXP2_AIRES" "EXP2.1_AIRES" "BASE0_AIRES")
# exps_name=("BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl" "BASE5_ctrl")
exps_name=($(printf "EXP15_Persistence %.0s" {1..1}))

for exp_name in "${exps_name[@]}"; do
    qsub -v EXP_NAME="$exp_name" /path/to/AI-RES/RES/experiments/submit_job_derecho_Persistence.pbs
    sleep 2
done