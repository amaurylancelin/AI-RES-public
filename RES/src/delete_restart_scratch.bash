#PBS -S /bin/bash
#PBS -A YOUR_PROJECT_CODE
#PBS -q main
#PBS -l select=1:ncpus=1:mem=2000MB
#PBS -l walltime=03:00:00
#PBS -N rm_restarts
#PBS -o /path/to/AI-RES/RES/src/logs
#PBS -j oe
#PBS -m abe
#PBS -M YOUR_EMAIL

date
dir_to_delete_restart="/path/to/scratch/PLASIM/RES/experiments"
echo "Deleting restart files (and co) in $dir_to_delete_restart"
maxdepth=10

function del_restarts(){
    echo "Searching for restart directories..."
    dirs=$(find "$1" -maxdepth $maxdepth -type d -name "restart")
    echo "Found $(echo "$dirs" | grep -c .) restart directories."
    echo "$dirs" | xargs -r rm -rf

    echo "Searching for files with 'plasim_restart' in the name..."
    files_restart=$(find "$1" -maxdepth $maxdepth -type f -name "*plasim_restart*")
    echo "Found $(echo "$files_restart" | grep -c .) files with 'plasim_restart'."
    echo "$files_restart" | xargs -r rm -rf

    echo "Searching for files with 'plasim_status' in the name..."
    files_status=$(find "$1" -maxdepth $maxdepth -type f -name "*plasim_status*")
    echo "Found $(echo "$files_status" | grep -c .) files with 'plasim_status'."
    echo "$files_status" | xargs -r rm -rf

    # plasim_outpout as well
    echo "Searching for files named exactly 'plasim_output'..."
    files_output=$(find "$1" -maxdepth $maxdepth -type f -name "plasim_output")
    echo "Found $(echo "$files_output" | grep -c .) files named exactly 'plasim_output'."
    echo "$files_output" | xargs -r rm -rf
}

del_restarts $dir_to_delete_restart $maxdepth
date
echo "Done."