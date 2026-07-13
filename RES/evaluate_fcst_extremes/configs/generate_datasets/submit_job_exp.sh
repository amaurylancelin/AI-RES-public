exps_name=($(printf "EFE3_AIRES %.0s" {1..2}))
# exps_name=($(printf "EFE2_ctrl %.0s" {1..1}))
# exps_name=($(printf "debug %.0s" {1..1}))


for exp_name in "${exps_name[@]}"; do
    # qsub -v EXP_NAME="$exp_name" /path/to/AI-RES/RES/evaluate_fcst_extremes/configs/generate_datasets/submit_job_debug.pbs
    qsub -v EXP_NAME="$exp_name" /path/to/AI-RES/RES/evaluate_fcst_extremes/configs/generate_datasets/submit_job_AIRES.pbs
    sleep 3
done