#PBS -S /bin/bash
#PBS -A YOUR_PROJECT_CODE
#PBS -q main
#PBS -l select=1:ncpus=1:mem=1000MB
#PBS -l walltime=00:20:00
#PBS -N save_results
#PBS -o /path/to/AI-RES/RES/src/logs
#PBS -j oe
#PBS -m abe
#PBS -M YOUR_EMAIL

date
cluster=$1
# if empty, use derecho
if [ -z "$cluster" ]; then
    cluster="derecho"
fi
if [ "$cluster" = "Stampede3" ]; then
    src_root="/path/to/scratch/PLASIM/RES/experiments"
    dest_root="/path/to/AI-RES/RES/experiments/saved_results"
elif [ "$cluster" = "derecho" ]; then
    src_root="/path/to/scratch/PLASIM/RES/experiments"
    dest_root="/path/to/AI-RES/RES/experiments/saved_results"
fi

echo "Copying results from $src_root to $dest_root"

count=0

find "$src_root" -maxdepth 4 -type f \( -name "*.npy" -o -name "*.json" -o -name "*.pkl" \) \
    ! -path "*PanguPlasim*" \
    ! -path "*/failed/*" \
    ! -path "*/old/*" \
    -print0 |
while IFS= read -r -d '' src_file; do
    rel_path="${src_file#$src_root/}"
    exp_dir=$(dirname "$rel_path")
    dest_dir="$dest_root/$exp_dir"
    dest_file="$dest_dir/$(basename "$src_file")"

    if [ ! -f "$dest_file" ]; then
        mkdir -p "$dest_dir"
        echo "Copying $src_file to $dest_dir/"
        cp "$src_file" "$dest_dir/"
    fi

    count=$((count + 1))
    if (( count % 100 == 0 )); then
        echo "$count files processed..."
    fi
done
date
echo "Done."
