#!/bin/bash
#######################################################################################################################################################
# *** Experiment Computational Configurables ***
#######################################################################################################################################################
# Extract the number of CPUs (128) and the number of nodes (2) from the qstat output
date_start=$(date)
CONFIG_PATH=$1
job_manager=$(jq -r '.job_manager' "$CONFIG_PATH")
if [ "$job_manager" = "PBS" ]; then
    num_cpus=$(qstat -f $PBS_JOBID | grep "Resource_List.ncpus" | awk -F= '{print $2}' | tr -d '[:space:]')
    num_nodes=$(qstat -f $PBS_JOBID | grep "Resource_List.nodect" | awk -F= '{print $2}' | tr -d '[:space:]')
    nodes=($(uniq $PBS_NODEFILE)) # names of the nodes
elif [ "$job_manager" = "SLURM" ]; then
    num_cpus=$SLURM_NTASKS
    num_nodes=$SLURM_NNODES
    nodes=($(scontrol show hostnames $SLURM_JOB_NODELIST))
else
    echo "Job manager not supported"
    exit 1
fi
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
ppn=$((cores_per_node * 3 / 4))
echo "########################################################"
echo "Available number of nodes: $num_nodes"
echo "Setting number of nodes for PlaSim to: $num_nodes_plasim"
echo "Available number of cores per node: $cores_per_node"
echo "Setting number of processes running per node (ppn) for PlaSim to: $ppn"
ppr=8      # Processes per run (it's the number of cores per run that Plasim was compiled with) (usually 8, don't change) 
echo "Using Plasim compiled with $ppr cores per run"
num_parallel=$((ppn * num_nodes_plasim / ppr))   # Number of concurrent MPI applications running (number of members runs in parallel)
echo "Then number of parallel runs is set to: $num_parallel"
echo "########################################################"
#######################################################################################################################################################

# INPUT VARIABLES
# PATH_RESTART=$1
# DIR_OUTPUT=$2
# basename_output=$3
# num_members=$4
# lead_time=$5
# target_duration=$6


# PATH_SCRATCH="/path/to/scratch/PLASIM"
# PATH_REFERENCE_RUN_DIR="/path/to/AI-RES/RES/reference_run_dir/derecho/run"
# PATH_POSTPROC_NL="/path/to/AI-RES/RES/namelists_postproc/lightweight_A.nl"
# POSTPROC_SCRIPT="/path/to/AI-RES/RES/namelists_postproc/derecho/submit_burn.sh"


#         cat <<EOF > $PATH_CONFIG_PFS
#         {
#             "path_restart": "$path_restart",
#             "dir_output": "$dir_output",
#             "basename_output": "$basename_output",
#             "num_members": $num_members,
#             "lead_time": $lead_time,
#             "target_duration": $target_duration,
#             "var": "$var",
#             "regions": "${regions[@]}",
#             "job_manager": "$job_manager",
#             "PATH_SCRATCH": "$PATH_SCRATCH",
#             "PATH_REFERENCE_RUN_DIR": "$PATH_REFERENCE_RUN_DIR",
#             "PATH_POSTPROC_NL": "$PATH_POSTPROC_NL",
#             "POSTPROC_SCRIPT": "$POSTPROC_SCRIPT",
#             "PATH_REGIONS": "$PATH_REGIONS"
#         }
# EOF

# Parse the configuration file
PATH_RESTART=$(jq -r '.path_restart' "$CONFIG_PATH")
DIR_OUTPUT=$(jq -r '.dir_output' "$CONFIG_PATH")
basename_output=$(jq -r '.basename_output' "$CONFIG_PATH")
num_members=$(jq -r '.num_members' "$CONFIG_PATH")
lead_time=$(jq -r '.lead_time' "$CONFIG_PATH")
target_duration=$(jq -r '.target_duration' "$CONFIG_PATH")

PATH_SCRATCH=$(jq -r '.PATH_SCRATCH' "$CONFIG_PATH")
PATH_REFERENCE_RUN_DIR=$(jq -r '.PATH_REFERENCE_RUN_DIR' "$CONFIG_PATH")
PATH_POSTPROC_NL=$(jq -r '.PATH_POSTPROC_NL' "$CONFIG_PATH")
POSTPROC_SCRIPT=$(jq -r '.POSTPROC_SCRIPT' "$CONFIG_PATH")


# Composed variables
# PATH_STANDARD_NAMELIST=$PATH_REFERENCE_RUN_DIR/plasim_namelist
########### 
# Set EPSRESTART to default value if not already defined in environment
EPSRESTART=${EPSRESTART:-0.001} # default value for PlaSim ensembles (do not change)
echo "EPSRESTART = $EPSRESTART"
delete_run_directory=false
# COMPOSED VARIABLES
N_RUN_DAYS=$((lead_time + target_duration))
echo "N_RUN_DAYS = $N_RUN_DAYS"
# if basename_output is not provided, use the default
if [ -z "$basename_output" ]; then
    basename_output="PFS_output_"
fi

# Postprocessing

# from the global variables
random_number=$(printf "%05d" $((RANDOM % 100000)))
DIR_RUN=$PATH_SCRATCH/PFS/$random_number
# if DIR_RUN exists, add a two-digit random number to the end of the directory name
if [ -d "$DIR_RUN" ]; then
    echo "Directory $DIR_RUN already exists, adding a random number at the end"
    suffix=$(printf "%02d" $((RANDOM % 100)))  # New random number to avoid collisions
    DIR_RUN="${DIR_RUN}_${suffix}"
fi

# create output directory if not exist
if [ ! -d $DIR_OUTPUT ]; then
    mkdir -p $DIR_OUTPUT
    echo "Output directory created at $DIR_OUTPUT"
fi

# Start from a particular restart file: /path/to/scratch/PLASIM/data/sim51/restart_files/MOST_REST.00299
echo "Run directory is set up"


#######################################################################################################################################################
function initialize_members_run_directory() {
    run_number=$(printf "%04d" $1)
    # copy run directory and rename
    # if $PATH_EXP/run_${run_number} exist, delete it
    if [ -d $DIR_RUN/run_${run_number} ]; then
        rm -rf $DIR_RUN/run_${run_number}
    fi
    mkdir -p $DIR_RUN/run_${run_number}
    cp -r $PATH_REFERENCE_RUN_DIR/. $DIR_RUN/run_${run_number}
    # echo "run directory copied"
    # # choose namelist in $PATH_WORK/experiments/$EXP/plasim_namelist to replace the one in the run directory
    # cp $PATH_STANDARD_NAMELIST $DIR_RUN/run_${run_number}/plasim_namelist
    # Work in the experiment run directory
    cd $DIR_RUN/run_${run_number}

    # Create the restart file
    rm -f plasim_restart
    rm -f Abort_Message
    # Start from a particular restart file (so copy it to the run directory)
    cp $PATH_RESTART $DIR_RUN/run_${run_number}/plasim_restart
    # echo "run directory initialized for trajectory $run_number"
    # modify the namelist to change epsilon in EPSRESTART 
    sed -i '/EPSRESTART/s/=.*/=     '"$EPSRESTART"'/' $DIR_RUN/run_${run_number}/plasim_namelist
    sed -i '/N_RUN_DAYS/s/=.*/=     '"$N_RUN_DAYS"'/' $DIR_RUN/run_${run_number}/plasim_namelist
    if [ $run -eq 1 ]; then
        echo "namelist modified with EPSRESTART = $EPSRESTART for initial condition only"
        echo "namelist modified with N_RUN_DAYS = $N_RUN_DAYS"
    fi
}


function run_member() {
    index_run_exp=$((($1 - 1) % $num_parallel))    # Index of parallel experiment
    ni=$((ppr * (index_run_exp) / ppn))    # Number of node to use # in fact my formula here is not appropriate so it will always be node 0, but it's ok 
    sc=$((ppr * (index_run_exp) % ppn))    # Starting core of range to bind to
    ec=$((sc + ppr - 1))            # Ending core of range to bind to
    echo "Run $1: Node index $ni, cores $sc-$ec. Epsilon = $EPSRESTART"
    run_number=$(printf "%04d" $1)

    # Work in the experiment run directory
    cd $DIR_RUN/run_${run_number}
    # Create the output file name
    OUTPUT_FILE_NAME=$(printf '%s_run.%s_plasim_output.nc' "$basename_output" "$run_number")

    ######## RUN PLASIM #######################################################
    echo "Run $run_number started"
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
    # Do the postprocessing and file management
    echo "Run $run_number finished"
    # if plasim_output does not exist, wait (THIS LINE IS NOT SUPOSED TO BE NECESSARY, only for STAMPEDE3)
    while [ ! -e plasim_output ]; do
        echo "plasim_output does not exist, sleeping for 1 seconds"
        sleep 1
    done
    # Check if postprocessing should be skipped
    if [ "${SKIP_POSTPROC:-0}" = "1" ]; then
        echo "Skipping postprocessing, copying plasim_output directly"
        OUTPUT=$(printf 'plasim_output_%s' "$run_number")
        cp $DIR_RUN/run_${run_number}/plasim_output $DIR_OUTPUT/$OUTPUT
        echo "plasim_output copied to $DIR_OUTPUT"
    else
        echo "postprocessing started"
        [ -e plasim_output ] && bash $POSTPROC_SCRIPT $PATH_POSTPROC_NL $DIR_RUN/run_${run_number}/plasim_output $DIR_OUTPUT/$OUTPUT_FILE_NAME
        echo "postprocessing finished"
    fi
    count_run=$((count_run + 1))
}
#######################################################################################################################################################

#################################
echo "INITIALIZING RUN DIRECTORY"
for run in $(seq $num_members); do
    initialize_members_run_directory $run
done
echo "run directories initialized"

count_run=0
#################################
# Start our independent runs as background processes
echo "number of members: $num_members"
for run in $(seq $num_members); do
    if [ $((run % num_parallel)) -eq 1 ] && [ $run -ne 1 ]; then
        echo "waiting for all parallel runs to finish at run = $run"
        wait
    fi
    run_member $run &
    # wait for 3 seconds
    sleep 0.02 # important to avoid race condition
done

wait # 03/03/2025: this wait here is critical to ensure that all runs/postprocessing are finished before exiting the script !!

# delete the run directory
if [ $delete_run_directory = true ]; then
    rm -rf $DIR_RUN
fi

date_end=$(date)
echo "date_start = $date_start"
echo "date_end = $date_end"
# Block job exit until all processes are finished
# sleep 10
# wait 
# sleep 1