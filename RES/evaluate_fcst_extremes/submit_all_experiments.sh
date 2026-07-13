#!/bin/bash
# ==============================================================================
# Batch Submission Script for PanguPlasim Ensemble Inference
# ==============================================================================
#
# Total Jobs: 48
#   - 24 single model jobs (0515, 0516)
#   - 24 6h+24h model jobs ((0515,0514), (0516,0517))
#
# Usage:
#   ./submit_all_experiments.sh [--dry-run] [--single-only] [--6h24h-only]
#
# Options:
#   --dry-run      Print commands without submitting (for verification)
#   --single-only  Only submit single model jobs (24 jobs)
#   --6h24h-only   Only submit 6h+24h model jobs (24 jobs)
# ==============================================================================

set -e

# Parse arguments
DRY_RUN=false
SINGLE_ONLY=false
SIX_H_24H_ONLY=false

for arg in "$@"; do
    case $arg in
        --dry-run)
            DRY_RUN=true
            ;;
        --single-only)
            SINGLE_ONLY=true
            ;;
        --6h24h-only)
            SIX_H_24H_ONLY=true
            ;;
        *)
            echo "Unknown option: $arg"
            echo "Usage: $0 [--dry-run] [--single-only] [--6h24h-only]"
            exit 1
            ;;
    esac
done

if [ "$DRY_RUN" = true ]; then
    echo "=== DRY RUN MODE - Commands will be printed but not executed ==="
    echo ""
fi

# ==============================================================================
# CONFIGURATION
# ==============================================================================

# Common settings
SEED="92"
CATEGORIES=("typical" "extremes")
REGIONS=("France" "Chicago")
LEAD_TIMES=("10" "5" "0")
ENSEMBLE_MEMBERS="100"
ENSEMBLE_MEMBERS_PER_PRED="10"
NUM_ICS="100"
USE_LEGACY_MODEL="true"

# Single model run numbers
SINGLE_RUN_NUMS=("0515" "0516")

# 6h+24h model pairs (6h_model,24h_model)
DUAL_MODEL_PAIRS=("0515,0514" "0516,0517")

# Base paths
OUTPUT_BASE_DIR="/glade/derecho/scratch/plyu/results/PanguPlasim/RES_eval"
SCRIPT_PATH="run_PanguPlasim_forecasts_6h_qsub.sh"

# ==============================================================================
# SUBMISSION FUNCTIONS
# ==============================================================================

JOB_COUNT=0
SINGLE_COUNT=0
DUAL_COUNT=0

submit_single_model_job() {
    local run_num=$1
    local category=$2
    local region=$3
    local lead_time=$4
    
    local output_dir="${OUTPUT_BASE_DIR}/ensemble_inference_${run_num}/seed${SEED}"
    local job_name="s_${run_num}_${category:0:3}_${region:0:2}_L${lead_time}"
    
    JOB_COUNT=$((JOB_COUNT + 1))
    SINGLE_COUNT=$((SINGLE_COUNT + 1))
    
    echo "[$JOB_COUNT] Single: $run_num | $category | $region | lead=$lead_time"
    
    if [ "$DRY_RUN" = true ]; then
        echo "    CMD: RUN_NUM=\"$run_num\" SEED=\"$SEED\" CATEGORIES=\"$category\" REGIONS=\"$region\" LEAD_TIMES=\"$lead_time\" OUTPUT_DIR=\"$output_dir\" qsub -V -N \"$job_name\" $SCRIPT_PATH"
    else
        RUN_NUM="$run_num" \
        SEED="$SEED" \
        CATEGORIES="$category" \
        REGIONS="$region" \
        LEAD_TIMES="$lead_time" \
        ENSEMBLE_MEMBERS="$ENSEMBLE_MEMBERS" \
        ENSEMBLE_MEMBERS_PER_PRED="$ENSEMBLE_MEMBERS_PER_PRED" \
        NUM_ICS="$NUM_ICS" \
        USE_LEGACY_MODEL="$USE_LEGACY_MODEL" \
        OUTPUT_DIR="$output_dir" \
        qsub -V -N "$job_name" "$SCRIPT_PATH"
        
        echo "    [SUBMITTED: $job_name]"
    fi
}

submit_6h24h_model_job() {
    local run_num_pair=$1  # e.g., "0515,0514"
    local category=$2
    local region=$3
    local lead_time=$4
    
    # Parse the pair
    local run_6h="${run_num_pair%,*}"
    local run_24h="${run_num_pair#*,}"
    
    local output_dir="${OUTPUT_BASE_DIR}/ensemble_inference_${run_6h}_${run_24h}/seed${SEED}"
    local job_name="d_${run_6h}${run_24h}_${category:0:3}_${region:0:2}_L${lead_time}"
    
    JOB_COUNT=$((JOB_COUNT + 1))
    DUAL_COUNT=$((DUAL_COUNT + 1))
    
    echo "[$JOB_COUNT] 6h+24h: ($run_6h,$run_24h) | $category | $region | lead=$lead_time"
    
    if [ "$DRY_RUN" = true ]; then
        echo "    CMD: RUN_NUM=\"$run_num_pair\" SEED=\"$SEED\" USE_6H_24H_MODEL=\"true\" CATEGORIES=\"$category\" REGIONS=\"$region\" LEAD_TIMES=\"$lead_time\" OUTPUT_DIR=\"$output_dir\" qsub -V -N \"$job_name\" $SCRIPT_PATH"
    else
        RUN_NUM="$run_num_pair" \
        SEED="$SEED" \
        USE_6H_24H_MODEL="true" \
        CATEGORIES="$category" \
        REGIONS="$region" \
        LEAD_TIMES="$lead_time" \
        ENSEMBLE_MEMBERS="$ENSEMBLE_MEMBERS" \
        ENSEMBLE_MEMBERS_PER_PRED="$ENSEMBLE_MEMBERS_PER_PRED" \
        NUM_ICS="$NUM_ICS" \
        USE_LEGACY_MODEL="$USE_LEGACY_MODEL" \
        OUTPUT_DIR="$output_dir" \
        qsub -V -N "$job_name" "$SCRIPT_PATH"
        
        echo "    [SUBMITTED: $job_name]"
    fi
}

# ==============================================================================
# PRINT SUMMARY
# ==============================================================================

echo "=============================================="
echo "PanguPlasim Batch Experiment Submission"
echo "=============================================="
echo ""
echo "Configuration:"
echo "  Seed:              $SEED"
echo "  Categories:        ${CATEGORIES[*]}"
echo "  Regions:           ${REGIONS[*]}"
echo "  Lead times:        ${LEAD_TIMES[*]} days"
echo "  Ensemble members:  $ENSEMBLE_MEMBERS"
echo "  Num ICs:           $NUM_ICS"
echo "  Legacy model:      $USE_LEGACY_MODEL"
echo ""

if [ "$SIX_H_24H_ONLY" = false ]; then
    echo "Single Model Runs:"
    echo "  Run numbers:       ${SINGLE_RUN_NUMS[*]}"
    echo "  Jobs:              ${#SINGLE_RUN_NUMS[@]} × ${#CATEGORIES[@]} × ${#REGIONS[@]} × ${#LEAD_TIMES[@]} = $((${#SINGLE_RUN_NUMS[@]} * ${#CATEGORIES[@]} * ${#REGIONS[@]} * ${#LEAD_TIMES[@]}))"
    echo ""
fi

if [ "$SINGLE_ONLY" = false ]; then
    echo "6h+24h Model Runs:"
    echo "  Model pairs:       ${DUAL_MODEL_PAIRS[*]}"
    echo "  Jobs:              ${#DUAL_MODEL_PAIRS[@]} × ${#CATEGORIES[@]} × ${#REGIONS[@]} × ${#LEAD_TIMES[@]} = $((${#DUAL_MODEL_PAIRS[@]} * ${#CATEGORIES[@]} * ${#REGIONS[@]} * ${#LEAD_TIMES[@]}))"
    echo ""
fi

TOTAL_EXPECTED=0
if [ "$SIX_H_24H_ONLY" = false ]; then
    TOTAL_EXPECTED=$((TOTAL_EXPECTED + ${#SINGLE_RUN_NUMS[@]} * ${#CATEGORIES[@]} * ${#REGIONS[@]} * ${#LEAD_TIMES[@]}))
fi
if [ "$SINGLE_ONLY" = false ]; then
    TOTAL_EXPECTED=$((TOTAL_EXPECTED + ${#DUAL_MODEL_PAIRS[@]} * ${#CATEGORIES[@]} * ${#REGIONS[@]} * ${#LEAD_TIMES[@]}))
fi

echo "Total jobs to submit: $TOTAL_EXPECTED"
echo "=============================================="
echo ""

# Confirmation prompt (skip in dry-run mode)
if [ "$DRY_RUN" = false ]; then
    read -p "Proceed with submission? (y/N): " confirm
    if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 0
    fi
    echo ""
fi

# ==============================================================================
# SUBMIT JOBS
# ==============================================================================

# Single model jobs
if [ "$SIX_H_24H_ONLY" = false ]; then
    echo "--- Submitting Single Model Jobs ---"
    for run_num in "${SINGLE_RUN_NUMS[@]}"; do
        for category in "${CATEGORIES[@]}"; do
            for region in "${REGIONS[@]}"; do
                for lead_time in "${LEAD_TIMES[@]}"; do
                    submit_single_model_job "$run_num" "$category" "$region" "$lead_time"
                done
            done
        done
    done
    echo ""
fi

# 6h+24h model jobs
if [ "$SINGLE_ONLY" = false ]; then
    echo "--- Submitting 6h+24h Model Jobs ---"
    for run_pair in "${DUAL_MODEL_PAIRS[@]}"; do
        for category in "${CATEGORIES[@]}"; do
            for region in "${REGIONS[@]}"; do
                for lead_time in "${LEAD_TIMES[@]}"; do
                    submit_6h24h_model_job "$run_pair" "$category" "$region" "$lead_time"
                done
            done
        done
    done
    echo ""
fi

# ==============================================================================
# FINAL SUMMARY
# ==============================================================================

echo "=============================================="
echo "Submission Complete!"
echo "=============================================="
echo "  Single model jobs: $SINGLE_COUNT"
echo "  6h+24h model jobs: $DUAL_COUNT"
echo "  Total jobs:        $JOB_COUNT"
echo ""

if [ "$DRY_RUN" = true ]; then
    echo "DRY RUN - No jobs were actually submitted."
    echo "Remove --dry-run to submit jobs."
else
    echo "Monitor with: qstat -u \$USER"
    echo "Cancel all:   qdel \$(qstat -u \$USER | awk 'NR>2 {print \$1}')"
fi
echo "=============================================="
