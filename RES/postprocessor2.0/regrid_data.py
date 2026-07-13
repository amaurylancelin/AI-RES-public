"""Set a common grid on postprocessed netCDF files using CDO setgrid (grid.txt)."""
import os, sys, glob, subprocess
from tqdm import tqdm
from multiprocessing import Pool
from pathlib import Path

base_dir = Path(__file__).resolve().parent
sys.path.append(str(base_dir.parent))

GRID_FILE = base_dir / "grid.txt"


def regrid_data(args):
    """Apply `cdo setgrid` to one file; `args` is (new_file, old_file, delete_old_file, cdo_path)."""
    new_file, old_file, delete_old_file, cdo_path = args
    if not cdo_path:
        cdo_path = "cdo"
    cmd = [cdo_path, '-s', '-O', f'-setgrid,{GRID_FILE}', old_file, new_file]
    subprocess.run(cmd, check=True)
    if delete_old_file:
        os.remove(old_file)
        os.rename(new_file, old_file)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Regrid NetCDF files to the postprocessor grid.")
    parser.add_argument("input_dir", help="Directory containing .nc files to regrid")
    parser.add_argument("--cdo-path", default=None, help="Path to cdo executable")
    parser.add_argument("--workers", type=int, default=4, help="Number of parallel workers")
    args = parser.parse_args()

    files = sorted(glob.glob(os.path.join(args.input_dir, "*.nc")))
    new_files = [".".join(file.split(".")[:-1]) + "_regrid.nc" for file in files]
    args_in = [(new_file, file, False, args.cdo_path) for file, new_file in zip(files, new_files)]
    with Pool(args.workers) as pool:
        list(tqdm(pool.imap(regrid_data, args_in), total=len(files), desc="Regridding data..."))
