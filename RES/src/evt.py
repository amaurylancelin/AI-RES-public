"""
evt.py

Statistical utilities for extreme value analysis and return period computations.

This module provides helper functions for fitting parametric distributions to data,
estimating return levels/periods, obtaining empirical probability density functions,
and quantifying uncertainty in return period estimates via bootstrapping or Monte Carlo.

Functions
---------
- fit_model: Fit a scipy.stats distribution to data with parameter bounds.
- get_return_levels: Compute return levels for a distribution at given return periods.
- draw_sample: Draw a random bootstrap sample from data.
- load_return_period_bnds: Compute or load (from file) return period bounds (bootstrap/MC).
- compute_return_period_bnds: Bootstrap bounds for return period curves.
- compute_MC_return_period_bnds: Monte Carlo bounds using random train/test splits.
- get_empirical_pdf: Compute the empirical probability density function of data.
- get_empirical_return_period: Compute empirical return periods for sorted data.
- compute_MC_return_value: Monte Carlo distribution of fitted return value curves.
- get_target_return_value: Find/interpolate empirical value at a specified return period.

Author: Amaury Lancelin
"""

import scipy.stats
import numpy as np
import pickle
from tqdm import tqdm
import os.path

rng = np.random.default_rng()


def fit_model(data, model_class, bounds):
    """
    Fit a scipy.stats continuous random variable to data.

    Parameters
    ----------
    data : array-like
        Input data to fit.
    model_class : subclass of scipy.stats.rv_continuous
        The distribution to fit (e.g., scipy.stats.genextreme).
    bounds : dict
        Dictionary with keys corresponding to parameter names (e.g., 'c', 'loc', 'scale'),
        and values specifying allowed bounds for each parameter.

    Returns
    -------
    rv : scipy.stats.rv_continuous instance
        The fitted random variable object.
    """
    params = scipy.stats.fit(dist=model_class, data=data, bounds=bounds).params
    rv = model_class(*params)
    return rv


def get_return_levels(rv, return_periods=np.logspace(0.01, 5)):
    """
    Compute return levels for a distribution at given return periods.

    Parameters
    ----------
    rv : scipy.stats.rv_continuous instance
        The fitted random variable.
    return_periods : array-like, optional
        Array of return periods (default: np.logspace(0.01, 5))

    Returns
    -------
    return_levels : ndarray
        Return levels (inverse survival function) at specified return periods.
    return_periods : ndarray
        The return periods corresponding to the computed levels.
    """
    return rv.isf(1 / return_periods), return_periods


def draw_sample(data, n=None):
    """
    Draw a random sample (with replacement) from data (bootstrap sample).

    Parameters
    ----------
    data : array-like
        Input data.
    n : int, optional
        Number of elements in the sample (default: len(data)).

    Returns
    -------
    sample : ndarray
        Bootstrap sample.
    """
    if n is None:
        n = len(data)
    return rng.choice(data, size=n, replace=True)


def load_return_period_bnds(data, model_class, save_fp, bounds, n_samples=1000, alpha=0.05, MC=False, **kwargs):
    """
    Load or compute return period (curve) uncertainty bounds, with option of bootstrap or MC.

    Results are loaded from `save_fp` if available, otherwise computed and saved.

    Parameters
    ----------
    data : array-like
        Input data.
    model_class : subclass of scipy.stats.rv_continuous
        Distribution to fit.
    save_fp : str
        File path to save/load bounds.
    bounds : dict
        Parameter bounds for fitting.
    n_samples : int, optional
        Number of bootstrap samples (if MC=False; default=1000).
    alpha : float, optional
        Confidence level for bounds (default=0.05 gives 95% CI).
    MC : bool, optional
        Use Monte Carlo sampling if True, bootstrapping otherwise.
    **kwargs
        Extra arguments passed to compute_MC_return_period_bnds.

    Returns
    -------
    (mean, median, lb, ub) if MC is True, else (lb, ub).
    """
    if os.path.isfile(save_fp):
        with open(save_fp, "rb") as file:
            loaded = pickle.load(file)
        lb = loaded["lb"]
        ub = loaded["ub"]
        if MC:
            mean = loaded.get("mean", None)
            median = loaded.get("median", None)
    else:
        if not MC:
            lb, ub = compute_return_period_bnds(
                data, model_class=model_class, n_samples=n_samples, alpha=alpha, bounds=bounds)
            with open(save_fp, "wb") as file:
                pickle.dump({"lb": lb, "ub": ub}, file)
        else:
            mean, median, lb, ub = compute_MC_return_period_bnds(
                data, model_class=model_class, bounds=bounds, alpha=alpha, **kwargs)
            with open(save_fp, "wb") as file:
                pickle.dump({"mean": mean, "median": median, "lb": lb, "ub": ub}, file)
    if MC:
        return mean, median, lb, ub
    else:
        return lb, ub


def compute_return_period_bnds(data, model_class, bounds, n_samples=1000, alpha=0.05):
    """
    Compute uncertainty bounds for return period curves via bootstrap.

    Parameters
    ----------
    data : array-like
        Data to sample.
    model_class : subclass of scipy.stats.rv_continuous
        Distribution to fit.
    bounds : dict
        Distribution parameter bounds.
    n_samples : int, optional
        Number of bootstrap samples.
    alpha : float, optional
        Significance level for the bounds (default=0.05; 95% CI).

    Returns
    -------
    lb : ndarray
        Lower CI bound of return level curve.
    ub : ndarray
        Upper CI bound of return level curve.
    """
    return_levels_samples = []
    for _ in tqdm(range(n_samples)):        
        if model_class == scipy.stats.norm:
            model = scipy.stats.norm(loc=data.mean(), scale=data.std())
        model = fit_model(draw_sample(data), model_class=model_class, bounds=bounds)
        return_levels_samples.append(get_return_levels(model)[0])
    return_levels_samples = np.stack(return_levels_samples, axis=0)
    lb, ub = np.quantile(return_levels_samples, axis=0, q=[alpha / 2, 1 - alpha / 2])
    return lb, ub


def compute_MC_return_period_bnds(full_data, model_class, bounds, alpha=0.05, n_train=80, n_mc=10):
    """
    Compute Monte Carlo uncertainty bounds for return period curves.

    For each MC iteration, fit on a random sample of size n_train.

    Parameters
    ----------
    full_data : array-like
        All available data.
    model_class : subclass of scipy.stats.rv_continuous
        Distribution to fit.
    bounds : dict
        Distribution parameter bounds.
    alpha : float, optional
        Confidence bound level.
    n_train : int, optional
        Number of samples to use for fitting in each MC run (default: 80).
    n_mc : int, optional
        Number of MC runs (default: 10).

    Returns
    -------
    mean : ndarray
        Mean return level curve across MC samples.
    median : ndarray
        Median return level curve.
    lb : ndarray
        Lower CI bound.
    ub : ndarray
        Upper CI bound.
    """
    return_levels_samples = []
    for _ in tqdm(range(n_mc)):
        train_data = draw_sample(full_data, n_train)
        model = fit_model(train_data, model_class=model_class, bounds=bounds)
        return_levels_samples.append(get_return_levels(model)[0])
    return_levels_samples = np.stack(return_levels_samples, axis=0)
    lb, ub = np.quantile(return_levels_samples, axis=0, q=[alpha / 2, 1 - alpha / 2])
    return np.mean(return_levels_samples, axis=0), np.median(return_levels_samples, axis=0), lb, ub


def get_empirical_pdf(data, bin_edges=None):
    """
    Estimate the empirical probability density function (normalized histogram).

    Parameters
    ----------
    data : array-like
        The data to histogram.
    bin_edges : array-like, optional
        Bin edges for the histogram. If None, uses square-root rule.

    Returns
    -------
    pdf_empirical : ndarray
        Normalized histogram values (empirical PDF).
    bin_edges : ndarray
        Bin edges used.
    """
    if bin_edges is None:
        print(f"Number of bins not specified. Using square root rule. {np.sqrt(len(data)).astype(int)}")
        bin_edges = np.linspace(np.floor(data.min()), np.ceil(data.max()), np.sqrt(len(data)).astype(int))
    counts, _ = np.histogram(data, bins=bin_edges)
    bin_width = bin_edges[1:] - bin_edges[:-1]
    pdf_empirical = counts / (counts * bin_width).sum()
    return pdf_empirical, bin_edges


def get_empirical_return_period(X, convention="1/N+1"):
    """
    Compute empirical return periods for sorted data.

    Parameters
    ----------
    X : array-like
        Data values.
    convention : str, optional
        Formula for empirical CDF ('1/N+1' or '1/N').

    Returns
    -------
    tr_empirical : ndarray
        Empirical return period values.
    Xr_empirical : ndarray
        Sorted data values for use with the empirical return period.
    """
    Xr_empirical = np.sort(X)
    n = len(X)
    m = np.arange(1, n + 1)
    if convention == "1/N+1":
        cdf_empirical = m / (n + 1)
    elif convention == "1/N":
        cdf_empirical = m / n
    else:
        raise ValueError(f"Convention {convention} not supported")
    tr_empirical = 1 / (1 - cdf_empirical)
    return tr_empirical, Xr_empirical


def compute_MC_return_value(full_data, model_class, bounds, n_train=80, n_mc=10, return_periods=100):
    """
    Monte Carlo ensemble of return value curves for a target return period.

    Parameters
    ----------
    full_data : array-like
        Input data.
    model_class : subclass of scipy.stats.rv_continuous
        Distribution to fit.
    bounds : dict
        Parameter bounds.
    n_train : int, optional
        Number of training samples per MC split.
    n_mc : int, optional
        Number of MC runs.
    return_periods : array-like or int, optional
        Return periods at which to evaluate the curve (default: 100).

    Returns
    -------
    return_levels_samples : ndarray, shape (n_mc, len(return_periods))
        Return value curves from all MC samples.
    """
    return_levels_samples = []
    for _ in tqdm(range(n_mc)):
        train_data = draw_sample(full_data, n_train)
        if model_class == scipy.stats.norm:
            model = scipy.stats.norm(loc=train_data.mean(), scale=train_data.std())
        else:
            model = fit_model(train_data, model_class=model_class, bounds=bounds)
        return_levels_samples.append(get_return_levels(model, return_periods=return_periods)[0])
    return_levels_samples = np.stack(return_levels_samples, axis=0)
    return return_levels_samples


def get_target_return_value(X_test, target_return_period):
    """
    Interpolate to estimate the empirical return value for a specific return period.

    Parameters
    ----------
    X_test : array-like
        Data array of interest (test/validation set).
    target_return_period : float
        Target return period (e.g., 100 for 100-year event).

    Returns
    -------
    target_rv : float
        The empirical value interpolated at the requested return period.
    index_target_rv : int
        The index into the sorted values where this was found/interpolated.
    """
    t_test_r_empirical, X_test_r_empirical = get_empirical_return_period(X_test)
    index_target_rv = np.argmin(np.abs(t_test_r_empirical - target_return_period))
    if t_test_r_empirical[index_target_rv] < target_return_period:
        index_target_rv += 1
    target_rv = np.mean(X_test_r_empirical[index_target_rv-1:index_target_rv+1])
    return target_rv, index_target_rv