#!/bin/bash
#
# QDMC Experiment Driver Script
#
# Author: Amaury Lancelin
#
# This script launches a QDMC ((Quasi) Diffusion Monte Carlo) rare event algorithm experiment
# using PlaSim with flexible support for various forecast methods.
#
# The script supports running on PBS and SLURM clusters and can scale from small to large clusters automatically.
#
# Main features:
# - Loads experiment and cluster parameters from a JSON config file.
# - Sets up the computational and directory environment for an ensemble experiment.
# - Initializes restart and run trees for all ensemble members.
# - Runs each simulation/particle in parallel using available cluster resources.
# - Supports multiple forecast and resampling schemes. Checkpoints and resume are still to be implemented.
# - Handles post-processing, cleanup and optional output retention.
#
# Requirements:
#   Config file containing all required experiment, cluster, and path parameters.
#   Cluster utilities: jq, yq, mpiexec, nvidia-smi (if GPU).
#   Postprocessing and forecast module scripts and Python dependencies must be accessible.
#
# Usage:
#   ./QDMC.sh CONFIG_FILE.json
#
# Expects:
#   - PlaSim reference setup in PATH_REFERENCE_RUN_DIR
#   - All forecast/postprocess/region code available at locations specified in config
#
# High-level workflow:
#   1. Parse input config, set computational parameters (nodes, cores), directories, and experiment constants
#   2. Initialize experiment ensemble and working directory structure
#   3. For each step in [0, num_steps]:
#         a. Run ensemble forecasts or "do nothing" placeholders (if debugging)
#         b. Resample ensemble weights and ancestry
#         c. Propagate particles/trajectories forward for one time step (running PlaSim)
#         d. Optionally: clean up intermediate outputs
#   4. Write timestamps and summary upon completion
#

date_start=$(date)
CONFIG_FILE=$1

#--------------------------------------#
# (1) Cluster - Resource Configuration #
#--------------------------------------#
# Activate the python environment.
# NOTE: adapt these two lines to your cluster (e.g. "module load conda",
# "source ~/miniconda3/etc/profile.d/conda.sh", ...).
if command -v ml &> /dev/null; then ml conda; fi
conda activate aires
job_manager=$(jq -r '.job_manager' "$CONFIG_FILE")
if [ "$job_manager" = "PBS" ]; then
    num_cpus=$(qstat -f $PBS_JOBID | grep "Resource_List.ncpus" | awk -F= '{print $2}' | tr -d '[:space:]')
    num_nodes=$(qstat -f $PBS_JOBID | grep "Resource_List.nodect" | awk -F= '{print $2}' | tr -d '[:space:]')
    nodes=($(sort -u $PBS_NODEFILE))
elif [ "$job_manager" = "SLURM" ]; then
    num_cpus=$SLURM_NTASKS
    num_nodes=$SLURM_NNODES
    nodes=($(scontrol show hostnames $SLURM_JOB_NODELIST))
else
    echo "Job manager not supported"
    exit 1
fi
NNODES=${#nodes[@]}
MASTER_ADDR=${nodes[0]}
MASTER_PORT=29500
cores_per_node=$((num_cpus / num_nodes))
num_nodes_plasim=$num_nodes
if [ "$job_manager" = "SLURM" ]; then
    num_nodes_plasim=$((num_nodes - 1))
fi
if [ "$num_nodes_plasim" -eq 0 ]; then
    num_nodes_plasim=1
fi
ppn=$((cores_per_node * 6 / 7))
# Number of MPI processes per PlaSim run. Must match the number of cores the
# PlaSim executable was compiled for (most_plasim_t42_l10_p8.x -> 8).
ppr=8
num_parallel=$((ppn * num_nodes_plasim / ppr))

echo "########################################################"
echo "Computational parameters"
echo "########################################################"
date
echo "Available number of nodes: $num_nodes"
echo "Setting number of nodes for PlaSim to: $num_nodes_plasim"
echo "Available number of cores per node: $cores_per_node"
echo "Setting number of processes running per node (ppn) for PlaSim to: $ppn"
echo "Using Plasim compiled with $ppr cores per run"
echo "Then number of parallel runs is set to: $num_parallel"
echo "########################################################"

#--------------------------------------#
# (2) Utility Functions                #
#--------------------------------------#

# Constructs a PUMABurner postprocessing namelist from a model config YAML
function create_pumaburner_namelist() {
    PATH_YAML_CONFIG=$1
    PATH_POSTPROC_NL_DIR=$2
    experiment_name=$3
    postprocess_precip=false
    echo "Creating pumaburner namelist for model with config file: $PATH_YAML_CONFIG"
    postproc_variables=""
    for upper_air_variable in $(yq -r '.PLASIM.upper_air_variables[]' "$PATH_YAML_CONFIG"); do
        if [ "$upper_air_variable" != "zg" ]; then
            postproc_variables+="${upper_air_variable},"
        fi
    done
    for surface_variable in $(yq -r '.PLASIM.surface_variables[]' "$PATH_YAML_CONFIG"); do
        postproc_variables+="$surface_variable,"
    done
    for land_variable in $(yq -r '.PLASIM.land_variables[]' "$PATH_YAML_CONFIG"); do
        if [ "$land_variable" = "snd" ]; then
            postproc_variables+="sndc,"
        else
            postproc_variables+="$land_variable,"
        fi
    done
    for ocean_variable in $(yq -r '.PLASIM.ocean_variables[]' "$PATH_YAML_CONFIG"); do
        postproc_variables+="$ocean_variable,"
    done
    for diagnostic_variable in $(yq -r '.PLASIM.diagnostic_variables[]' "$PATH_YAML_CONFIG"); do
        if [[ "$diagnostic_variable" == pr_*h ]]; then
            if [ "$postprocess_precip" = false ]; then
                postprocess_precip=true
                postproc_variables+="pr,"
            fi
        else
            postproc_variables+="$diagnostic_variable,"
        fi
    done
    echo "Postproc variables: $postproc_variables"
    PATH_POSTPROC_NL="$PATH_POSTPROC_NL_DIR/$experiment_name"
    PATH_POSTPROC_NL+=".nl"
    cat <<EOF > $PATH_POSTPROC_NL
        code=${postproc_variables%?},
        MODLEV = 10,9,8,7,6,5,4,3,2,1,0
        vtype=sigma,htype=g,mean=0,netcdf=1
EOF
}

#--------------------------------------#
# (3) Experiment/Workflow Parameters   #
#--------------------------------------#

echo "Loading parameters from $CONFIG_FILE"
experiment_name=$(jq -r '.experiment_name' "$CONFIG_FILE")
region=$(jq -r '.region' "$CONFIG_FILE")
N_particles=$(jq -r '.N_particles' "$CONFIG_FILE")
dtau=$(jq -r '.dtau' "$CONFIG_FILE")
num_steps=$(jq -r '.num_steps' "$CONFIG_FILE")
target_duration=$(jq -r '.target_duration' "$CONFIG_FILE")
# If lower_tail is not in the config file, it is set to false
if jq -e '.lower_tail' "$CONFIG_FILE" >/dev/null; then
    lower_tail=$(jq -r '.lower_tail' "$CONFIG_FILE")
else
    lower_tail=false
fi
EPS_perturb=$(jq -r '.EPS_perturb' "$CONFIG_FILE")
create_ICs_script=$(jq -r '.create_ICs_script' "$CONFIG_FILE")
perturb_from_past=$(jq -r '.perturb_from_past' "$CONFIG_FILE")

resampling_method=$(jq -r '.resampling_method' "$CONFIG_FILE")
use_quantile=$(jq -r '.use_quantile' "$CONFIG_FILE")
step_first_resampling=$(jq -r '.step_first_resampling' "$CONFIG_FILE")
resampling_last_step=$(jq -r '.resampling_last_step' "$CONFIG_FILE")
theta_type=$(jq -r '.theta_type' "$CONFIG_FILE")
splitting_constant=$(jq -r '.splitting_constant' "$CONFIG_FILE")
alpha=$(jq -r '.alpha' "$CONFIG_FILE")
divide_by_parent_weights=$(jq -r '.divide_by_parent_weights' "$CONFIG_FILE")

forecast_method=$(jq -r '.forecast_method' "$CONFIG_FILE")
if [ $forecast_method == "Pangu-Plasim" ]; then
    PATH_YAML_CONFIG=$(jq -r '.PATH_YAML_CONFIG' "$CONFIG_FILE")
fi
N_members_fcst=$(jq -r '.N_members_fcst' "$CONFIG_FILE")

PATH_CODE=$(jq -r '.PATH_CODE' "$CONFIG_FILE")
PATH_SCRATCH=$(jq -r '.PATH_SCRATCH' "$CONFIG_FILE")
PATH_REFERENCE_RUN_DIR=$(jq -r '.PATH_REFERENCE_RUN_DIR' "$CONFIG_FILE")
POSTPROC_SCRIPT=$(jq -r '.POSTPROC_SCRIPT' "$CONFIG_FILE")
if [ $forecast_method == "Pangu-Plasim" ]; then
    PATH_POSTPROC_NL_DIR=$(jq -r '.PATH_POSTPROC_NL_DIR' "$CONFIG_FILE")
    DIR_PANGUPLASIM_MODEL=$(jq -r '.DIR_PANGUPLASIM_MODEL' "$CONFIG_FILE")
    PanguPlasim_perturb=$(jq -r '.PanguPlasim_perturb' "$CONFIG_FILE")
    run_num=$(jq -r '.run_num' "$CONFIG_FILE")
    create_pumaburner_namelist $PATH_YAML_CONFIG $PATH_POSTPROC_NL_DIR $experiment_name
    nvidia-smi
    NUM_GPUS_PER_NODE=$(nvidia-smi -L | wc -l)
else
    PATH_POSTPROC_NL=$(jq -r '.PATH_POSTPROC_NL' "$CONFIG_FILE")
fi

debug_mode=$(jq -r '.debug_mode' "$CONFIG_FILE")

if [[ "$debug_mode" == "true" ]]; then
    if [[ "$forecast_method" != "control" && "$forecast_method" != "control_random" ]]; then
        echo "Debug mode selected, forecast method must be control or control_random."
        echo "Forecast method set to control_random"
        forecast_method="control_random"
    fi
fi

delete_output=$(jq -r '.delete_output' "$CONFIG_FILE")
save_srv_output=$(jq -r '.save_srv_output // empty' "$CONFIG_FILE") # if save_srv_output is not in the config file, it is set to empty
save_srv_output=${save_srv_output:-true} # if save_srv_output is not set, it is set to true

experiment_basename="${experiment_name}_${region}"
if [[ ! -d "$PATH_SCRATCH/RES/experiments/$experiment_basename" ]]; then
    mkdir -p $PATH_SCRATCH/RES/experiments/$experiment_basename
fi
if [[ -d "$PATH_SCRATCH/RES/experiments/$experiment_basename" ]]; then
    index=0
    while [[ -d "$PATH_SCRATCH/RES/experiments/$experiment_basename/${experiment_basename}_$index" ]]; do
        ((index++))
    done
    echo "Experiment name already exists, incrementing index"
    experiment_name="${experiment_basename}_$index"
fi
PATH_EXP=$PATH_SCRATCH/RES/experiments/$experiment_basename/$experiment_name

echo "======================================"
echo "Experiment parameters"
echo "======================================"
echo "experiment_name = $experiment_name"
echo "region = $region"
echo "N_particles = $N_particles"
echo "dtau = $dtau"
echo "num_steps = $num_steps"
length_simu=$((num_steps*dtau))
echo "length of the experiment = $length_simu"
echo "target_duration = $target_duration"
echo "lower_tail = $lower_tail"
echo "step_first_resampling = $step_first_resampling"
echo "resampling_last_step = $resampling_last_step"
echo "perturb_from_past = $perturb_from_past"
echo "EPS_perturb = $EPS_perturb"
echo "create_ICs_script = $create_ICs_script"
echo "resampling_method = $resampling_method"
echo "use_quantile = $use_quantile"
echo "theta_type = $theta_type"
echo "splitting_constant = $splitting_constant"
echo "alpha = $alpha"
echo "divide_by_parent_weights = $divide_by_parent_weights"
echo "forecast_method = $forecast_method"
echo "N_members_fcst = $N_members_fcst"
echo "debug_mode = $debug_mode"
echo "delete_output = $delete_output"
echo "save_srv_output = $save_srv_output"
echo "PATH_CODE = $PATH_CODE"
echo "PATH_EXP = $PATH_EXP"
echo "PATH_SCRATCH = $PATH_SCRATCH"
echo "PATH_REFERENCE_RUN_DIR = $PATH_REFERENCE_RUN_DIR"
echo "PATH_POSTPROC_NL = $PATH_POSTPROC_NL"
echo "POSTPROC_SCRIPT = $POSTPROC_SCRIPT"
if [ $forecast_method = "Pangu-Plasim" ]; then
    echo "DIR_PANGUPLASIM_MODEL = $DIR_PANGUPLASIM_MODEL"
    echo "PATH_YAML_CONFIG = $PATH_YAML_CONFIG"
    echo "run_num = $run_num"
fi
echo "======================================"

# Locations of submodules and region JSON
PATH_RESAMPLING=$PATH_CODE/resampling
PATH_REGIONS=$PATH_CODE/regions.json
DIR_PFS=$PATH_CODE/forecast_modules/PFS
DIR_PANGUPLASIMFS=$PATH_CODE/forecast_modules/PanguPlasim

#--------------------------------------#
# (4) Workflow/Experiment Functions    #
#--------------------------------------#

function create_step_dir() {
    # Create the output directory tree for a new step index.
    next_k=$1
    echo "Creating step directory for k = $next_k"
    for i in $(seq 0 $(($N_particles - 1))); do 
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/restart
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/output
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/forecast
    done
}

function initialize_experiment() {
  # Set up the experiment directory and initial particle states.
  rm -rf $PATH_EXP && mkdir -p $PATH_EXP
  cat <<EOF > $PATH_EXP/$experiment_name"_used_config.json"
  {
    "experiment_name": "$experiment_name",
    "region": "$region",
    "N_particles": $N_particles,
    "dtau": $dtau,
    "num_steps": $num_steps,
    "target_duration": $target_duration,
    "lower_tail": $lower_tail,
    "EPS_perturb": $EPS_perturb,
    "create_ICs_script": "$create_ICs_script",
    "perturb_from_past": $perturb_from_past,
    "resampling_method": "$resampling_method",
    "use_quantile": $use_quantile,
    "step_first_resampling": $step_first_resampling,
    "resampling_last_step": $resampling_last_step,
    "theta_type": "$theta_type",
    "splitting_constant": $splitting_constant,
    "alpha": $alpha,
    "divide_by_parent_weights": $divide_by_parent_weights,
    "forecast_method": "$forecast_method",
    "N_members_fcst": $N_members_fcst,
    "PATH_CODE": "$PATH_CODE",
    "PATH_SCRATCH": "$PATH_SCRATCH",
    "PATH_EXP": "$PATH_EXP",
    "PATH_REFERENCE_RUN_DIR": "$PATH_REFERENCE_RUN_DIR",
    "PATH_POSTPROC_NL": "$PATH_POSTPROC_NL",
    "POSTPROC_SCRIPT": "$POSTPROC_SCRIPT",
    "job_manager": "$job_manager",
    "path_config_file": "$CONFIG_FILE",
    "debug_mode": $debug_mode,
    "delete_output": $delete_output
  }
EOF

  cd $PATH_CODE
  echo "Loading the ICs"
  list_ICs=$(bash "$create_ICs_script" "$N_particles" "$region" "$length_simu" "$PATH_SCRATCH")
  list_ICs=($list_ICs)
  echo "List of ICs: ${list_ICs[@]}"

  echo "Creating the working tree"
  python3 $PATH_RESAMPLING/create_working_tree.py $PATH_EXP $N_particles ${list_ICs[@]} 
  mkdir -p $PATH_EXP/resampling

  create_step_dir 0

  echo "Creating the run directory"
  mkdir -p $PATH_EXP/run
  for i in $(seq 0 $(($N_particles - 1))); do
      mkdir -p $PATH_EXP/run/run_$i
      cp -r $PATH_REFERENCE_RUN_DIR/. $PATH_EXP/run/run_$i
      IC_i="${list_ICs[$i]}"
      cp $IC_i $PATH_EXP/step_0/particle_$i/restart/restart_end
      sed -i '/EPSRESTART/s/=.*/=     '"$EPS_perturb"'/' $PATH_EXP/run/run_$i/plasim_namelist
  done
}

function get_output_path(){
    i=$1
    k=$2
    OUTPUT_NAME="plasim_out.step_$k.particle_$i.nc"
    OUTPUT_PATH=$PATH_EXP/step_$k/particle_$i/output/$OUTPUT_NAME
}

function get_pangu_plasim_postproc_path(){
    i=$1
    k=$2
    PANGUPLASIM_IN_DIR=$PATH_EXP/step_$k/particle_$i/output
    PANGUPLASIM_IN_NAME="panguplasim_in.step_$k.particle_$i.nc"
    PANGUPLASIM_IN_PATH=$PANGUPLASIM_IN_DIR/$PANGUPLASIM_IN_NAME
}

function get_pangu_plasim_output_dir(){
    i=$1
    k=$2
    PANGUPLASIM_OUT_DIR=$PATH_EXP/step_$k/particle_$i/forecast
}

function run_one_particle_one_step() {
    # Advance one ensemble member for one step; runs PlaSim and postprocesses results.
    i=$1
    k=$2
    duration=$3
    index_run_par=$(( i % $num_parallel )) 
    ni=$((ppr * index_run_par / ppn))
    sc=$((ppr * (index_run_par) % ppn))
    ec=$((sc + ppr - 1))
    echo "Run particle $i at step $k: Node index $ni, cores $sc-$ec. "
    cd $PATH_EXP/run/run_$i
    get_output_path $i $k
    echo "Run particle $i at step $k started for $duration days"
    cp $PATH_EXP/step_$k/particle_$i/restart/restart_start plasim_restart
    sed -i '/N_RUN_DAYS/s/=.*/=     '"$duration"'/' $PATH_EXP/run/run_$i/plasim_namelist
    [ -e plasim_output ] && rm -f plasim_output
    if [ $job_manager = "PBS" ]; then
        mpiexec -host ${nodes[$ni]} -n $ppr --cpu-bind list:$sc-$ec ./most_plasim_t42_l10_p8.x
    else
        max_retries=10
        attempt=1
        while (( attempt <= max_retries )); do
            mpiexec -host ${nodes[$ni]} -n $ppr --membind list:$sc-$ec ./most_plasim_t42_l10_p8.x && break
            random_time=$((RANDOM % 20 + 5))
            echo "Attempt $attempt failed. Retrying in $random_time seconds..."
            sleep $random_time
            ((attempt++))
        done
        if (( attempt > max_retries )); then
            echo "All attempts failed. Exiting."
            exit 1
        fi
    fi
    echo "run particle $i at step $k finished"
    echo "OUTPUT_PATH = $OUTPUT_PATH"
    echo "postprocessing started"
    [ -e plasim_output ] && bash $POSTPROC_SCRIPT $PATH_POSTPROC_NL $PATH_EXP/run/run_$i/plasim_output $PATH_EXP/step_$k/particle_$i/output/$OUTPUT_NAME &>> $PATH_EXP/outerr_postproc.log
    echo "postprocessing finished"
    if [ $save_srv_output = true ]; then
        cp plasim_output $PATH_EXP/step_$k/particle_$i/output/plasim_output
    fi
    [ -e plasim_status ] && cp plasim_status plasim_restart
    [ -e plasim_restart ] && cp plasim_restart $PATH_EXP/step_$k/particle_$i/restart/restart_end
}

function run_particles_one_step() {
    # Advance all particles in the ensemble one step in parallel.
    next_k=$1
    duration=$2
    echo "Running particles for step $next_k"
    for i in $(seq 0 $(($N_particles - 1))); do
        if [ $((i % num_parallel)) -eq 0 ] && [ $i -ne 0 ]; then
            echo "Waiting all runs to finish (at run = $i)"
            wait
        fi
        echo "run_one_particle_one_step $i $next_k $duration"
      # If EPS_perturb == 0, we still apply a small perturbation (default_epsilon_kick)
      # for the very first run (step 0 -> 1) so that identical initial conditions
      # separate, and restore EPSRESTART = EPS_perturb from step 2 onwards.
      default_epsilon_kick="0.003"
      if (( $(echo "$EPS_perturb == 0" | bc -l) )) && [ "$next_k" -eq 1 ]; then
        sed -i '/EPSRESTART/s/=.*/=     '"$default_epsilon_kick"'/' $PATH_EXP/run/run_$i/plasim_namelist
        echo "EPSRESTART set to $default_epsilon_kick for the first run"
      elif (( $(echo "$EPS_perturb == 0" | bc -l) )) && [ "$next_k" -eq 2 ]; then
        sed -i '/EPSRESTART/s/=.*/=     '"$EPS_perturb"'/' "$PATH_EXP/run/run_$i/plasim_namelist"
        echo "EPSRESTART set back to $EPS_perturb for the rest of the runs"
      fi
      run_one_particle_one_step $i $next_k $duration & 
      sleep 0.5        
    done
}

function run_particles_one_step_doing_nothing() {
    # Placeholder for debugging: create empty restart files for a step.
    next_k=$1
    duration=$2
    echo "Running particles for step $next_k"
    for i in $(seq 0 $(($N_particles - 1))); do
        touch $PATH_EXP/step_$next_k/particle_$i/restart/restart_end
        touch $PATH_EXP/step_$next_k/particle_$i/restart/restart_start
    done
    sleep 0.5
}

function run_PFS() {
    # Run Perfect Forecast System (PFS) forecasts for all particles at a target step.
    step_number=$1
    echo "Num members forecast = $N_members_fcst"
    num_members=$N_members_fcst
    lead_time=$((dtau * (num_steps - step_number)))
    target_duration=$target_duration
    regions=($region)
    var="tas"
    for i in $(seq 0 $(($N_particles - 1))); do
        echo "PFS particle $i"
        cd $PATH_EXP/step_$step_number/particle_$i/forecast
        path_restart=$PATH_EXP/step_$step_number/particle_$i/restart/restart_end
        dir_output=$PATH_EXP/step_$step_number/particle_$i/forecast
        basename_output="PFS_s"$step_number"_p"$i
        PATH_CONFIG_PFS=$PATH_EXP/step_$step_number/particle_$i/forecast/config_PFS.json
        cat <<EOF > $PATH_CONFIG_PFS
        {
            "path_restart": "$path_restart",
            "dir_output": "$dir_output",
            "basename_output": "$basename_output",
            "num_members": $num_members,
            "lead_time": $lead_time,
            "target_duration": $target_duration,
            "var": "$var",
            "regions": [$(printf '"%s",' "${regions[@]}" | sed 's/,$//')],
            "job_manager": "$job_manager",
            "PATH_SCRATCH": "$PATH_SCRATCH",
            "PATH_REFERENCE_RUN_DIR": "$PATH_REFERENCE_RUN_DIR",
            "PATH_POSTPROC_NL": "$PATH_POSTPROC_NL",
            "POSTPROC_SCRIPT": "$POSTPROC_SCRIPT",
            "PATH_REGIONS": "$PATH_REGIONS",
            "DIR_PFS": "$DIR_PFS"
        }
EOF
        python3 $DIR_PFS/PFS.py --config $PATH_CONFIG_PFS &>> $PATH_EXP/outerr_forecasts.log
    done
}

function run_PanguPlasim() {
    # Run Pangu-Plasim forecasts for all particles at a given step using distributed inference.
    step_number=$1
    echo "Num members forecast = $N_members_fcst"
    num_members=$N_members_fcst
    lead_time=$((dtau * (num_steps - step_number)))
    echo "lead_time = $lead_time"
    target_duration=$target_duration
    regions=($region)
    var="tas"
    POSTPROC_INPUT_FILES=""
    PANGUPLASIM_INPUT_FILES=""
    PANGUPLASIM_OUTPUT_DIRS=""
    for i in $(seq 0 $(($N_particles - 1))); do
        get_output_path $i $step_number
        get_pangu_plasim_postproc_path $i $step_number
        get_pangu_plasim_output_dir $i $step_number
        POSTPROC_INPUT_FILES+="$OUTPUT_PATH,"
        PANGUPLASIM_INPUT_FILES+="$PANGUPLASIM_IN_PATH,"
        PANGUPLASIM_OUTPUT_DIRS+="$PANGUPLASIM_OUT_DIR,"
    done
    cmd="python3 $PATH_CODE/postprocessor2.0/postprocess_data.py --config $PATH_YAML_CONFIG \
    --input_file ${POSTPROC_INPUT_FILES%?} \
    --output_file ${PANGUPLASIM_INPUT_FILES%?} \
    --use_multiprocessing \
    &>> $PATH_EXP/outerr_forecasts.log"
    echo $cmd
    eval $cmd

    # Get init_datetime for all files and use param init_datetimes
    # Build an array of input files by splitting comma-separated list
    IFS=',' read -ra input_files_array <<< "${PANGUPLASIM_INPUT_FILES%?}"
    init_datetimes_array=()
    for input_file in "${input_files_array[@]}"; do
        dt=$(python $DIR_PANGUPLASIMFS/get_init_datetime.py "$input_file" | tail -n 1)
        init_datetimes_array+=("\"$dt\"")
    done
    init_datetimes_list=$(IFS=','; echo "${init_datetimes_array[*]}")

    basename_output="PanguPlasimFS_s"$step_number
    PATH_CONFIG_PANGUPLASIM=$PATH_EXP/step_$step_number/particle_$i/forecast/config_PanguPlasim.json

    cat <<EOF > $PATH_CONFIG_PANGUPLASIM
        {
            "input_files": "${PANGUPLASIM_INPUT_FILES%?}",
            "dirs_output": "${PANGUPLASIM_OUTPUT_DIRS%?}",
            "basename_output": "$basename_output",
            "init_datetimes": [${init_datetimes_list}],
            "num_members": $num_members,
            "lead_time": $lead_time,
            "target_duration": $target_duration,
            "PanguPlasim_perturb": $PanguPlasim_perturb,
            "var": "$var",
            "regions": [$(printf '"%s",' "${regions[@]}" | sed 's/,$//')],
            "job_manager": "$job_manager",
            "PATH_SCRATCH": "$PATH_SCRATCH",
            "PATH_REFERENCE_RUN_DIR": "$PATH_REFERENCE_RUN_DIR",
            "PATH_YAML_CONFIG": "$PATH_YAML_CONFIG",
            "PATH_REGIONS": "$PATH_REGIONS",
            "DIR_PANGUPLASIMFS": "$DIR_PANGUPLASIMFS",
            "run_num": "$run_num"
        }
EOF

    export OMP_NUM_THREADS=4
    i=0
    for NODE in "${nodes[@]}"; do
    cmd="torchrun \
        --nproc_per_node=4 \
        --nnodes=$NNODES \
        --node_rank=$i \
        --master_addr=$MASTER_ADDR \
        --master_port=$MASTER_PORT \
        $DIR_PANGUPLASIMFS/PanguPlasimFS.py \
        --config $PATH_CONFIG_PANGUPLASIM \
        --panguplasim_model_dir $DIR_PANGUPLASIM_MODEL \
        &>> $PATH_EXP/outerr_forecasts.log"
    echo $cmd
    # NOTE: adapt the environment activation to your cluster.
    ssh "$NODE" "ml conda && conda activate aires && eval $cmd" &
    ((i++))
    done
    wait
}

function run_forecasts() {
    # Launch forecasts for current step according to chosen method.
    step_number=$1
    echo "Running forecasts for step $step_number"
    if [ $forecast_method = "PFS" ]; then
        echo "Running PFS forecasts"
        run_PFS $step_number 
        echo "PFS forecasts finished"
    elif [ $forecast_method = "Pangu-Plasim" ]; then
        echo "Running Pangu-Plasim forecasts"
        run_PanguPlasim $step_number 
        echo "Pangu-Plasim forecasts finished"
    fi
    if [ $forecast_method = "control" ]; then
        echo "Control forecast method selected, doing nothing"
    fi
    if [ $forecast_method = "control_random" ]; then
        echo "Control random forecast method selected, doing nothing"
    fi
    if [ $forecast_method = "Persistence" ]; then
        echo "Persistence forecast method selected, doing nothing"
    fi
}

#--------------------------------------#
# (5) Main Workflow                    #
#--------------------------------------#

initialize_experiment
echo "Initializing the exp dir with step 0 -> 1" 
echo "=========== Resampling stage: Step 0 ================"
if [ $step_first_resampling = 0 ]; then
    wait
    run_forecasts 0
fi
create_step_dir 1
python3 $PATH_RESAMPLING/resampling.py --k 0 --working_tree_path $PATH_EXP/working_tree.pkl --config $PATH_EXP/$experiment_name"_used_config.json"
echo "=========== Running stage: Step 0 -> Step 1 ================"
if [ $debug_mode = false ]; then
    run_particles_one_step 1 $dtau
else
    run_particles_one_step_doing_nothing 1 $dtau
fi
wait

for k in $(seq 1 $((num_steps))); do
    if [ $k -eq $((num_steps)) ]; then
        duration=$target_duration
    else
        duration=$dtau
    fi
    echo 
    echo "============ Resampling stage: Step $k=============="
    echo "Running forecasts"
    wait
    if [ $step_first_resampling -le $k ]; then
        run_forecasts $k
    else
        echo "Skipping forecasts for step $k because it's before the first resampling step"
    fi
    wait
    echo "Forecasts finished"
    create_step_dir $((k + 1))
    wait
    echo "k=$k"
    python3 $PATH_RESAMPLING/resampling.py --k $k --working_tree_path $PATH_EXP/working_tree.pkl --config $PATH_EXP/$experiment_name"_used_config.json"
    wait
    echo "=========== Running stage: Step $k -> Step $((k + 1)) ================"
    if [ $debug_mode = false ]; then
        run_particles_one_step $((k + 1)) $duration
    else
        run_particles_one_step_doing_nothing $((k + 1)) $duration
    fi
    echo "Waiting for all runs to finish for step $((k + 1))"
    wait 
    if [ "$delete_output" = true ] && [[ ! "$experiment_name" =~ _0$ ]] && [ "$k" -le $((num_steps - 3)) ]; then
        echo "Deleting output of step $((k - 1))"
        rm -rf "$PATH_EXP/step_$((k - 1))/"
    fi
done

date_end=$(date)
echo "Date start: $date_start"
echo "Date end: $date_end"
echo "Date start: $date_start" > $PATH_EXP/date_start_end.txt
echo "Date end: $date_end" >> $PATH_EXP/date_start_end.txt

if [ $delete_output = true ] && [[ ! "$experiment_name" =~ "_0" ]]; then
    echo "Deleting output"
    rm -rf $PATH_EXP/run
    for k in $(seq 1 $((num_steps - 3))); do
        rm -rf $PATH_EXP/step_$k/
    done
fi

echo "RES experiment finished"
wait