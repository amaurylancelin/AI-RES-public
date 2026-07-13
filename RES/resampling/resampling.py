"""
resampling.py

Resampling step for the RES algorithm.

Author: Amaury Lancelin
"""

########################################################################################
# IMPORTS
########################################################################################
import numpy as np
import pickle
from anytree import Node
from anytree.search import findall
from scipy.stats import norm
import shutil
import argparse
import json
import xarray as xr

########################################################################################
# ARGUMENTS
########################################################################################

def load_config_from_json(json_path):
    """
    Load configuration from a JSON file.

    Args:
        json_path (str): Path to JSON config file.

    Returns:
        dict: Loaded configuration dictionary.
    """
    with open(json_path, 'r') as f:
        return json.load(f)

parser = argparse.ArgumentParser(description='Run one step of the resampling algorithm and manage the particle working tree.')
parser.add_argument('--k', type=int, required=True, help="The resampling step at which we are; if initial condition (IC) stage, k=0.")
parser.add_argument('--working_tree_path', type=str, required=True, help='Path to the working tree pickle file')
parser.add_argument('--config', type=str, help='Path to a JSON config file to override arguments')

# Default experiment configuration arguments
parser.add_argument('--experiment_name', type=str, default="first_exp", help='Experiment name')
parser.add_argument('--region', type=str, default="France", help='Geographical region of the experiment')
parser.add_argument('--N_particles', type=int, default=10, help='Number of ensemble members')
parser.add_argument('--dtau', type=int, default=5, help='Time between two resampling steps (in days)')
parser.add_argument('--num_steps', type=int, default=6, help='Number of resampling steps')
parser.add_argument('--target_duration', type=int, default=7, help='Duration of the event being sampled')
parser.add_argument('--lower_tail', type=bool, default=False, help='Whether to study the lower tail of the observable A')
parser.add_argument('--EPS_perturb', type=float, default=0.001, help='Initial perturbation value')
parser.add_argument('--create_ICs_script', type=str, default="create_ICs/first_exp.py", help='Script to create initial conditions')
parser.add_argument('--resampling_method', type=str, default="multinomial", help='Resampling method ("multinomial" or "pivotal")')
parser.add_argument('--use_quantile', action='store_true', help='Enable quantile mapping of thetas before resampling')
parser.add_argument('--step_first_resampling', type=int, default=1, help='First step at which resampling occurs')
parser.add_argument('--theta_type', type=str, default="ensemble_mean", help='Type of theta ("ensemble_mean", "ensemble_median", or "log_MGF_{beta}")')
parser.add_argument('--splitting_constant', type=float, default=1.0, help='Splitting constant for cloning rates')
parser.add_argument('--alpha', type=float, default=0.0, help='Alpha parameter controlling exponential decay of weights')
parser.add_argument('--divide_by_parent_weights', type=bool, default=True, help='Divide weights by parent particle weights')
parser.add_argument('--forecast_method', type=str, default="PFS", help='Forecast method ("PFS", "Pangu-Plasim", etc.)')
parser.add_argument('--N_members_fcst', type=int, default=101, help='Number of ensemble members in the forecast step')
parser.add_argument('--perturb_from_past', action='store_true', help='Use past perturbations for initial condition creation')
parser.add_argument('--PATH_CODE', type=str, default="RES/code", help='Code directory path')
parser.add_argument('--PATH_EXP', type=str, default="RES/exp", help='Experiment directory path')
parser.add_argument('--PATH_SCRATCH', type=str, default="RES/scratch", help='Scratch directory path')

args = parser.parse_args()

# If a JSON config file is provided, override arguments with its values
if args.config:
    config = load_config_from_json(args.config)
    for key, value in config.items():
        setattr(args, key, value)

print(vars(args))  # Display parsed arguments for verification

k = args.k
working_tree_path = args.working_tree_path
experiment_name = args.experiment_name
region = args.region
N_particles = int(args.N_particles)
dtau = args.dtau
num_steps = args.num_steps
target_duration = args.target_duration
lower_tail = args.lower_tail
EPS_perturb = args.EPS_perturb
perturb_from_past = args.perturb_from_past
create_ICs_script = args.create_ICs_script
resampling_method = args.resampling_method
use_quantile = args.use_quantile
step_first_resampling = args.step_first_resampling
resampling_last_step = args.resampling_last_step
theta_type = args.theta_type
splitting_constant = args.splitting_constant
alpha = args.alpha
divide_by_parent_weights = args.divide_by_parent_weights
forecast_method = args.forecast_method
N_members_fcst = int(args.N_members_fcst)
PATH_CODE = args.PATH_CODE
PATH_EXP = args.PATH_EXP
PATH_SCRATCH = args.PATH_SCRATCH
PATH_REGIONS = f"{PATH_CODE}/regions.json"


########################################################################################
# FUNCTIONS
########################################################################################

def multinomial_resampling(N_particles, norm_weights_proba):
    """
    Perform multinomial resampling.

    Args:
        N_particles (int): Number of particles.
        norm_weights_proba (np.ndarray): Normalized probabilities (sum to 1).

    Returns:
        np.ndarray: Number of offsprings for each particle.
    """
    return np.random.multinomial(N_particles, norm_weights_proba)

def pivotal(x):
    """
    Pivotal sampling algorithm ([Deville & Tillé, 1998](https://rss.onlinelibrary.wiley.com/doi/abs/10.1111/1467-9876.00122)).
    Redistributes values in the input vector (sum preserved) via random splitting.

    Args:
        x (np.ndarray): Input (float) weights vector.

    Returns:
        np.ndarray: Vector after pivotal redistribution.
    """
    y = np.copy(x)
    i, j, k = 0, 1, 2
    d = y.size
    a = y[i]
    b = y[j]
    while k <= d:
        if k < d:
            if (a < 1e-12 or a > 1 - 1e-12):
                a = y[k]
                i = k
                k += 1
            if (k < d) and (b < 1e-12 or b > 1 - 1e-12):
                b = y[k]
                j = k
                k += 1
        u = np.random.rand()
        add = a + b
        if (add > 1) and (add < 2):
            if u < (1 - b)/(2 - add):
                b = add - 1
                a = 1
            else:
                a = add - 1
                b = 1
        elif (add > 0) and (add <= 1):
            if u < b / add:
                b = add
                a = 0
            else:
                a = add
                b = 0
        y[i] = a
        y[j] = b
        if k == d:
            break
    return y

def pivotal_resampling(N_particles, norm_weights):
    """
    Pivotal resampling. Returns integer number of clones per parent.

    Args:
        N_particles (int): Number of particles.
        norm_weights (np.ndarray): Normalized weights.

    Returns:
        np.ndarray: Number of clones assigned to each parent.
    """
    return np.round(np.floor(norm_weights) + pivotal(norm_weights - np.floor(norm_weights))).astype(int)

def compute_persistence_from_output(path_file, PATH_REGIONS, region, var='tas'):
    """
    Extracts mean daily temperature (or another variable) for a region from a NetCDF output.

    Args:
        path_file (str): Path to output NetCDF file.
        PATH_REGIONS (str): Path to regions JSON file.
        region (str): Named region within the JSON file.
        var (str): Name of variable (default: 'tas').

    Returns:
        float: Regional mean value on the last day, in Celsius (if temperature).
    """
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    ds = xr.open_dataset(path_file, decode_times=time_coder)
    with open(PATH_REGIONS, 'r') as f:
        regions = json.load(f)
    lon_region = regions[region]['lon']
    lat_region = regions[region]['lat']
    ds = ds[var]
    ds_region = ds.sel(lon=lon_region, lat=lat_region, method='nearest')
    ds_region_daily = ds_region.resample(time='1D').mean()
    ds_region_daily_last_day = ds_region_daily.isel(time=-1)
    A = ds_region_daily_last_day.mean(dim=['lon', 'lat']) - 273.15
    return A.values.item()

def load_forecasts(forecast_method, k):
    """
    Load forecast values for the ensemble at step k, using a specified forecast method.

    Args:
        forecast_method (str): Method for forecast generation.
        k (int): Current resampling step.

    Returns:
        np.ndarray or None: Forecast array (usually shape [members, particles]).
    """
    if forecast_method == "PFS":
        forecasts = []
        for i in range(N_particles):
            forecasts.append(np.load(f"{PATH_EXP}/step_{k}/particle_{i}/forecast/PFS_s{k}_p{i}_A_{region}.npy"))
        forecasts = np.array(forecasts).T
        print(f"{forecasts.shape}")
        if lower_tail:
            print("Inverting the sign of the observable to study the lower tail")
            forecasts = -forecasts # invert the sign of the observable to get the lower tail with minimum code changes.
        return forecasts
    elif forecast_method == "Pangu-Plasim":
        forecasts = []
        for i in range(N_particles):
            forecasts.append(np.load(f"{PATH_EXP}/step_{k}/particle_{i}/forecast/PanguPlasimFS_s{k}_p{i}_A_{region}.npy"))
        forecasts = np.array(forecasts).T
        print(f"{forecasts.shape}")
        if lower_tail:
            print("Inverting the sign of the observable to study the lower tail")
            forecasts = -forecasts # invert the sign of the observable to get the lower tail with minimum code changes.
        return forecasts
    elif forecast_method == "Persistence":
        path_outputs = [f"{PATH_EXP}/step_{k}/particle_{i}/output/plasim_out.step_{k}.particle_{i}.nc" for i in range(N_particles)]
        forecasts = []
        for path_output in path_outputs:
            forecasts.append(compute_persistence_from_output(path_output, PATH_REGIONS, region, "tas"))
        forecasts = np.array(forecasts)
        print(f"{forecasts.shape}")
        np.save(f"{PATH_EXP}/step_{k}/Persistence_s{k}_A_{region}.npy", forecasts)
        if lower_tail:
            print("Inverting the sign of the observable to study the lower tail")
            forecasts = -forecasts # invert the sign of the observable to get the lower tail with minimum code changes.
        return forecasts
    else:
        return None

def compute_thetas(forecasts, theta_type, forecast_method):
    """
    Compute the summary statistics (thetas) over forecasts, depending on method and user selection.

    Args:
        forecasts (np.ndarray): Forecast values (members × particles or particles, depends on method).
        theta_type (str): Type of theta to compute.
        forecast_method (str): Type of forecast method.

    Returns:
        np.ndarray: Values of thetas for each particle.
    """
    if forecast_method == "Persistence":
        return forecasts
    if forecast_method == "control":
        return np.zeros(N_particles)
    if forecast_method == "control_random":
        return np.random.randn(N_particles)
    if theta_type == "ensemble_mean":
        return np.mean(forecasts, axis=0)
    elif theta_type == "ensemble_median":
        return np.median(forecasts, axis=0)
    elif "log_MGF" in theta_type:
        beta = float(theta_type.split("_")[2])
        print(f"Using log_MGF with beta={beta}")
        return np.log(np.mean(np.exp(beta * forecasts), axis=0)) / beta
    else:
        raise ValueError(f"Invalid theta_type: {theta_type}")

def quantile_mapping(thetas, V_parents):
    """
    Apply quantile mapping to transform thetas to a standard normal distribution.

    Args:
        thetas (np.ndarray): Thetas before mapping.
        V_parents (np.ndarray): Parent V values for weighted CDF.

    Returns:
        np.ndarray: Quantile-mapped thetas.
    """
    order = np.argsort(thetas).astype(int)
    proba_weights = np.exp(-V_parents) / np.sum(np.exp(-V_parents))
    proba_weights_sorted = proba_weights[order]
    cdfs = (np.cumsum(proba_weights_sorted) - 0.5 * proba_weights_sorted) / np.sum(proba_weights_sorted)
    thetas_prime_sorted = norm.ppf(cdfs)
    thetas_prime = thetas_prime_sorted[np.argsort(order)]
    return thetas_prime

def lead_time(k):
    """
    Compute lead time (remaining time after step k).

    Args:
        k (int): Step index.

    Returns:
        int: Lead time in days.
    """
    return dtau * (num_steps - k)

def V(thetas, splitting_constant, k, alpha):
    """
    Compute V values (log-weights for splitting), possibly including an exponential decay factor.

    Args:
        thetas (np.ndarray): Thetas to convert to V.
        splitting_constant (float): Splitting scaling constant.
        k (int): Current step.
        alpha (float): Decay exponent parameter.

    Returns:
        np.ndarray: V values.
    """
    decay_factor = np.exp(-alpha * lead_time(k))
    print(f"decay_factor in V: {decay_factor}")
    return splitting_constant * decay_factor * thetas

def get_V_and_norm_constant_parents(k, working_tree):
    """
    Get parent V-values and their normalizing constant from the working tree.

    Args:
        k (int): Current resampling step.
        working_tree (anytree.Node): Root of particle working tree.

    Returns:
        tuple:
            V_parents (np.ndarray): Parent V values for all particles.
            norm_constant (float): Shared normalization constant.
    """
    V_parents = []
    norm_constant_parents = []
    for i in range(N_particles):
        search_name = f"step_{k}_particle_{i}"
        node = findall(working_tree, filter_=lambda node: node.name == search_name)[0]
        V_parents.append(node.parent.V)
        norm_constant_parents.append(node.parent.norm_constant)
    assert np.all(np.array(norm_constant_parents) == norm_constant_parents[0])
    return np.array(V_parents), norm_constant_parents[0]

def compute_weights(Vs, norm_constant_parent, V_parents, divide_by_parent_weights):
    """
    Compute unnormalized importance weights for each particle.

    Args:
        Vs (np.ndarray): Current V values.
        norm_constant_parent (float): Parent normalization constant.
        V_parents (np.ndarray): V values of parents.
        divide_by_parent_weights (bool): Whether to divide by parent weights.

    Returns:
        np.ndarray: Unnormalized weights.
    """
    if divide_by_parent_weights:
        return np.exp(Vs - V_parents) * norm_constant_parent
    else:
        return np.exp(Vs)

def normalize_weights(weights):
    """
    Normalize weights by dividing by their mean.

    Args:
        weights (np.ndarray): Raw weights.

    Returns:
        tuple: (normalized weights, normalization constant)
    """
    return weights / np.mean(weights), np.mean(weights)

def load_working_tree(working_tree_path):
    """
    Load the particle working tree from a pickle file.

    Args:
        working_tree_path (str): Path to the pickle file.

    Returns:
        anytree.Node: Root node of the working tree.
    """
    with open(working_tree_path, 'rb') as f:
        return pickle.load(f)

def copy_restart_file_after_resampling(children_i, parent_i, k, PATH_EXP):
    """
    Copy a restart file from a parent to a child after resampling.

    Args:
        children_i (int): Index of the child particle.
        parent_i (int): Index of the parent particle.
        k (int): Current step.
        PATH_EXP (str): Experiment directory path.
    """
    restart_file_parent = f"{PATH_EXP}/step_{k}/particle_{parent_i}/restart/restart_end"
    restart_file_children = f"{PATH_EXP}/step_{k+1}/particle_{children_i}/restart/restart_start"
    if restart_file_parent != restart_file_children:
        shutil.copy(restart_file_parent, restart_file_children)
    else:
        print(f"Restart file {restart_file_parent} is the same as {restart_file_children}")

def save_working_tree(working_tree, PATH_EXP):
    """
    Save the current working tree as a pickle file.

    Args:
        working_tree (anytree.Node): The working tree to save.
        PATH_EXP (str): Experiment directory path.
    """
    with open(PATH_EXP + "/working_tree.pkl", "wb") as f:
        pickle.dump(working_tree, f)

def cloning_and_updating_working_tree(k, N_particles, norm_weights, Vs, norm_constant, N_clones_, working_tree):
    """
    Clone/branch particles according to assigned numbers of clones and update the working tree.
    Copies corresponding restart files.

    Args:
        k (int): Current step.
        N_particles (int): Number of particles.
        norm_weights (np.ndarray): Normalized weights.
        Vs (np.ndarray): V values.
        norm_constant (float): Normalization constant.
        N_clones_ (np.ndarray): Number of clones per parent.
        working_tree (anytree.Node): Root of working tree.

    Returns:
        anytree.Node: Updated working tree.
    """
    children_i = 0
    for parent_i in range(N_particles):
        search_name = f"step_{k}_particle_{parent_i}"
        parent = findall(working_tree, filter_=lambda node: node.name == search_name)[0]
        parent.norm_weight = norm_weights[parent_i]
        parent.V = Vs[parent_i]
        parent.norm_constant = norm_constant
        for _ in range(N_clones_[parent_i]):
            Node(f"step_{k+1}_particle_{children_i}", parent=parent, norm_weight=None, V=None, norm_constant=None)
            copy_restart_file_after_resampling(children_i, parent_i, k, PATH_EXP)
            children_i += 1
    assert children_i == N_particles
    save_working_tree(working_tree, PATH_EXP)
    return working_tree


########################################################################################
# MAIN
########################################################################################
if __name__ == "__main__":
    """
    Main execution logic for the resampling step.
    Orchestrates forecast evaluation, weight computation, cloning, and file outputs.
    """
    print(f"Resampling step {k}")
    working_tree = load_working_tree(working_tree_path)
    V_parents, norm_constant_parent = get_V_and_norm_constant_parents(k, working_tree)

    if k < step_first_resampling:
        if k == 0:
            assert np.all(np.array(V_parents) == 0.)
        print(f"Not resampling at step {k}: Setting N_clones_ to 1 (control forecast method).")
        forecast_method = "control"
    elif k == num_steps and resampling_last_step == False:
        print(f"Not resampling at step {k}: Setting N_clones_ to 1 (control forecast method).")
        forecast_method = "control"

    if forecast_method == "control":
        thetas = np.zeros(N_particles)
        thetas_prime = np.zeros(N_particles)
        Vs = np.zeros(N_particles)
        weights = np.ones(N_particles)
        norm_weights = np.ones(N_particles)
        norm_constant = 1.
        N_clones_ = np.ones(N_particles).astype(int)
    else:
        print("Loading forecasts")
        A_ = load_forecasts(forecast_method, k)
        print("Computing thetas")
        thetas = compute_thetas(A_, theta_type, forecast_method)
        if use_quantile:
            print("Using quantile mapping")
            thetas_prime = quantile_mapping(thetas, V_parents)
        else:
            print("Not using quantile mapping, using z-score rescaling instead.")
            mean_thetas = np.mean(thetas)
            std_thetas = np.std(thetas)
            thetas_prime = (thetas - mean_thetas) / std_thetas

        print(f"min(thetas_prime): {np.min(thetas_prime)}")
        print(f"max(thetas_prime): {np.max(thetas_prime)}")
        print("Computing Vs")
        Vs = V(thetas_prime, splitting_constant, k, alpha)
        print("Computing weights")
        weights = compute_weights(Vs, norm_constant_parent, V_parents, divide_by_parent_weights)
        norm_weights, norm_constant = normalize_weights(weights)

        print("Sampling numbers of clones")
        if resampling_method == "multinomial":
            N_clones_ = multinomial_resampling(N_particles, norm_weights / N_particles)
        elif resampling_method == "pivotal":
            N_clones_ = pivotal_resampling(N_particles, norm_weights)

    print("Cloning and updating working tree")
    working_tree = cloning_and_updating_working_tree(k, N_particles, norm_weights, Vs, norm_constant, N_clones_, working_tree)

    # Save computation products for reproducibility/tracking
    np.save(PATH_EXP + f"/resampling/thetas_step_{k}.npy", thetas)
    np.save(PATH_EXP + f"/resampling/thetas_prime_step_{k}.npy", thetas_prime)
    np.save(PATH_EXP + f"/resampling/Vs_step_{k}.npy", Vs)
    np.save(PATH_EXP + f"/resampling/norm_weights_step_{k}.npy", norm_weights)
    np.save(PATH_EXP + f"/resampling/norm_constant_step_{k}.npy", norm_constant)
    np.save(PATH_EXP + f"/resampling/N_clones_step_{k}.npy", N_clones_)

    print(f"norm_weights: {norm_weights}")
    print(f"N_particles: {N_particles}")
    print(f"N_clones_: {N_clones_}")