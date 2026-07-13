"""Perfect Forecast System (PFS) forecast module.

Given a PlaSim restart file, this script launches an ensemble of perturbed
PlaSim forecasts (via PFS_run.bash), then computes for each member the target
observable A (regional and temporal average of `var` over `target_duration`
days after `lead_time` days) and saves the resulting distribution as
``<basename_output>_A_<region>.npy`` in ``dir_output``.

It is called by the experiment drivers (QDMC.sh / AI-DNS.sh), which generate
the JSON configuration file on the fly. Example configuration:

    {
        "path_restart": "...",           # PlaSim restart file to forecast from
        "dir_output": "...",             # where forecast outputs are written
        "basename_output": "...",        # basename of the output files
        "num_members": 100,              # ensemble size
        "lead_time": 25,                 # days before the target event
        "target_duration": 7,            # duration of the target event (days)
        "var": "tas",                    # forecast variable
        "regions": ["France"],           # target region(s), keys of regions.json
        "job_manager": "PBS",
        "PATH_SCRATCH": "...",
        "PATH_REFERENCE_RUN_DIR": "...",
        "PATH_POSTPROC_NL": "...",
        "POSTPROC_SCRIPT": "...",
        "PATH_REGIONS": "...",           # path to regions.json
        "DIR_PFS": "..."                 # path to this module
    }

Usage:
    python3 PFS.py --config CONFIG_FILE.json
"""
import os 
import sys
import subprocess
import numpy as np  
import xarray as xr
import datetime
import json
import time
from multiprocessing import Pool
import argparse

parser = argparse.ArgumentParser(description="Run a PFS ensemble forecast.")
parser.add_argument("--config", type=str, required=True, help="Path to the config file")

args = parser.parse_args()
config_path = args.config
# INPUT VARIABLES
# Parse the configuration file
with open(config_path, 'r') as f:
    config = json.load(f)

# Extract variables from the configuration
PATH_RESTART = config['path_restart']
DIR_OUTPUT = config['dir_output']
basename_output = config['basename_output']
num_members = config['num_members']
lead_time = config['lead_time']
target_duration = config['target_duration']
var = config['var']
regions = config['regions']
job_manager = config['job_manager']
PATH_SCRATCH = config['PATH_SCRATCH']
PATH_REFERENCE_RUN_DIR = config['PATH_REFERENCE_RUN_DIR']
PATH_POSTPROC_NL = config['PATH_POSTPROC_NL']
POSTPROC_SCRIPT = config['POSTPROC_SCRIPT']
PATH_REGIONS = config['PATH_REGIONS']
DIR_PFS = config['DIR_PFS']

def compute_A_distrib_single_file(args):
    """
    Compute the observable A for a single PlaSim (forecast member) output file.

    `args` is a tuple (path, target_duration, lead_time, var, region). Returns
    the regional mean of `var` (in Celsius) averaged over `target_duration`
    daily means starting `lead_time` days after the beginning of the file.
    """
    # Open the dataset for existing paths
    path, target_duration, lead_time, var, region = args
    ds = xr.open_dataset(path, decode_times=True, use_cftime=True)
    # Load region boundaries from a JSON file
    with open(PATH_REGIONS, 'r') as f:
        regions = json.load(f)
    lon_region = regions[region]['lon']
    lat_region = regions[region]['lat']
    # Select the region of interest from the dataset
    ds_region = ds.sel(lon=lon_region, lat=lat_region, method='nearest')
    # Compute the distribution of A values for the selected region and variable
    A = ds_region[var].mean(dim=['lon', 'lat']) - 273.15  # Convert temperature from Kelvin to Celsius
    A = A.resample(time='1D').mean()  # Resample to daily mean
    A = A.isel(time=slice(lead_time, lead_time+target_duration))  # Select the first T days
    A = A.mean(dim='time')  # Compute the mean over the selected time period
    return A.values


def compute_A_distrib(pool, DIR_OUTPUT, basename_output, members=np.arange(1, num_members+1), target_duration=7, lead_time=0, 
                      var="tas", region="France", remove_plasim_output=True):
    """
    Computes and saves the distribution of A values for a given region and variable over a specified time period.

    Parameters:
    - DIR_OUTPUT (str): The directory where the output files are stored.
    - basename_output (str): The base name of the output file.
    - members (numpy array): An array of member numbers to process.
    - target_duration (int): The number of days to consider for the distribution.
    - var (str): The variable to compute the distribution for (e.g., 'tas' for temperature).
    - region (str): The region to compute the distribution over (e.g., 'France').
    - remove_plasim_output (bool): If True, removes the plasim output files after processing.

    Returns:
    - A values (numpy array): The computed distribution of A values.
    """
    # Construct paths to the plasim output files
    paths = [f"{DIR_OUTPUT}/{basename_output}_run.{member:04d}_plasim_output.nc" for member in members]
    # Filter out existing paths
    existing_paths = [path for path in paths if os.path.exists(path)]
    # Issue a warning if not all expected paths exist
    if len(existing_paths) != len(paths):
        print(f"WARNING: {len(existing_paths)}/{len(paths)} paths exist")

    # use multiprocessing to compute the A values
    args = [(path, target_duration, lead_time, var, region) for path in existing_paths]
    A = pool.map(compute_A_distrib_single_file, args)
    A = np.array(A)
    # Save the computed A values to a numpy file
    print(f"Saving A values to {DIR_OUTPUT}/{basename_output}_A_{region}.npy")
    np.save(f"{DIR_OUTPUT}/{basename_output}_A_{region}.npy", A)
    # Optionally remove the plasim output files
    if remove_plasim_output:
        print(f"Removing plasim output files from {DIR_OUTPUT}")
        for path in existing_paths:
            os.remove(path)
    # add a condition to ensure A is a len(members) vector 
    if A.shape != (len(members),):
        print(f"WARNING: A is not a {len(members)} vector, it is {A.shape}, padding with last value.")
        new_A = np.zeros(len(members))
        new_A[:A.shape[0]] = A
        new_A[A.shape[0]:] = A[-1]
        A = new_A
    return A



if __name__ == "__main__":
    print("Using forecast config file: ", config_path)
    # print(f"Regions: {regions}")
    cmd = f"bash {DIR_PFS}/PFS_run.bash {config_path}"
    subprocess.run(cmd, shell=True)
    # small delay to let the filesystem settle before reading the forecast files
    time.sleep(5)
    print("Beginning to compute A values")
    available_cores = Pool()._processes
    num_workers = np.min([available_cores - 12, 12])
    pool = Pool(processes=num_workers)
    print(f"Using {num_workers} cores")
    print(f"Starting A computation at {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    for i, region in enumerate(regions):
            print(f"Computing A values for region {region}")
            # only remove the raw forecast outputs once the last region is processed
            remove_plasim_output = True if i == len(regions) - 1 else False
            A_region = compute_A_distrib(pool, DIR_OUTPUT, basename_output, members= np.arange(1, num_members+1), lead_time=lead_time, target_duration=target_duration, 
                                  var = "tas", region = region, remove_plasim_output=remove_plasim_output)
    print(f"Finished A computation at {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

