# CARREFUL DO NOT PRINT ANYTHING EXCEPT THE LIST OF ICs AT THE END, otherwise it will fail with QDMC.sh
# NOTE: The folder single_3_cold currently only contains a single restart file at the date of 12/14. If you had to change the total length of the simulation, you would need to add more files to the folder to ensure that the target period is still starting on January 13.
num_particles=$1
region=$2
length_simu=$3
PATH_SCRATCH=$4


# if PATH_SCRATCH is not provided, use the default path
if [ -z "$PATH_SCRATCH" ]; then
    PATH_SCRATCH="/path/to/scratch/PLASIM"
fi


folder_IC="${PATH_SCRATCH}/data/IC_RES/single_3_cold"
# They are all starting on December 14th

# list all files that start with MOST_REST in the folder
files_IC=($(ls ${folder_IC} | grep -E "^MOST\."))

# asign a number of copy to each file to have num_particles files in total
number_copy_per_file=$(($num_particles / ${#files_IC[@]}))
# echo "number_copy_per_file: $number_copy_per_file" #
list_ICs=()
for file in ${files_IC[@]}; do
    for i in $(seq 1 $number_copy_per_file); do
        list_ICs+=(${folder_IC}/${file})
    done
done



# check that the list_ICs has num_particles files
if [ ${#list_ICs[@]} -ne $num_particles ]; then
    # echo "Warning: the list_ICs has ${#list_ICs[@]} files, not $num_particles. Padding."
    # if not, pad by adding files until it has num_particles files
    while [ ${#list_ICs[@]} -lt $num_particles ]; do
        for file in ${files_IC[@]}; do
            list_ICs+=(${folder_IC}/${file})
        done
    done
fi
if [ ${#list_ICs[@]} -gt $num_particles ]; then
    # keep only the first num_particles files
    # echo "Warning: the list_ICs has ${#list_ICs[@]} files, more than $num_particles. Truncating."
    list_ICs=(${list_ICs[@]:0:$num_particles})
fi




echo "${list_ICs[@]}"
# for IC in ${list_ICs[@]}; do
#     echo $IC
# done



