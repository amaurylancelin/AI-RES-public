#!/bin/bash
#
# AI-DNS Experiment Driver Script
#
# Author: Amaury Lancelin
#
# This script runs an AI-DNS experiment: PlaSim trajectories are integrated for
# one step (step 0 -> 1) and a single emulator forecast/"resampling" stage is
# then performed at step 1. Unlike QDMC.sh (the full AI+RES driver, which loops
# over num_steps resampling stages), AI-DNS uses the AI emulator forecasts as
# direct estimates of the target observable ("AI Direct Numerical Simulation"),
# so no further PlaSim integration is needed after the forecast stage.
#
# Usage:
#   ./AI-DNS.sh CONFIG_FILE.json
#
# See config files in "RES/experiments/configs/derecho/AI-DNS" for examples.
# Cluster resource detection, configuration parsing, and the utility functions
# below are shared with QDMC.sh; refer to QDMC.sh for detailed comments.
#
#######################################################################################################################################################
# *** Experiment Computational Configurables (cluster-specific) ***
#######################################################################################################################################################
date_start=$(date)
CONFIG_FILE=$1
job_manager=$(jq -r '.job_manager' "$CONFIG_FILE")  # Job manager: "PBS" or "SLURM"
if [ "$job_manager" = "PBS" ]; then
    num_cpus=$(qstat -f $PBS_JOBID | grep "Resource_List.ncpus" | awk -F= '{print $2}' | tr -d '[:space:]')
    num_nodes=$(qstat -f $PBS_JOBID | grep "Resource_List.nodect" | awk -F= '{print $2}' | tr -d '[:space:]')
    nodes=($(sort -u $PBS_NODEFILE)) # names of the nodes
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
# Calculate cores per node
cores_per_node=$((num_cpus / num_nodes))
# Assign number of n
num_nodes_plasim=$num_nodes  # Assign initial number of nodes for PlaSim
if [ "$job_manager" = "SLURM" ]; then
    num_nodes_plasim=$((num_nodes - 1))
fi
# If num_nodes_plasim is 0, set it to 1
if [ "$num_nodes_plasim" -eq 0 ]; then
    num_nodes_plasim=1
fi
# Processes per node assigned for running PlaSim. A fraction of the cores is kept
# free because some CPUs are also used for postprocessing and file management.
ppn=$((cores_per_node * 6 / 7))
echo "########################################################"
echo "Computational parameters"
echo "########################################################"
date
echo "Available number of nodes: $num_nodes"
echo "Setting number of nodes for PlaSim to: $num_nodes_plasim"
echo "Available number of cores per node: $cores_per_node"
echo "Setting number of processes running per node (ppn) for PlaSim to: $ppn"
# Processes per run: must match the number of cores the PlaSim executable was
# compiled for (most_plasim_t42_l10_p8.x -> 8).
ppr=8
echo "Using Plasim compiled with $ppr cores per run"
num_parallel=$((ppn * num_nodes_plasim / ppr))   # Number of concurrent MPI applications running (number of members runs in parallel)
echo "Then number of parallel runs is set to: $num_parallel"
echo "########################################################"

function create_pumaburner_namelist() {
    PATH_YAML_CONFIG=$1
    PATH_POSTPROC_NL_DIR=$2
    experiment_name=$3
    postprocess_precip=false # Set value to track if we are postprocessing precipitation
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

# EXPERIMENT PARAMETERS
#######################################################################################################################################################
# Load parameters from config.json
echo "Loading parameters from $CONFIG_FILE"

experiment_name=$(jq -r '.experiment_name' "$CONFIG_FILE")  # Experiment name
region=$(jq -r '.region' "$CONFIG_FILE")  # Target region
N_particles=$(jq -r '.N_particles' "$CONFIG_FILE")  # Total number of ensemble members
dtau=$(jq -r '.dtau' "$CONFIG_FILE")  # Time between two resampling steps (in days)
num_steps=$(jq -r '.num_steps' "$CONFIG_FILE")  # Number of resampling steps (also called K in the paper)
target_duration=$(jq -r '.target_duration' "$CONFIG_FILE")  # Duration of the target event (in days)
EPS_perturb=$(jq -r '.EPS_perturb' "$CONFIG_FILE")  # Small perturbation epsilon
create_ICs_script=$(jq -r '.create_ICs_script' "$CONFIG_FILE")  # Script to create initial conditions
perturb_from_past=$(jq -r '.perturb_from_past' "$CONFIG_FILE")  # Whether to perturb from past (true/false)

# Resampling parameters
resampling_method=$(jq -r '.resampling_method' "$CONFIG_FILE")  # Resampling method: "pivotal" or "multinomial"
use_quantile=$(jq -r '.use_quantile' "$CONFIG_FILE")  # Whether to use quantile mapping step (true/false)
step_first_resampling=$(jq -r '.step_first_resampling' "$CONFIG_FILE")  # Whether to resample initial conditions (true/false)
resampling_last_step=$(jq -r '.resampling_last_step' "$CONFIG_FILE")  # Whether to resample the last step (true/false)
theta_type=$(jq -r '.theta_type' "$CONFIG_FILE")  # Theta type: "ensemble_mean", "ensemble_median", or "log_MGF_{beta}"
splitting_constant=$(jq -r '.splitting_constant' "$CONFIG_FILE")  # Splitting constant (C in the paper)
alpha=$(jq -r '.alpha' "$CONFIG_FILE")  # alpha (alpha in the paper) for computing V
divide_by_parent_weights=$(jq -r '.divide_by_parent_weights' "$CONFIG_FILE")  # Whether to divide by parent weights

# Forecast parameters
forecast_method=$(jq -r '.forecast_method' "$CONFIG_FILE")  # Forecast method: "PFS", "SFNO-PlaSim", "Pangu-PlaSim", "control", etc.
if [ $forecast_method == "Pangu-Plasim" ]; then
    PATH_YAML_CONFIG=$(jq -r '.PATH_YAML_CONFIG' "$CONFIG_FILE")
fi
N_members_fcst=$(jq -r '.N_members_fcst' "$CONFIG_FILE")  # Number of forecast members

# Paths
PATH_CODE=$(jq -r '.PATH_CODE' "$CONFIG_FILE")  # Path to AI-RES code
PATH_SCRATCH=$(jq -r '.PATH_SCRATCH' "$CONFIG_FILE")  # Scratch directory for output files
PATH_REFERENCE_RUN_DIR=$(jq -r '.PATH_REFERENCE_RUN_DIR' "$CONFIG_FILE")  # Path to reference run directory
POSTPROC_SCRIPT=$(jq -r '.POSTPROC_SCRIPT' "$CONFIG_FILE")  # Path to postprocessing script
if [ $forecast_method == "Pangu-Plasim" ]; then # If using Pangu-Plasim, create pumaburner namelist from Pangu-Plasim config
    PATH_POSTPROC_NL_DIR=$(jq -r '.PATH_POSTPROC_NL_DIR' "$CONFIG_FILE")  # Path to postprocessing script
    DIR_PANGUPLASIM_MODEL=$(jq -r '.DIR_PANGUPLASIM_MODEL' "$CONFIG_FILE")
    PanguPlasim_perturb=$(jq -r '.PanguPlasim_perturb' "$CONFIG_FILE")
    run_num=$(jq -r '.run_num' "$CONFIG_FILE")
    create_pumaburner_namelist $PATH_YAML_CONFIG $PATH_POSTPROC_NL_DIR $experiment_name
    nvidia-smi
    NUM_GPUS_PER_NODE=$(nvidia-smi -L | wc -l)
else # Else, read path to postprocessing namelist from config
    PATH_POSTPROC_NL=$(jq -r '.PATH_POSTPROC_NL' "$CONFIG_FILE")  
fi

# Debug mode
debug_mode=$(jq -r '.debug_mode' "$CONFIG_FILE")  # Whether to run in debug mode (true/false)

# Now, use these variables in your script as needed
if [[ "$debug_mode" == "true" ]]; then
    if [[ "$forecast_method" != "control" && "$forecast_method" != "control_random" ]]; then
        echo "Debug mode selected, forecast method must be control or control_random."
        echo "Forecast method set to control_random"
        forecast_method="control_random"
    fi
fi
# Delete output (it means that we only keep the last step for which we compute the target observable)
delete_output=$(jq -r '.delete_output' "$CONFIG_FILE")  # Whether to delete output (true/false)
# decide to save or not the plasim_output files, by default we save them
save_srv_output=$(jq -r '.save_srv_output // empty' "$CONFIG_FILE")
save_srv_output=${save_srv_output:-true}

# add also region at the end of the experiment name
experiment_basename="${experiment_name}_${region}"
# if the experiment_basename folder does not exist, create it
if [[ ! -d "$PATH_SCRATCH/RES/experiments/$experiment_basename" ]]; then
    mkdir -p $PATH_SCRATCH/RES/experiments/$experiment_basename
fi
# Check if the directory exists and increment the name if necessary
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
length_simu=$((num_steps*dtau)) # total length of the simulation in days
echo "length of the experiment = $length_simu"
echo "target_duration = $target_duration"
echo "step_first_resampling = $step_first_resampling"
echo "resampling_last_step = $resampling_last_step"
echo "perturb_from_past = $perturb_from_past"
echo "EPS_perturb = $EPS_perturb"
echo "create_ICs_script = $create_ICs_script"
# resampling params
echo "resampling_method = $resampling_method"
echo "use_quantile = $use_quantile"
echo "theta_type = $theta_type"
echo "splitting_constant = $splitting_constant"
echo "alpha = $alpha"
echo "divide_by_parent_weights = $divide_by_parent_weights"
# forecast params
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

#######################################################################################################################################################
# Other composite parameters
PATH_RESAMPLING=$PATH_CODE/resampling
PATH_REGIONS=$PATH_CODE/regions.json
DIR_PFS=$PATH_CODE/forecast_modules/PFS
DIR_PANGUPLASIMFS=$PATH_CODE/forecast_modules/PanguPlasim




#######################################################################################################################################################
# FUNCTIONS
#######################################################################################################################################################

function create_step_dir() {
    next_k=$1
    echo "Creating step directory for k = $next_k"
    for i in $(seq 0 $(($N_particles - 1))); do 
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/restart
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/output
        mkdir -p $PATH_EXP/step_$next_k/particle_$i/forecast
    done
}

function initialize_experiment() {
  # create the experiment directory
  rm -rf $PATH_EXP && mkdir -p $PATH_EXP

  # save the parameters in a json file
  cat <<EOF > $PATH_EXP/$experiment_name"_used_config.json"
  {
    "experiment_name": "$experiment_name",
    "region": "$region",
    "N_particles": $N_particles,
    "dtau": $dtau,
    "num_steps": $num_steps,
    "target_duration": $target_duration,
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

  # Change directory to the code directory
  cd $PATH_CODE
  # load the ICs
  echo "Loading the ICs"
  list_ICs=$(bash "$create_ICs_script" "$N_particles" "$region" "$length_simu" "$PATH_SCRATCH")
  # convert string to array
  list_ICs=($list_ICs)
  # echo first element of the list
  echo "List of ICs: ${list_ICs[@]}"
  

  # create the working tree
  echo "Creating the working tree"
  python3 $PATH_RESAMPLING/create_working_tree.py $PATH_EXP $N_particles ${list_ICs[@]} 
  # add a weights directory
  mkdir -p $PATH_EXP/resampling

  # create the step dir for k=1
  create_step_dir 0

  # create also a run directory
  echo "Creating the run directory"
  mkdir -p $PATH_EXP/run
  for i in $(seq 0 $(($N_particles - 1))); do # 0-based index convention, consistent with the python scripts
      mkdir -p $PATH_EXP/run/run_$i
      # copy the reference run directory
      cp -r $PATH_REFERENCE_RUN_DIR/. $PATH_EXP/run/run_$i
      # copy the i-th restart file from the list of ICs
      IC_i="${list_ICs[$i]}"
      cp $IC_i $PATH_EXP/step_0/particle_$i/restart/restart_end
      # modify the namelist to change EPSRESTART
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
    i=$1
    k=$2
    duration=$3
    index_run_par=$(( i % $num_parallel )) 
    ni=$((ppr * index_run_par / ppn))      # Index of the node to use
    sc=$((ppr * (index_run_par) % ppn))    # Starting core of range to bind to
    ec=$((sc + ppr - 1))                   # Ending core of range to bind to
    echo "Run particle $i at step $k: Node index $ni, cores $sc-$ec. "

    # cd to the run directory
    cd $PATH_EXP/run/run_$i

    get_output_path $i $k

    # Make sure to restart from the right restart file
    echo "Run particle $i at step $k started for $duration days"
    cp $PATH_EXP/step_$k/particle_$i/restart/restart_start plasim_restart
    # modify the namelist to change the number of days per step
    sed -i '/N_RUN_DAYS/s/=.*/=     '"$duration"'/' $PATH_EXP/run/run_$i/plasim_namelist
    # Run plasim
    [ -e plasim_output ] && rm -f plasim_output
    # NOTE: the CPU-binding flag differs between mpiexec versions (--cpu-bind vs
    # --membind); the PBS/SLURM branch below reflects the clusters this was
    # developed on. Adapt the flag to your local mpiexec if needed.
    if [ $job_manager = "PBS" ]; then
        mpiexec -host ${nodes[$ni]} -n $ppr --cpu-bind list:$sc-$ec ./most_plasim_t42_l10_p8.x
    else
        max_retries=10  # Maximum number of retries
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
    #########################################################################
    # Do the postprocessing and file management
    echo "run particle $i at step $k finished"
    echo "OUTPUT_PATH = $OUTPUT_PATH"
    echo "postprocessing started"
    [ -e plasim_output ] && bash $POSTPROC_SCRIPT $PATH_POSTPROC_NL $PATH_EXP/run/run_$i/plasim_output $PATH_EXP/step_$k/particle_$i/output/$OUTPUT_NAME &>> $PATH_EXP/outerr_postproc.log
    echo "postprocessing finished"
    # Save the plasim_output file if save_srv_output is true
    if [ $save_srv_output = true ]; then
        cp plasim_output $PATH_EXP/step_$k/particle_$i/output/plasim_output
    fi
    # Save the status file to the restart file
    [ -e plasim_status ] && cp plasim_status plasim_restart
    # Save the restart file
    [ -e plasim_restart ] && cp plasim_restart $PATH_EXP/step_$k/particle_$i/restart/restart_end
}


function run_particles_one_step() {
    next_k=$1 # it's called next_k because it's the next step to run and to avoid changing the value of k
    duration=$2
    echo "Running particles for step $next_k"
    # Run particles in parallel
    for i in $(seq 0 $(($N_particles - 1))); do
        if [ $((i % num_parallel)) -eq 0 ] && [ $i -ne 0 ]; then
            echo "Waiting all runs to finish (at run = $i)"
            wait
        fi
        echo "run_one_particle_one_step $i $next_k $duration"
        run_one_particle_one_step $i $next_k $duration &
        sleep 0.5 # important to avoid race condition
    done
}

function run_particles_one_step_doing_nothing() {
    next_k=$1
    duration=$2
    echo "Running particles for step $next_k"
    # Run particles in parallel
    for i in $(seq 0 $(($N_particles - 1))); do
        #Touch restart_end file and restart_start file
        touch $PATH_EXP/step_$next_k/particle_$i/restart/restart_end
        touch $PATH_EXP/step_$next_k/particle_$i/restart/restart_start
    done
    sleep 0.5
}


function run_PFS() {
    step_number=$1
    echo "Num members forecast = $N_members_fcst"
    num_members=$N_members_fcst
    lead_time=$((dtau * (num_steps - step_number))) # convention: step k=0 is the very resampling step, so at this stage lead_time should be dtau*num_steps
    # echo "lead_time = $lead_time"
    target_duration=$target_duration
    regions=($region)
    var="tas"

    for i in $(seq 0 $(($N_particles - 1))); do
        echo "PFS particle $i"
        cd $PATH_EXP/step_$step_number/particle_$i/forecast
        # get the restart file path
        path_restart=$PATH_EXP/step_$step_number/particle_$i/restart/restart_end
        dir_output=$PATH_EXP/step_$step_number/particle_$i/forecast
        basename_output="PFS_s"$step_number"_p"$i   # CAREFUL: file name must not be too long for burn7

        # create a config dict with all the variables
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
        # compute forecast with PFS
        python3 $DIR_PFS/PFS.py --config $PATH_CONFIG_PFS &>> $PATH_EXP/outerr_forecasts.log
    done
}

function run_PanguPlasim() {
    step_number=$1
    echo "Num members forecast = $N_members_fcst"
    num_members=$N_members_fcst
    lead_time=$((dtau * (num_steps - step_number))) # convention: step k=0 is the very first resampling step, so at this stage lead_time should be dtau*num_steps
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

    first_input_file=$(echo "$PANGUPLASIM_INPUT_FILES" | awk -F',' '{print $1}')
    echo "first input file = $first_input_file"
    init_datetime=$(python $DIR_PANGUPLASIMFS/get_init_datetime.py $first_input_file | tail -n 1)
    basename_output="PanguPlasimFS_s"$step_number
    PATH_CONFIG_PANGUPLASIM=$PATH_EXP/step_$step_number/particle_$i/forecast/config_PanguPlasim.json

    cat <<EOF > $PATH_CONFIG_PANGUPLASIM
        {
            "input_files": "${PANGUPLASIM_INPUT_FILES%?}",
            "dirs_output": "${PANGUPLASIM_OUTPUT_DIRS%?}",
            "basename_output": "$basename_output",
            "init_datetime": "$init_datetime",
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
    ssh "$NODE" "eval $cmd" &
    ((i++))
    done

    wait
}

function run_forecasts() {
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
        # do nothing
        echo "Control forecast method selected, doing nothing"
    fi
    if [ $forecast_method = "control_random" ]; then
        # do nothing
        echo "Control random forecast method selected, doing nothing"
    fi
    if [ $forecast_method = "Persistence" ]; then
        # do nothing
        echo "Persistence forecast method selected, doing nothing"
    fi
}

#######################################################################################################################################################
# MAIN
#
# AI-DNS workflow:
#   1. Initialize the experiment (working tree, run directories, ICs).
#   2. Integrate all particles with PlaSim for one step (step 0 -> 1).
#   3. Run the emulator forecasts once at step 1: the ensemble forecasts of the
#      target observable are the AI-DNS estimates (no further PlaSim runs).
#######################################################################################################################################################

initialize_experiment
# step_dir 0 is already created inside initialize_experiment
echo "Initializing the exp dir with step 0 -> 1" 
echo "=========== Resampling stage: Step 0 ================"
if [ $step_first_resampling = 0 ]; then
    wait
    run_forecasts 0
fi
create_step_dir 1
python3 $PATH_RESAMPLING/resampling.py --k 0 --working_tree_path $PATH_EXP/working_tree.pkl --config $PATH_EXP/$experiment_name"_used_config.json"
# Run plasim one step
echo "=========== Running stage: Step 0 -> Step 1 ================"
if [ $debug_mode = false ]; then
    run_particles_one_step 1 $dtau
else
    run_particles_one_step_doing_nothing 1 $dtau
fi
wait

# Single forecast/"resampling" stage at step 1: the emulator ensemble forecasts
# launched here provide the AI-DNS estimates of the target observable.
k=1
duration=$dtau
echo 
echo "============ Resampling stage: Step $k=============="
echo "Running forecasts"
wait
run_forecasts $k
wait
echo "Forecasts finished"
create_step_dir $((k + 1)) # create the step directory for next step
wait
echo "k=$k"
python3 $PATH_RESAMPLING/resampling.py --k $k --working_tree_path $PATH_EXP/working_tree.pkl --config $PATH_EXP/$experiment_name"_used_config.json"
wait

date_end=$(date)
echo "Date start: $date_start"
echo "Date end: $date_end"
# save the date_start and date_end in a file
echo "Date start: $date_start" > $PATH_EXP/date_start_end.txt
echo "Date end: $date_end" >> $PATH_EXP/date_start_end.txt

echo "AI-DNS experiment finished"
wait