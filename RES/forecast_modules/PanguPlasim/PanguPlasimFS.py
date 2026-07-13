"""Pangu-Plasim ensemble forecast module.

This script runs ensemble forecasts with the Pangu-Plasim AI emulator for a
set of particles (each defined by an initial-condition netCDF file), computes
for each ensemble member the target observable A (regional and temporal
average of `var` over `target_duration` days after `lead_time` days), and
saves the per-particle distributions as
``PanguPlasimFS_s<step>_p<i>_A_<region>.npy`` in the particle forecast
directories.

It is designed to be launched with torchrun (multi-GPU / multi-node) by the
experiment drivers (QDMC.sh / AI-DNS.sh), which generate the JSON config file
on the fly. The emulator code itself (Stepper, YParams, ...) is imported from
--panguplasim_model_dir.

Usage:
    torchrun [...] PanguPlasimFS.py --config CONFIG_FILE.json \
        --panguplasim_model_dir /path/to/PanguWeather-ens
"""
import os, glob
import sys
import subprocess
import numpy as np  
import xarray as xr
import datetime
import json
import time
from multiprocessing import Pool
import argparse
import torch
import torch.distributed as dist
from torch.nn.parallel import DistributedDataParallel
import logging
from pathlib import Path
import cftime
from itertools import product
from natsort import natsorted
from tqdm import tqdm


def cleanup():
    """Destroy the torch.distributed process group at exit (if initialized)."""
    if dist.is_initialized():
        dist.destroy_process_group()
        
import atexit
atexit.register(cleanup)

def compute_A_ensemble(args):
    """
    Compute and save the observable A for a chunk of ensemble members.

    Called by the emulator's Stepper as `obs_function`. For each forecast
    dataset in `ds_list` (one per particle) and each target region, computes
    the regional mean of `var` averaged over `target_duration` daily means
    starting `lead_time` days after initialization, and saves it to
    ``<save_basename>_<ensemble_start>-<ensemble_end>_A_<region>.npy``.
    The per-chunk files are later merged by `combine_A_ensemble`.
    """
    ds_list, particle_idxs_list, ensemble_start, ensemble_end, save_basenames, target_duration, lead_time, var, regions, PATH_REGIONS = args
    for ds, particle_idx in zip(ds_list, particle_idxs_list):
        with open(PATH_REGIONS, 'r') as f:
            all_regions = json.load(f)
        for region in regions:
            lon_region = all_regions[region]['lon']
            lat_region = all_regions[region]['lat']
            # Select the region of interest from the dataset
            ds_region = ds.sel(lon=lon_region, lat=lat_region, method='nearest')
            # Compute the distribution of A values for the selected region and variable
            if var in ['tas', 'ta']:
                A = ds_region[var].mean(dim=['lon', 'lat']) - 273.15  # Convert temperature from Kelvin to Celsius
            else:
                A = ds_region[var].mean(dim=['lon', 'lat'])
            A = A.resample(time='1D').mean()  # Resample to daily mean
            A = A.isel(time=slice(lead_time, lead_time+target_duration))  # Select the first T days
            A = A.mean(dim='time')  # Compute the mean over the selected time period
            filepath = save_basenames[particle_idx] + f'_{ensemble_start:04d}-{ensemble_end:04d}_A_{region}.npy'
            np.save(filepath, A.values.flatten())
        
def combine_A_ensemble(params, regions):
    """
    Merge the per-chunk A files written by `compute_A_ensemble` into a single
    ``<save_basename>_A_<region>.npy`` file per particle and region, then
    remove the intermediate chunk files.
    """
    ensemble_member_splits = np.arange(0, params.num_ensemble_members+params.ensemble_members_per_pred,
                                       params.ensemble_members_per_pred)
    all_files = []
    for save_basename, region in tqdm(product(params.save_basenames, regions), 
                                      total = len(params.save_basenames)*len(regions),
                                      desc = "Combining obs files..."):
        data = []
        for ensemble_start, ensemble_end in zip(ensemble_member_splits[:-1], ensemble_member_splits[1:]):
            ensemble_end = min(ensemble_end, params.num_ensemble_members)
            file = save_basename + f'_{ensemble_start:04d}-{ensemble_end:04d}_A_{region}.npy'
            all_files.append(file)
            data.append(np.load(file))
        data = np.concat(data, axis = 0)
        filepath_out = save_basename + f'_A_{region}.npy'
        #print(f'Obs filepath: {filepath_out}')
        np.save(filepath_out, data)
    for file in all_files:
        os.remove(file)
            
    

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Run a Pangu-Plasim ensemble forecast.")
    parser.add_argument("--config", type=str, required=True, help="Path to the config file")
    parser.add_argument("--panguplasim_model_dir", type=str, default = "", help="Path to PanguPlasim model directory containing model description, helper functions, etc.")
    # --local-rank is passed by some torchrun/launcher setups
    parser.add_argument("--local-rank", type=int)

    args = parser.parse_args()
    sys.path.append(args.panguplasim_model_dir)
    from utils import logging_utils
    logging_utils.config_logger()
    from ensemble_inference import Stepper
    from utils.YParams import YParams

    config_path = args.config
    # Parse the configuration file
    with open(config_path, 'r') as f:
        config = json.load(f)

    # Extract variables from the configuration
    INPUT_FILES = config['input_files']
    DIRS_OUTPUT = config['dirs_output']
    num_members = config['num_members']
    basename_output = config['basename_output']
    init_datetimes = config['init_datetimes']
    lead_time = config['lead_time']
    target_duration = config['target_duration']
    var = config['var']
    regions = config['regions']
    job_manager = config['job_manager']
    PATH_SCRATCH = config['PATH_SCRATCH']
    PATH_REFERENCE_RUN_DIR = config['PATH_REFERENCE_RUN_DIR']
    PATH_REGIONS = config['PATH_REGIONS']
    DIR_PANGUPLASIMFS = config['DIR_PANGUPLASIMFS']
    PATH_YAML_CONFIG = config['PATH_YAML_CONFIG']
    run_num = config['run_num']
    epsilon_factor = config['PanguPlasim_perturb']

    params = YParams(os.path.abspath(PATH_YAML_CONFIG), 'PLASIM')
    params['run_iter'] = 1
    if hasattr(params, 'diagnostic_variables'):
        if len(params.diagnostic_variables) > 0:
            params['has_diagnostic'] = True
        else:
            params['has_diagnostic'] = False
    else:
        params['has_diagnostic'] = False
    print(f'Has diagnostic: {params.has_diagnostic}')
    if not hasattr(params, 'num_ensemble_members'):
        params['num_ensemble_members'] = 1
    os.environ["WANDB_MODE"] = "offline"
    params['init_nc_filepaths'] = INPUT_FILES.split(',')
    params['output_dirs'] = DIRS_OUTPUT.split(',')
    params['save_basenames'] = [os.path.join(output_dir, basename_output + f'_p{i}') for i, output_dir in enumerate(params.output_dirs)]
    print('save_basenames: ', params['save_basenames'])
    params['init_datetimes'] = init_datetimes
    params['num_ensemble_members'] = num_members
    params['ensemble_inference_hours'] = int((lead_time + target_duration) * 24)
    params['epsilon_factor'] = epsilon_factor
    params['nc_bc_offset'] = 0

    # Recent checkpoints (0514/0515/0525) use the new model class; older
    # checkpoints require the legacy model implementation.
    if params['name'] == 'Pangu-PLASIM-0515' or params['name'] == 'Pangu-PLASIM-0514' or params['name'] == 'Pangu-PLASIM-0525':
        params['use_legacy_model'] = False
        print("use_legacy_model == False")
    else:
        params['use_legacy_model'] = True
        print("use_legacy_model == True")

    # Patch nc_bc_offset issue if we use the old data for providing boundary conditions
    if params['data_dir']=="/path/to/scratch/PLASIM/data/h5/plev_data":
        print("Patching nc_bc_offset issue if we use the old data for providing boundary conditions, set nc_bc_offset to 18")
        params['nc_bc_offset'] = 18

    debug = False
    if hasattr(params, "debug"):
        debug = params.debug
    if debug:
        params['world_size'] = 1
        os.environ['WANDB_MODE'] = 'offline'
    else:
        print('World size from OS: %d' % int(os.environ['WORLD_SIZE']))
        print('World size from Cuda: %d' % torch.cuda.device_count())
        if 'WORLD_SIZE' in os.environ:
            params['world_size'] = int(os.environ['WORLD_SIZE'])
            print(params['world_size'])
        else:
            params['world_size'] = torch.cuda.device_count()
            print(params['world_size'])
    params['batch_size']=params['world_size']

    if params['world_size'] > 1:
        dist.init_process_group(backend='nccl', init_method='env://')
        if 'derecho' in str(Path(__file__)):
            local_rank = args.local_rank
        else:
            local_rank = int(os.environ["LOCAL_RANK"])

        args.gpu = local_rank
        world_rank = dist.get_rank()

        params['global_batch_size'] = params.batch_size
        params['batch_size'] = int(params.batch_size//params['world_size'])
    else:
        world_rank = 0
        local_rank = 0
    torch.manual_seed(world_rank)
    torch.cuda.set_device(local_rank)
    torch.backends.cudnn.benchmark = True

    # Set up directory
    if 'SFNO' in config_path:
        expDir = os.path.join(args.panguplasim_model_dir, "results/SFNO", str(run_num))
        ckpt_path = 'training_checkpoints/ckpt.tar'
        best="ckpt_epoch_25.tar" if run_num == "5411" else "best_ckpt.tar"
        best_ckpt_path = 'training_checkpoints/' + best
    else:
        expDir = os.path.join(args.panguplasim_model_dir, "results/PLASIM", str(run_num))
        ckpt_path = 'training_checkpoints/ckpt.tar'
        best_ckpt_path = 'training_checkpoints/best_ckpt.tar'

    try:
        assert os.path.isfile(best_ckpt_path)
    except:
        best_ckpt_path = 'checkpoints/' + best
        ckpt_path = 'checkpoints/ckpt.tar'
        
    params['experiment_dir'] = os.path.abspath(expDir)
    params['checkpoint_path'] = os.path.join(expDir, ckpt_path)
    params['best_checkpoint_path'] = os.path.join(expDir, best_ckpt_path)

    try:
        assert os.path.isfile(params.best_checkpoint_path)
    except:
        raise FileNotFoundError(f'Model checkpoint path {params.best_checkpoint_path} does not exist.')

    # Load the model from the checkpoint
    params['resuming'] = True

    params['local_rank'] = local_rank
    params['enable_amp'] = False

    # Add indicator for precision method and engine
    if params['use_transformer_engine']:
        print("Using Transformer Engine")
    else:
        print("Using PyTorch native")

    if params['enable_fp8']:
        print("with FP8 precision")
    elif params['enable_amp']:
        print("with Automatic Mixed Precision (AMP)")
    else:
        print("with full precision")

    params['log_to_wandb'] = False
    params['log_to_screen'] = (world_rank == 0) and params['log_to_screen']

    # Convert initialization datetimes to cftime objects
    params['init_datetimes'] = [cftime.datetime.strptime(datetime, "%Y-%m-%d %H:%M:%S",
                                                                        has_year_zero = params.has_year_zero,
                                                                        calendar = 'proleptic_gregorian') for \
                                                                            datetime in params.init_datetimes]
    params['init_datetimes'] = [cftime.DatetimeProlepticGregorian(init_datetime.year,
                                                                init_datetime.month,
                                                                init_datetime.day,
                                                                hour = init_datetime.hour,
                                                                has_year_zero = params.has_year_zero) for \
                                                                init_datetime in params.init_datetimes]

    # -1 means: initialize from the last time step of each input netCDF file
    params['init_nc_timestep_offset'] = [-1] * len(params.init_nc_filepaths)
    print("Init .nc file time offset:")
    print(params['init_nc_timestep_offset'])
    
    params_list=[params] # recent versions of Stepper take a list of params as input
    stepper = Stepper(params_list, world_rank, async_save = False)

    stepper.setup_model()
    stepper.predict(obs_function = compute_A_ensemble, obs_args = [params.save_basenames, target_duration, lead_time, var, regions, PATH_REGIONS])
    if params['world_size'] > 1:
        dist.barrier()
    if world_rank == 0:
        combine_A_ensemble(params, regions)
    
    logging.info('DONE ---- rank %d' % world_rank)
    if params['world_size'] > 1:
        dist.barrier()
        # NOTE: cleanup() is deliberately not called here (it caused errors on
        # multi-node torchrun); it is registered via atexit instead.