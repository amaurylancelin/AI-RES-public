#PBS -S /bin/bash
#PBS -A YOUR_PROJECT_CODE
#PBS -q main
#PBS -l select=1:ncpus=32:mem=1000MB
#PBS -l walltime=02:30:00
#PBS -N disk_usage
#PBS -o /path/to/AI-RES/RES/src/logs
#PBS -j oe
#PBS -m abe
#PBS -M YOUR_EMAIL

date
echo "Printing the size of each directory in the path"
path_to_search="/path/to/scratch" #"/path/to/scratch/"
echo "Path to search: $path_to_search"
# maxdepth=8

find "$path_to_search" -mindepth 1 -maxdepth 1 -type d -print0 \
| xargs -0 -n1 -P32 du -sh \
| tee /dev/stderr \
| awk '{
    size = $1
    unit = substr(size, length(size), 1)
    value = substr(size, 1, length(size)-1)
    if (unit == "T") total += value * 1024 * 1024 * 1024
    else if (unit == "G") total += value * 1024 * 1024
    else if (unit == "M") total += value * 1024
    else if (unit == "K") total += value
    else total += value # assume KB
}
END {
    if (total > 1024 * 1024 * 1024)
        printf "Total: %.2fT\n", total / (1024 * 1024 * 1024);
    else if (total > 1024 * 1024)
        printf "Total: %.2fG\n", total / (1024 * 1024);
    else if (total > 1024)
        printf "Total: %.2fM\n", total / 1024;
    else
        printf "Total: %dK\n", total;
}'

echo "Number of files in the path"
find $path_to_search -type f | wc -l
date
echo "Done."
