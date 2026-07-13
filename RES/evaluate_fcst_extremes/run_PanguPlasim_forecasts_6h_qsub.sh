#!/bin/bash -l
#PBS -N inference
#PBS -l select=1:ncpus=32:ngpus=4:mem=60G
#PBS -q main
#PBS -l walltime=00:15:00
#PBS -A YOUR_PROJECT_CODE
#PBS -o /path/to/AI-RES/RES/evaluate_fcst_extremes/logs
#PBS -j oe
#PBS -M YOUR_EMAIL
# PBS -J 1-127

# ==============================================================================
# Usage:
#
# METHOD 1: Submit via qsub with environment variables (RECOMMENDED)
#   qsub -v RUN_NUM=0515,SEED=168 run_PanguPlasim_forecasts_6h_qsub.sh
#
# METHOD 2: Run directly with command-line arguments (for testing)
#   ./run_PanguPlasim_forecasts_6h_qsub.sh --run_num 0515 --seed 168
#
# ------------------------------------------------------------------------------
# PARAMETERS (can be passed via -v or command line):
#
#   RUN_NUM (required)    Run number(s). Single value or comma-separated for 6h_24h mode.
#   SEED                  Seed(s) for checkpoint. Single or comma-separated. (default: 0)
#   USE_6H_24H_MODEL      Set to "true" to use 6h+24h models (default: false)
#   REGIONS               Comma-separated regions (default: France)
#   EVENT_TYPES           Comma-separated event types (default: heatwaves)
#   CATEGORIES            Comma-separated categories (default: typical)
#   LEAD_TIMES            Comma-separated lead times in days (default: 10,5,0)
#   ENSEMBLE_MEMBERS      Number of ensemble members (default: 100)
#   ENSEMBLE_MEMBERS_PER_PRED  Ensemble members per prediction (default: 10)
#   NUM_ICS               Number of initial conditions (default: 100)
#   USE_LEGACY_MODEL      Set to "true" to use legacy model (default: true)
#   CONFIG                Override config path(s) (default: derived from RUN_NUM)
#   OUTPUT_DIR            Override output directory (default: derived from RUN_NUM)
#
# ------------------------------------------------------------------------------
# EXAMPLES (qsub submission):
#
#   # Basic single model run
#   qsub -v RUN_NUM=0515,SEED=168 run_PanguPlasim_forecasts_6h_qsub.sh
#
#   # Multiple regions
#   qsub -v RUN_NUM=0515,SEED=168,REGIONS="France,Chicago" run_PanguPlasim_forecasts_6h_qsub.sh
#
#   # 6h + 24h model mode
#   qsub -v RUN_NUM="0515,0516",SEED="168,168",USE_6H_24H_MODEL=true run_PanguPlasim_forecasts_6h_qsub.sh
#
#   # Full customization
#   qsub -v RUN_NUM=0515,SEED=168,REGIONS=France,EVENT_TYPES=heatwaves,LEAD_TIMES="10,5,0",ENSEMBLE_MEMBERS=50 run_PanguPlasim_forecasts_6h_qsub.sh
#
# ==============================================================================

set -e  # Exit on error

# ==============================================================================
# Base paths (modify these for your system)
# ==============================================================================
DIR_PANGUPLASIM="/path/to/work/PanguWeather/v2.0"                    # change this to your PanguPlasim path
CONFIG_BASE_DIR="/path/to/work/PanguWeather/v2.0/config"             # change this to your config path
# OUTPUT_BASE_DIR="/glade/derecho/scratch/plyu/results/PanguPlasim/RES_test"              # change this to your desired output base path
OUTPUT_BASE_DIR="/path/to/PanguPlasim_weights/RES_test"
DATA_BASE_DIR="/path/to/scratch/PLASIM/data/evaluate_fcst_extremes"       # fixed
EXTRACT_DATETIME_SCRIPT="/path/to/AI-RES/RES/evaluate_fcst_extremes/extract_init_datetime.py" # do not change

# ==============================================================================
# Default values - these can be overridden by:
#   1. Environment variables (for qsub -v)
#   2. Command-line arguments (for direct execution)
# ==============================================================================
RUN_NUM="${RUN_NUM:-}"
SEED="${SEED:-0}"
USE_6H_24H_MODEL="${USE_6H_24H_MODEL:-false}"
REGIONS="${REGIONS:-France}"
EVENT_TYPES="${EVENT_TYPES:-heatwaves}"
CATEGORIES="${CATEGORIES:-extremes}"
LEAD_TIMES="${LEAD_TIMES:-10,5,0}"
ENSEMBLE_MEMBERS="${ENSEMBLE_MEMBERS:-100}"
ENSEMBLE_MEMBERS_PER_PRED="${ENSEMBLE_MEMBERS_PER_PRED:-10}"
NUM_ICS="${NUM_ICS:-100}"
USE_LEGACY_MODEL="${USE_LEGACY_MODEL:-true}"
CONFIG="${CONFIG:-}"
OUTPUT_DIR="${OUTPUT_DIR:-}"
CONFIG_NAME="PLASIM"

# Fixed parameters
INIT_NC_NAME_STR="plasim_output_postproc_"
OUTPUT_BASENAME_STR="PanguPlasimFS_6h_"
EVENT_DAYS=7
CALENDAR="proleptic_gregorian"

# ==============================================================================
# Parse command line arguments (override environment variables if provided)
# ==============================================================================
while [[ $# -gt 0 ]]; do
    case $1 in
        --run_num|-r)
            RUN_NUM="$2"
            shift 2
            ;;
        --seed|-s)
            SEED="$2"
            shift 2
            ;;
        --use_6h_24h)
            USE_6H_24H_MODEL=true
            shift
            ;;
        --regions)
            REGIONS="$2"
            shift 2
            ;;
        --event_types)
            EVENT_TYPES="$2"
            shift 2
            ;;
        --categories)
            CATEGORIES="$2"
            shift 2
            ;;
        --lead_times)
            LEAD_TIMES="$2"
            shift 2
            ;;
        --ensemble|-e)
            ENSEMBLE_MEMBERS="$2"
            shift 2
            ;;
        --ensemble_per_pred)
            ENSEMBLE_MEMBERS_PER_PRED="$2"
            shift 2
            ;;
        --num_ICs|-n)
            NUM_ICS="$2"
            shift 2
            ;;
        --legacy)
            USE_LEGACY_MODEL=true
            shift
            ;;
        --config)
            CONFIG="$2"
            shift 2
            ;;
        --output_dir)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --help|-h)
            head -50 "$0" | tail -48
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            echo "Use --help for usage information"
            exit 1
            ;;
    esac
done

# ==============================================================================
# Validate required arguments
# ==============================================================================
if [ -z "$RUN_NUM" ]; then
    echo "Error: RUN_NUM is required"
    echo ""
    echo "For qsub:  qsub -v RUN_NUM=0515,SEED=168 $0"
    echo "Direct:    $0 --run_num 0515 --seed 168"
    echo ""
    echo "Use --help for more information"
    exit 1
fi

# ==============================================================================
# Handle 6h_24h model mode vs single model mode
# ==============================================================================
if [ "$USE_6H_24H_MODEL" = "true" ] || [ "$USE_6H_24H_MODEL" = true ]; then
    USE_6H_24H_MODEL=true  # Normalize to boolean
    
    # Parse comma-separated run_nums
    IFS=',' read -ra run_nums_arr <<< "$RUN_NUM"
    if [ ${#run_nums_arr[@]} -ne 2 ]; then
        echo "Error: USE_6H_24H_MODEL=true requires exactly 2 run_nums (comma-separated)"
        echo "Example: qsub -v RUN_NUM=\"0515,0516\",USE_6H_24H_MODEL=true ..."
        exit 1
    fi
    RUN_NUM_6H="${run_nums_arr[0]}"
    RUN_NUM_24H="${run_nums_arr[1]}"
    
    # Parse comma-separated seeds
    IFS=',' read -ra seeds_arr <<< "$SEED"
    if [ ${#seeds_arr[@]} -eq 1 ]; then
        # Use same seed for both if only one provided
        SEED_6H="${seeds_arr[0]}"
        SEED_24H="${seeds_arr[0]}"
    elif [ ${#seeds_arr[@]} -eq 2 ]; then
        SEED_6H="${seeds_arr[0]}"
        SEED_24H="${seeds_arr[1]}"
    else
        echo "Error: SEED should have 1 or 2 values for USE_6H_24H_MODEL=true"
        exit 1
    fi
    
    # Derive or parse config paths
    if [ -z "$CONFIG" ]; then
        CONFIG_6H="${CONFIG_BASE_DIR}/PANGU_PLASIM_H5_DERECHO_${RUN_NUM_6H}_RES.yaml"
        CONFIG_24H="${CONFIG_BASE_DIR}/PANGU_PLASIM_H5_DERECHO_${RUN_NUM_24H}_RES.yaml"
        CONFIG="${CONFIG_6H},${CONFIG_24H}"
    else
        IFS=',' read -ra configs_arr <<< "$CONFIG"
        if [ ${#configs_arr[@]} -ne 2 ]; then
            echo "Error: USE_6H_24H_MODEL=true requires exactly 2 config files (comma-separated)"
            exit 1
        fi
        CONFIG_6H="${configs_arr[0]}"
        CONFIG_24H="${configs_arr[1]}"
    fi
    
    # For display
    FIRST_RUN_NUM="$RUN_NUM_6H"
else
    USE_6H_24H_MODEL=false  # Normalize
    
    # Single model mode
    FIRST_RUN_NUM="$RUN_NUM"
    
    # Derive config if not provided
    if [ -z "$CONFIG" ]; then
        CONFIG="${CONFIG_BASE_DIR}/PANGU_PLASIM_H5_DERECHO_${RUN_NUM}_RES.yaml"
    fi
fi

# Derive output dir from run_num(s) if not provided
if [ -z "$OUTPUT_DIR" ]; then
    if [ "$USE_6H_24H_MODEL" = true ]; then
        # Include both run_nums and mode indicator for 6h_24h
        OUTPUT_DIR="${OUTPUT_BASE_DIR}/ensemble_inference_${RUN_NUM_6H}_${RUN_NUM_24H}_seed${SEED_6H}_${SEED_24H}"   # can change to adjust preferred naming
    else
        OUTPUT_DIR="${OUTPUT_BASE_DIR}/ensemble_inference_${FIRST_RUN_NUM}_seed${SEED}"                              # can change to adjust preferred naming
    fi
fi

# ==============================================================================
# Setup environment
# ==============================================================================
export MPICH_GPU_SUPPORT_ENABLED=1

ml conda
conda activate aires

cd $DIR_PANGUPLASIM
mkdir -p logs

# ==============================================================================
# Convert comma-separated strings to arrays
# ==============================================================================
IFS=',' read -ra regions_arr <<< "$REGIONS"
IFS=',' read -ra event_types_arr <<< "$EVENT_TYPES"
IFS=',' read -ra categories_arr <<< "$CATEGORIES"
IFS=',' read -ra lead_times_arr <<< "$LEAD_TIMES"

# ==============================================================================
# Print configuration
# ==============================================================================
echo "=============================================="
echo "PanguPlasim Ensemble Inference"
echo "=============================================="
if [ "$USE_6H_24H_MODEL" = true ]; then
    echo "Mode:          6h + 24h models"
    echo "Run numbers:   6h=$RUN_NUM_6H, 24h=$RUN_NUM_24H"
    echo "Seeds:         6h=$SEED_6H, 24h=$SEED_24H"
    echo "Configs:       6h=$CONFIG_6H"
    echo "               24h=$CONFIG_24H"
else
    echo "Mode:          Single model"
    echo "Run number:    $RUN_NUM"
    echo "Seed:          $SEED"
    echo "Config:        $CONFIG"
fi
echo "Output dir:    $OUTPUT_DIR"
echo "Regions:       ${regions_arr[*]}"
echo "Event types:   ${event_types_arr[*]}"
echo "Categories:    ${categories_arr[*]}"
echo "Lead times:    ${lead_times_arr[*]} days"
echo "Ensemble:      $ENSEMBLE_MEMBERS (per pred: $ENSEMBLE_MEMBERS_PER_PRED)"
echo "Num ICs:       $NUM_ICS"
echo "Legacy model:  $USE_LEGACY_MODEL"
echo "=============================================="

# ==============================================================================
# Validate config file(s) exist
# ==============================================================================
if [ "$USE_6H_24H_MODEL" = true ]; then
    if [ ! -f "$CONFIG_6H" ]; then
        echo "Error: 6h config file not found: $CONFIG_6H"
        exit 1
    fi
    if [ ! -f "$CONFIG_24H" ]; then
        echo "Error: 24h config file not found: $CONFIG_24H"
        exit 1
    fi
else
    if [ ! -f "$CONFIG" ]; then
        echo "Error: Config file not found: $CONFIG"
        exit 1
    fi
fi

# ==============================================================================
# MPI settings (with fallback for non-PBS environment)
# ==============================================================================
if [ -n "$PBS_NODEFILE" ] && [ -f "$PBS_NODEFILE" ]; then
    NNODES=$(wc -l < $PBS_NODEFILE)
else
    echo "Warning: PBS_NODEFILE not found, assuming single node"
    NNODES=1
fi

if command -v nvidia-smi &> /dev/null; then
    export NUM_TASKS_PER_NODE=$(nvidia-smi -L | wc -l)
else
    echo "Warning: nvidia-smi not found, assuming 4 GPUs"
    export NUM_TASKS_PER_NODE=4
fi

export WORLD_SIZE=$((NNODES * NUM_TASKS_PER_NODE))

echo "Nodes: $NNODES, GPUs/node: $NUM_TASKS_PER_NODE, World size: $WORLD_SIZE"

# ==============================================================================
# Read timedelta_hours from config (use first/6h config)
# ==============================================================================
if [ "$USE_6H_24H_MODEL" = true ]; then
    CONFIG_FOR_TIMEDELTA="$CONFIG_6H"
else
    CONFIG_FOR_TIMEDELTA="$CONFIG"
fi

timedelta_hours=$(yq eval ".PLASIM.timedelta_hours" "$CONFIG_FOR_TIMEDELTA" 2>/dev/null || \
                  yq ".PLASIM.timedelta_hours" "$CONFIG_FOR_TIMEDELTA" 2>/dev/null || \
                  yq r "$CONFIG_FOR_TIMEDELTA" "PLASIM.timedelta_hours" 2>/dev/null)

if [ -z "$timedelta_hours" ]; then
    echo "Error: Failed to read timedelta_hours from config: $CONFIG_FOR_TIMEDELTA"
    exit 1
fi

# ==============================================================================
# Build flags for Python
# ==============================================================================
LEGACY_FLAG=""
if [ "$USE_LEGACY_MODEL" = "true" ] || [ "$USE_LEGACY_MODEL" = true ]; then
    LEGACY_FLAG="--use_legacy_model"
fi

USE_6H_24H_FLAG=""
if [ "$USE_6H_24H_MODEL" = true ]; then
    USE_6H_24H_FLAG="--use_6h_24h_model"
fi

# ==============================================================================
# Main inference loop
# ==============================================================================
for region in "${regions_arr[@]}"; do 
    for event_type in "${event_types_arr[@]}"; do
        for category in "${categories_arr[@]}"; do
            for lead_time in "${lead_times_arr[@]}"; do
                echo ""
                echo ">>> Running: $region / $event_type / $category / lead=${lead_time}d"
                
                output_basename_leadtime="${OUTPUT_BASENAME_STR}${lead_time}d_leadtime_"
                data_dir="$DATA_BASE_DIR/$event_type/$region/$category"
                
                # Find input files
                found_files=$(find "$data_dir" -type f -name "${INIT_NC_NAME_STR}*" 2>/dev/null)
                found_files=$(echo "$found_files" | awk -v n="$NUM_ICS" 'match($0,/particle_([0-9]+)/,a)&&a[1]<n')
                
                if [ -z "$found_files" ]; then
                    echo "Warning: No input files found in $data_dir, skipping..."
                    continue
                fi
                
                INIT_NC_FILEPATHS=$(echo "$found_files" | paste -sd ',')
                SAVE_BASENAMES=$(echo "$found_files" | while IFS= read -r file; do 
                    echo "$OUTPUT_DIR${file#$DATA_BASE_DIR}" | sed "s|[^/]*$|${output_basename_leadtime}|"
                done | paste -sd ',')

                # Extract init datetimes
                INIT_DATETIMES=$(python "$EXTRACT_DATETIME_SCRIPT" \
                    --init_nc_filepaths "$INIT_NC_FILEPATHS" \
                    --lead_time "$lead_time" \
                    --event_days "$EVENT_DAYS" \
                    --calendar "$CALENDAR" \
                    --init_nc_name_str "$INIT_NC_NAME_STR")
                
                ensemble_inference_hours=$(( (lead_time + EVENT_DAYS) * 24 ))
                
                # Build run command arguments
                if [ "$USE_6H_24H_MODEL" = true ]; then
                    PYTHON_ARGS=(
                        --yaml_config="$CONFIG"
                        --config="$CONFIG_NAME"
                        --run_num="$RUN_NUM"
                        --seed="$SEED_6H"
                        --seed_24h="$SEED_24H"
                        --save_basenames="$SAVE_BASENAMES"
                        --init_datetimes="$INIT_DATETIMES"
                        --init_nc_filepaths="$INIT_NC_FILEPATHS"
                        --ensemble_inference_hours="$ensemble_inference_hours"
                        --num_ensemble_members="$ENSEMBLE_MEMBERS"
                        --ensemble_members_per_pred="$ENSEMBLE_MEMBERS_PER_PRED"
                        --batch_size="$NUM_TASKS_PER_NODE"
                        $USE_6H_24H_FLAG
                        $LEGACY_FLAG
                    )
                else
                    PYTHON_ARGS=(
                        --yaml_config="$CONFIG"
                        --config="$CONFIG_NAME"
                        --run_num="$RUN_NUM"
                        --seed="$SEED"
                        --save_basenames="$SAVE_BASENAMES"
                        --init_datetimes="$INIT_DATETIMES"
                        --init_nc_filepaths="$INIT_NC_FILEPATHS"
                        --ensemble_inference_hours="$ensemble_inference_hours"
                        --num_ensemble_members="$ENSEMBLE_MEMBERS"
                        --ensemble_members_per_pred="$ENSEMBLE_MEMBERS_PER_PRED"
                        --batch_size="$NUM_TASKS_PER_NODE"
                        $LEGACY_FLAG
                    )
                fi
                
                # Run inference
                if [ "$NUM_TASKS_PER_NODE" -eq 1 ]; then
                    python ensemble_inference.py "${PYTHON_ARGS[@]}"
                else
                    torchrun --nproc_per_node="$NUM_TASKS_PER_NODE" ensemble_inference.py "${PYTHON_ARGS[@]}"
                fi
            done
        done
    done
done

echo ""
echo "=============================================="
echo "All inference runs completed!"
echo "=============================================="
