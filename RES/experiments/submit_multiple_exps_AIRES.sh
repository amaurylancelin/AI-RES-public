# exps_name=("EXP2_AIRES" "EXP2.1_AIRES" "BASE0_AIRES")
# exps_name=("EXP11_AIRES" "EXP11_AIRES" "EXP11_AIRES" "EXP11_AIRES" "EXP11_AIRES")
# exps_name=("EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES" "EXP13_AIRES")
exps_name=($(printf "EXP16_AIRES %.0s" {1..10}))


for exp_name in "${exps_name[@]}"; do
    qsub -v EXP_NAME="$exp_name" /path/to/AI-RES/RES/experiments/submit_job_derecho_AIRES.pbs
    sleep 6
done