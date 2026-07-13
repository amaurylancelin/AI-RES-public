num_particles=$1
region=$2
length_simu=$3
PATH_SCRATCH=$4

region_imposed="France" # impose France because it's unconditional, can use the same control run.
folder_IC="${PATH_SCRATCH}/data/IC_RES/${region_imposed}_single_1"

# if [ "$region" == "France" ]; then
#     number_target=6186 # first day of August of year 23 of training data
# elif [ "$region" == "PNW" ]; then
#     number_target=8018 # 6th day of August of year 28 of training data
# else
#     echo "Region not supported"
#     exit 1
# fi
number_target=6186

# get the number of the IC
number_IC=$(($number_target - $length_simu))

# put the number_target in the format of 00000
number_IC_formatted=$(printf "%05d" $number_IC)
file_IC="MOST_REST.${number_IC_formatted}"
path_IC="${folder_IC}/${file_IC}"


# return a list of num_particles copy of the path_IC
list_ICs=()
for i in $(seq 1 $num_particles); do
    list_ICs+=($path_IC)
done

echo "${list_ICs[@]}"

# France_ref_1st_july = "06155"
# PNW_ref_1st_july = "07982"

