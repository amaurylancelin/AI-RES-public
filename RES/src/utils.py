"""
utils.py

Author: Amaury Lancelin

Utilities for RES (Rare Event Simulation) analysis and plotting.

This module provides helper functions for working with the RES tree structure,
probability estimation, variance computations, climatology-based anomalies,
trajectory extraction, parallel helpers, and plotting-oriented utilities.

Dependencies:
    - xarray
    - numpy
    - matplotlib (pyplot)
    - seaborn
    - pandas
    - pickle
    - anytree
    - tqdm
    - json
    - sys
    - os
    - cftime
    - warnings
    - functools.partial
    - multiprocessing.Pool
    - itertools
    - scipy.ndimage

Configuration:
    - Uses plotting parameters and color settings from src.plot_config
"""

import xarray as xr
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
import pandas as pd
import xarray as xr
import pickle
from anytree import RenderTree, Node, findall
from tqdm import trange, tqdm
import json
import sys
import os
import matplotlib.pyplot as plt
import cftime
import warnings
from functools import partial
from multiprocessing import Pool
from anytree import util, LevelOrderGroupIter
from itertools import combinations
from scipy.ndimage import uniform_filter1d

# Make the RES package importable regardless of the current working directory
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.plot_config import params, contourLevels, colormap, savefig_format
plt.rcParams.update(params)

# ==== RES / Probability (Proba) Related Utilities ====

def get_parents(k, working_tree):
    """
    Retrieve the parent indices for all nodes at step k in the RES working_tree.

    Args:
        k (int): Step index to extract parents for.
        working_tree (Node): Root node of the RES tree.

    Returns:
        np.ndarray: Array of parent indices at step k.
    """
    search_name = f"step_{k}"
    nodes = findall(working_tree, filter_=lambda node: search_name in node.name)
    parent_indices = [int(node.parent.name.split("_")[-1]) for node in nodes]
    return np.array(parent_indices)

def get_product_of_weights(children_index, K, working_tree, verbose=False, double_check_comput=False):
    """
    Calculate the product of weights from a specified node to the root of the RES tree.

    Args:
        children_index (int): Child node index to start from at step K.
        K (int): Step number.
        working_tree (Node): RES tree root node.
        verbose (bool, optional): Enable verbose printing.
        double_check_comput (bool, optional): Verify computation by recomputation.

    Returns:
        float or (float, float): Product of weights; if double_check_comput, also returns check value.
    """
    search_name = f"step_{K}_particle_{children_index}"
    if findall(working_tree, filter_=lambda node: search_name in node.name) == []:
        print(f"No node found for {search_name}")
    node = findall(working_tree, filter_=lambda node: search_name in node.name)[0]
    if verbose:
        print(node)
    parent = node.parent
    if verbose:
        print(f"parent: {parent.name}")
    parent_index = int(parent.name.split("_")[-1])
    if verbose:
        print(f"parent_index: {parent_index}")
    prod_1 = np.exp(parent.V) / parent.norm_constant

    if double_check_comput:
        prod_2 = 1
        while "step_0" not in parent.name:
            if verbose:
                print("parent", parent.name, "norm_weight", parent.norm_weight)
            prod *= parent.norm_weight
            parent = parent.parent
        prod_2 *= parent.norm_weight  # step 0
        if verbose:
            print("parent", parent.name, "norm_weight", parent.norm_weight)
        assert np.abs(prod_1-prod_2) < 1e-6
        return prod_1, prod_2

    return prod_1

def bootstrap_estimate(A_control, size_sample=100, n_bootstrap=2000):
    """
    Estimate the mean, standard deviation, maximum, and minimum of a control array via bootstrap.

    Args:
        A_control (array-like): Source array for bootstrap sampling.
        size_sample (int): Sample size per bootstrap.
        n_bootstrap (int): Number of bootstrap samples.

    Returns:
        tuple: (mean, std, max, min) of bootstrap sample means.
    """
    A_boot = np.random.choice(A_control, size=(n_bootstrap, size_sample), replace=True)
    A_boot_mean = A_boot.mean()
    A_boot_std = np.mean(A_boot.std(axis=1))
    A_boot_max = np.mean(np.max(A_boot, axis=1))
    A_boot_min = np.mean(np.min(A_boot, axis=1))
    return A_boot_mean, A_boot_std, A_boot_max, A_boot_min

def estimate_proba_RES(A, working_tree, K, quantile, prod_weights=None):
    """
    Estimate the probability of A exceeding a quantile using weighted RES leaf nodes.

    Args:
        A (array-like): Observable or score array.
        working_tree (Node): Root node of RES tree.
        K (int): Number of RES steps.
        quantile (float): Quantile threshold to estimate exceedance for.
        prod_weights (array-like, optional): Pre-computed product of weights.

    Returns:
        float: Estimated probability P(A >= quantile).
    """
    if prod_weights is None:
        prod_weights = np.array([
            get_product_of_weights(children_index=i, K=K, working_tree=working_tree, verbose=False)
            for i in range(len(A))
        ])
    estimate = np.mean((1/prod_weights) * (A >= quantile))
    return estimate

def get_leaves_from_ancestor(working_tree, ancestor_index, parent_step, children_step):
    """
    Retrieve leaf nodes and indices descended from a specified ancestor in the RES tree.

    Args:
        working_tree (Node): Root node of the RES tree.
        ancestor_index (int): Index of the ancestor node.
        parent_step (int): Step of the ancestor node.
        children_step (int): Step of the descendant leaf nodes.

    Returns:
        tuple:
            - np.ndarray: Indices of leaf nodes.
            - np.ndarray: Parent V values for each leaf.
            - list: Parent normalization constants for each leaf.
    """
    ancestor_name = f"step_{parent_step}_particle_{ancestor_index}"
    ancestor_node = findall(working_tree, filter_=lambda node: ancestor_name in node.name)[0]
    leaves = [node for node in ancestor_node.descendants if f"step_{children_step}" in node.name]
    leaves_index = [int(node.name.split("_")[-1]) for node in leaves]
    V_parent = [node.parent.V for node in leaves]
    norm_constant_parent = [node.parent.norm_constant for node in leaves]
    if len(norm_constant_parent) > 0:
        assert np.all(np.array(norm_constant_parent) == norm_constant_parent[0]), \
            "All norm_constant_parent values are not the same"
    return np.array(leaves_index), np.array(V_parent), norm_constant_parent

def compute_variance_RES(A, quantile, working_tree, K, p_RES=None, pessimistic=True, return_p_RES=False):
    """
    Compute the variance of the RES probability estimator for a given quantile.

    Args:
        A (array-like): Array of particle values or observables.
        quantile (float): Threshold quantile for exceedance estimation.
        working_tree (Node): RES tree root node.
        K (int): Number of steps in RES.
        p_RES (float, optional): Pre-computed probability for variance computation.
        pessimistic (bool): Use the strictest ancestor set for variance calculation.
        return_p_RES (bool): If True, also return estimated probability.

    Returns:
        float or tuple: Variance of the estimator, with p_RES if return_p_RES is True.
    """
    if p_RES is None:
        p_RES = estimate_proba_RES(A, working_tree, K, quantile)
    N_particles = len(A)
    leaves_from_ancestor = []
    if pessimistic:
        for i in range(N_particles):
            leaves_from_ancestor.append(get_leaves_from_ancestor(
                working_tree, ancestor_index=i, parent_step=0, children_step=K))
    else:
        for i in range(N_particles):
            leaves_from_ancestor.append(get_leaves_from_ancestor(
                working_tree, ancestor_index=i, parent_step=K-1, children_step=K))

    outer_sum = 0
    for i in range(N_particles):
        indices = np.array(leaves_from_ancestor[i][0])
        if len(indices) > 0:
            V_parents = leaves_from_ancestor[i][1]
            norm_constant_parent = leaves_from_ancestor[i][2]
            condition = (A[indices] >= quantile)
            inner_sum = np.sum(norm_constant_parent * condition / np.exp(V_parents))
            term = (inner_sum - p_RES) ** 2
            outer_sum += term
    if return_p_RES:
        return p_RES, outer_sum / (N_particles ** 2)
    else:
        return outer_sum / (N_particles ** 2)

def compute_adjusted_number_particles(
    num_particles, cost_PlaSim, cost_emulator,
    length_simulation_RES, target_duration, num_resampling_steps,
    resampling_time=5, n_members_fcst=100):
    """
    Compute the number of non-RES simulation particles equivalent (in computational cost)
    to a given RES simulation with emulator.

    Args:
        num_particles (int): Number of RES particles.
        cost_PlaSim (float): Cost per day for PlaSim model.
        cost_emulator (float): Cost per day for the emulator model.
        length_simulation_RES (int): Length of the (full) PlaSim simulation used in RES (in days).
        target_duration (int): Simulation time per emulator member (in days).
        num_resampling_steps (int): Number of resampling steps.
        resampling_time (int): Time between resampling (in days).
        n_members_fcst (int): Number of ensemble members.

    Returns:
        float: Equivalent (traditional) number of particles matching RES computation cost.
    """
    num_days_emulator = np.sum([target_duration + resampling_time * step for step in range(num_resampling_steps)])
    print(f"The number of simulated days with a single emulator is {num_days_emulator}.")
    num_days_emulator *= n_members_fcst * num_particles
    print(f"The total number of days in total with the emulator is {num_days_emulator:.2e}.")
    cost_AI_RES = (cost_emulator * num_days_emulator) + (cost_PlaSim * length_simulation_RES * num_particles)
    ajusted_num_particles = cost_AI_RES / (cost_PlaSim * length_simulation_RES)
    print("The adjusted number of particles is", ajusted_num_particles)
    return ajusted_num_particles

def compute_mrcad(leaf_1, leaf_2, step, working_tree):
    """
    Compute the Most Recent Common Ancestor Distance (MRCAD) between two leaf nodes.

    The MRCAD is defined as the number of steps separating the current step from the
    most recent ancestor shared by both leaves. If the ancestor is the root, returns step.

    Args:
        leaf_1 (anytree.Node): First leaf node.
        leaf_2 (anytree.Node): Second leaf node.
        step (int): Simulation or resampling step index.
        working_tree (Node): Root of the RES tree.

    Returns:
        int: Distance to most recent common ancestor.
    """
    if util.commonancestors(leaf_1, leaf_2)[-1].name == "root":
        mrcad = step
    else:
        mrcad = step - int(util.commonancestors(leaf_1, leaf_2)[-1].name.split("_")[1])
    return mrcad

def compute_average_mrcad(step, working_tree, A=None, threshold=None, normalize=False, clip_value=None):
    """
    Compute average MRCAD for all (or a subset) of leaf pairs at a given tree step.

    Optionally filters leaves by a threshold on values in A, and can normalize and/or clip output.

    Args:
        step (int): Step/index for which to compute the average MRCAD.
        working_tree (Node): Root of the RES tree.
        A (array-like, optional): Optional array of observable/score values to apply threshold filter.
        threshold (float, optional): If set, only pairs with A values above threshold are included.
        normalize (bool): Normalize result by maximal possible distance.
        clip_value (float, optional): Maximum MRCAD allowed; values clipped to this.

    Returns:
        float: Average or normalized average MRCAD.
    """
    leaves_by_steps = [[node for node in children] for children in LevelOrderGroupIter(working_tree)]
    max_depth = len(leaves_by_steps) - 1
    leaves_at_step = leaves_by_steps[step + 1]
    # correct bug on 27/11/2025
    # sort leaves_at_step based on the value of int(node.split("_")[-1])
    leaves_at_step = sorted(leaves_at_step, key=lambda x: int(x.name.split("_")[-1]))
    N_leaves = len(leaves_at_step)
    if step == max_depth - 1 and A is not None and threshold is not None:
        print(f"threshold={threshold}")
        for node, A_node in zip(leaves_at_step, A):
            node.A = A_node
        average_mrcad = 0
        count = 0
        for node1, node2 in combinations(leaves_at_step, 2):
            if node1 != node2 and node1.A > threshold and node2.A > threshold:
                mrcad = compute_mrcad(node1, node2, step, working_tree)
                if clip_value is not None:
                    mrcad = np.clip(mrcad, 0, clip_value)
                average_mrcad += mrcad
                count += 1
        if count == 0:
            print("Warning: No valid pairs found for the given threshold")
            return np.nan
        average_mrcad /= count
        if normalize:
            normalized_average_mrcad = (average_mrcad - 1) / ((step) - 1)
            return normalized_average_mrcad
        else:
            return average_mrcad
    else:
        average_mrcad = 0
        count = 0
        for node1, node2 in combinations(leaves_at_step, 2):
            if node1 != node2:
                average_mrcad += compute_mrcad(node1, node2, step, working_tree)
                count += 1
        average_mrcad /= count
        if normalize:
            normalized_average_mrcad = (average_mrcad - 1) / ((step) - 1)
            return normalized_average_mrcad
        else:
            return average_mrcad

def check_paths(paths):
    """
    Check existence of a list of system paths, printing warnings for missing paths.

    Args:
        paths (list): List of file or directory paths.

    Returns:
        list: Subset of paths that exist.
    """
    for path in paths:
        if not os.path.exists(path):
            print(f"Path {path} does not exist")
    return [path for path in paths if os.path.exists(path)]

def process_particle(path_output, region, target_duration, path_regions, daymean=True, first_days=False, lower_tail=False):
    """
    Extract a time and spatial averaged observable A for a specific region from a netCDF output file.

    Args:
        path_output (str): Path to the netCDF output file.
        region (str): Region name (must match key in regions definition JSON).
        target_duration (int): Number of days to average over.
        path_regions (str): Path to the JSON file that defines regions.
        daymean (bool, optional): Compute daily means (default True).
        first_days (bool, optional): If True, return the mean over the first target_duration days.
            If False, return the maximal rolling mean window over target_duration.

    Returns:
        tuple: (average value over period, time indices).
    """
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    ds = xr.open_dataset(path_output, decode_times=time_coder)
    with open(path_regions, 'r') as f:
        regions = json.load(f)
    lon_region = regions[region]['lon']
    lat_region = regions[region]['lat']
    ds_region = ds.sel(lon=lon_region, lat=lat_region, method='nearest').tas.mean(dim=['lon', 'lat'])
    ds_region = ds_region.resample(time='D').mean()
    # if lower_tail:
    #     ds_region = -ds_region # invert the sign of the observable to get the lower tail with minimum code changes.
    if not first_days:
        rolling = ds_region.rolling(time=target_duration, center=False).mean()
        max_idx = rolling.argmax(dim='time').item()
        start_idx = max(0, max_idx - target_duration + 1)
        ds_region_max = ds_region.isel(time=slice(start_idx, start_idx + target_duration))
        return (ds_region_max.mean(dim='time').values.item(), ds_region_max.time.values)
    else:
        ds_region = ds_region.isel(time=slice(0, target_duration))
        return (ds_region.mean(dim='time').values.item(), ds_region.time.values)

def compute_anomaly(da, var_name, path_clim):
    """
    Compute anomaly with respect to daily climatology for given data array.

    Args:
        da (xr.DataArray): Data to compute anomalies for; must have time dimension.
        var_name (str): Variable name (e.g., 'tas', 'zg').
        path_clim (str): Path to climatology netCDF.
    
    Returns:
        xr.DataArray: Anomaly data array with the same dims as input.
    """
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    da = da.assign_coords(dayofyear=da.time.dt.dayofyear)
    da_clim = xr.open_dataset(path_clim, decode_times=time_coder)
    if var_name == 'zg':
        da_clim = da_clim.sel(plev=50000)
        da_clim = da_clim[var_name]
    else:
        da_clim = da_clim[var_name]
    da_clim = da_clim.assign_coords(lon=((da_clim.lon + 180) % 360) - 180).sortby('lon')
    da_clim = da_clim.assign_coords(time=da_clim['time'].dt.dayofyear).rename({"time": "dayofyear"})
    da_clim = da_clim.sel(dayofyear=da.dayofyear).assign_coords(lat=da.lat)
    da = da - da_clim
    da = da.drop_vars('dayofyear')
    return da

def process_to_plot_trajectories(
    path_output, region, PATH_REGIONS, joined_traj=False,
    compute_anom=False, path_clim=None, var_name='tas'):
    """
    Process a netCDF output to extract ready-to-plot regional mean trajectory (optionally anomaly).

    Args:
        path_output (str): Path to model output netCDF.
        region (str): Region label used in PATH_REGIONS.
        PATH_REGIONS (str): Path to JSON regions definition.
        joined_traj (bool, optional): Unused.
        compute_anom (bool, optional): If True, plot anomaly using given climatology.
        path_clim (str, optional): Climatology data path.
        var_name (str): Variable to plot, e.g., 'tas' or 'zg'.

    Returns:
        tuple: (array of values, array of day-of-year or time)
    """
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    ds = xr.open_dataset(path_output, decode_times=time_coder)
    if var_name == 'zg':
        ds = ds.rename({"lev": "plev"})
        ds = ds.assign(plev=ds.plev * 100)
        ds = ds[var_name]
        ds = ds.sel(plev=50000)
    else:
        ds = ds[var_name]
    if compute_anom:
        ds = ds.assign_coords(lon=((ds.lon + 180) % 360) - 180).sortby('lon')
        ds = compute_anomaly(ds, var_name, path_clim)
    with open(PATH_REGIONS, 'r') as f:
        regions = json.load(f)
    lon_region = regions[region]['lon']
    lat_region = regions[region]['lat']
    ds_region = ds.sel(lon=lon_region, lat=lat_region, method='nearest').mean(dim=['lon', 'lat'])
    ds_region = ds_region.resample(time='D').mean()
    date_start = ds_region.time.values[0]
    date_end = ds_region.time.values[-1]
    dayofyear_start = ds_region.time.dt.dayofyear.values[0]
    dayofyear_end = ds_region.time.dt.dayofyear.values[-1]
    if var_name == 'tas':
        data_to_plot = ds_region.values - 273.15 * (1 - int(compute_anom))
    elif var_name == 'zg':
        data_to_plot = ds_region.values
    date_range = np.linspace(dayofyear_start, dayofyear_end, len(data_to_plot))
    return data_to_plot, date_range

def smooth_preserve_max(y, window_size=4, preserve_max=True):
    """
    Smooth a 1D array using a uniform filter, optionally preserving its maximum value.

    Args:
        y (np.ndarray): Array to be smoothed.
        window_size (int): Window size for smoothing.
        preserve_max (bool): If True, set the max of y_smooth to original max value.

    Returns:
        np.ndarray: Smoothed array.
    """
    y_smooth = uniform_filter1d(y, size=window_size, mode='nearest')
    if preserve_max:
        max_idx = np.argmax(y)
        y_smooth[max_idx] = y[max_idx]
    return y_smooth

# ==== Parallelization Utilities ====

import multiprocessing.pool as mpp

def istarmap(self, func, iterable, chunksize=1):
    """
    Equivalent of Pool.imap but for starmap (multiple arguments).
    Patched into multiprocessing.pool.Pool.

    Args:
        func (callable): Function to map.
        iterable (iterable): Iterable of argument tuples.
        chunksize (int): Chunk size for multiprocessing.

    Returns:
        generator: Yields function results.
    """
    self._check_running()
    if chunksize < 1:
        raise ValueError(
            "Chunksize must be 1+, not {0:n}".format(
                chunksize))
    task_batches = mpp.Pool._get_tasks(func, iterable, chunksize)
    result = mpp.IMapIterator(self)
    self._taskqueue.put(
        (
            self._guarded_task_generation(result._job,
                                          mpp.starmapstar,
                                          task_batches),
            result._set_length
        ))
    return (item for chunk in result for item in chunk)

mpp.Pool.istarmap = istarmap

def compute_in_parallel(args, func, pool):
    """
    Parallel computation and progress-bar enabled mapping of a function over argument tuples.

    Args:
        args (iterable): Iterable of argument tuples for starmap.
        func (callable): Function to apply.
        pool (multiprocessing.Pool): Pool object.

    Returns:
        list: List of results.
    """
    out = list(tqdm(pool.istarmap(func, args), total=len(args)))
    return out