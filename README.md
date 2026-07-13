# AI-RES

Code for the paper **"AI-boosted rare event sampling to characterize extreme weather"**
(*Physical Review Letters*, DOI: [10.1103/b1gc-9c2q](https://doi.org/10.1103/b1gc-9c2q),
preprint: [arXiv:2510.27066](https://arxiv.org/abs/2510.27066)).

AI+RES couples a rare event sampling algorithm (Diffusion Monte Carlo style
splitting/resampling) with an AI weather emulator that guides the selection of
ensemble members, in order to efficiently sample very rare weather extremes
(here: heatwaves in the PlaSim climate model) while keeping unbiased
statistical estimators.


<img src="schematic_AI-RES.png" alt="Schematic of AI-RES" width="70%"/>

## Repository organization

The code assumes the underlying physical model is PlaSim, but the resampling
core is generic and can be adapted to other systems.

```
AI-RES/
├── RES/                        # All AI+RES code (see RES/README.md)
│   ├── QDMC.sh                 # Main experiment driver (full AI+RES algorithm)
│   ├── AI-DNS.sh               # AI-DNS experiment driver (emulator-only estimates)
│   ├── resampling/             # Core resampling algorithm (model-agnostic)
│   ├── forecast_modules/       # Forecast scoring modules (Pangu-Plasim emulator, PFS)
│   ├── postprocessor2.0/       # PlaSim SRV -> netCDF postprocessing pipeline
│   ├── create_ICs/             # Scripts generating initial conditions
│   ├── reference_run_dir/      # PlaSim run directory template (namelists)
│   ├── namelists_postproc/     # burn7 postprocessor namelists
│   ├── experiments/            # Configs, job scripts and archived results
│   │   ├── configs/            # Experiment configuration files (see configs/README.md)
│   │   └── saved_results/      # Archived data used for the paper figures
│   ├── evaluate_fcst_extremes/ # Emulator forecast-skill evaluation on extremes
│   ├── notebooks/              # Analysis notebooks
│   ├── plots_article_AIRES_PRL.ipynb  # Canonical notebook for the paper figures
│   ├── src/                    # Analysis utilities (RES estimators, EVT, plotting)
│   ├── regions.json            # Target region definitions
│   └── pseudocode.md           # Algorithm pseudo-code
├── plasim_patch/               # RES-specific PlaSim patch and build/run configuration
├── environment.yml             # Minimal conda environment
├── aires-lock.yaml             # Fully pinned environment used for the paper (Linux)
├── USER_GUIDE.md               # Detailed user guide for running experiments
└── REPRODUCING.md              # Figure-by-figure reproduction guide
```

## Setup

### Python environment

```bash
conda env create -f environment.yml
conda activate aires
```

`environment.yml` contains the direct dependencies. The exact (Linux, fully
pinned) environment used for the paper is in `aires-lock.yaml`.

### PlaSim installation

PlaSim (the [Planet Simulator](https://github.com/Edilbert/PLASIM) from the
University of Hamburg, GPLv2) is **not** distributed with this repository.
Download and install instructions can be found in the
[PLASIM-utilities](https://github.com/amaurylancelin/PLASIM-utilities) repository, available upon request.

For AI+RES experiments, PlaSim must be compiled with the "kick restart" patch
(random perturbations of restart files, originally by F. Ragone), using the
diff and configuration files provided in `plasim_patch/`. Copy the compiled
executable (`most_plasim_t42_l10_p8.x`) into
`RES/reference_run_dir/<cluster>/run/` (see the readme there).

You also need to compile the burn7 postprocessor
(`RES/postprocessor2.0/burn7/`) on your machine.

### Emulator weights

The Pangu-Plasim emulator code and trained weights are not part of this
repository. Set `DIR_PANGUPLASIM_MODEL` in the experiment configs to the
directory containing the emulator code and checkpoints
(placeholder: `/path/to/Pangu-PlaSim-Repository`). Weights and code are available from the
authors upon request.

## Running an (AI+)RES experiment

Provide a configuration file to `QDMC.sh`:

```bash
bash RES/QDMC.sh /path/to/AI-RES/RES/experiments/configs/derecho/AIRES/EXP15_AIRES.json
```

`EXP15_AIRES.json` is the reference experiment of the paper (N=400 particles,
M=100 forecast members, K=6 steps, dtau=5 days, 7-day heatwaves). All config
fields are documented in `RES/experiments/configs/README.md`; replace the
`/path/to/...` placeholders with paths valid on your machine. PBS submission
templates are in `RES/experiments/` (set your own project code and email).

Experiment variants used in the paper:

- `EXP15_AIRES`: reference AI+RES experiment (6h-Pangu-Plasim emulator).
- `EXP16_AIRES`: variant with target_duration=3 (days) used for the composite plots.
- `BASE5_ctrl`, `EXP21_PFS`, `EXP15_Persistence`, `EXP15_AI-DNS`: baselines.

See `USER_GUIDE.md` for a complete walkthrough (workflow, outputs on disk,
troubleshooting).

## Reproducing the paper figures

The archived experiment data needed to reproduce the figures is shipped in
`RES/experiments/saved_results/`. The canonical notebook is
`RES/plots_article_AIRES_PRL.ipynb`; see `REPRODUCING.md` for the mapping
between figures, notebook sections, and data folders.

## AI+RES pseudo-code

### DMC Algorithm

```pseudo
Input:
    - N walkers {X_0^n}_{1 ≤ n ≤ N} from an initial condition
    - Resampling times {t_0, t_1, ..., t_K} with t_0 = 0
    - Splitting functions {V_k} depending on score function θ

Initialize:
    - If no initial selection is desired, set V_0 = 0

For k = 0 to K:
    (i) Reweighting:
        For each walker i:
            If k = 0:
                w_0^i = exp( V_0( X_0^i ) )
            Else:
                w_k^i = w̄_{k-1} * exp( V_k( X_k^i ) - V_{k-1}( X̂_{k-1}^i ) )

        Compute average weight:
            w̄_k = (1/N) * Σ_{i=1}^N w_k^i

    (ii) Resampling:
        - Create updated ensemble {X̂_k^i} by sampling N_k^i copies of each X_k^i
        - Ensure:
            Σ_i N_k^i = N
            E[N_k^i] = w_k^i / w̄_k
        - Walkers with N_k^i = 0 are removed
        - Extra copies of walkers with N_k^j ≥ 2 replace them

        Note:
            - Use pivotal sampling for resampling
            - For deterministic chaotic systems, perturb walkers after resampling
              (e.g., spherical harmonics perturbations with amplitude 3 × 10^{-3})

    (iii) Simulation:
        - Propagate each walker forward:
            X̂_k^i → X_{k+1}^i
        - Integrate model from t_k to t_{k+1}

End For
```

### Score function for AI+RES

At each resampling time:
1. Run ensemble forecasts from the emulator:
    - $N$ walkers × $M$ ensemble members
    - Forecast observable: $\hat{A}^{i,j}_T(t_f \,|\, X^i_k)$
2. Define score function as ensemble mean:

$$
\theta(X^i_k) = \frac{1}{M} \sum_{j=1}^M \hat{A}^{i,j}_T(t_f \,|\, X^i_k)
$$

Rescale $\theta$ for robustness:

$$
\tilde{\theta}_k(X^i_k) = \frac{\theta(X^i_k) - \mu_{\theta_k}}{\sigma_{\theta_k}}
$$

with $\mu_{\theta_k}$ and $\sigma_{\theta_k}$ the mean and standard deviation of
$\theta$ across all walkers. The splitting function is then:

$$
V_k = C_k \tilde{\theta}_k
$$

### Estimator

For any observable $\psi(X)$:

$$
\mathbb{E}[ \psi(X_k) ] \approx \frac{\bar{w}_{k-1}}{N} \sum_{i=1}^N \psi(X_k^i) \, e^{-V_{k-1}(\hat{X}_{k-1}^i)}
$$

This yields an unbiased estimator of the climatological expectation.

### Notes

- The constants $C_k$ control the selection strength.
- Rescaling $\theta$ (or quantile mapping) improves robustness.
- Duplicated walkers separate naturally in stochastic models; perturbations are
  necessary in deterministic ones.


**Some terminology changes (repository vs. published paper).** This repository keeps the
names used during development. In the published paper:

- **DNS (Direct Numerical Simulation/Sampling)** (scripts, configs, data folders) is called **DS (Direct Simulation/Sampling)**.
- The **Chicago** region (`regions.json`, configs, `saved_results/`) is called
  **US Midwest**.


## Citing

If you use this code, please cite the paper (see `CITATION.cff`):

> A. Lancelin, A. Wikner, L. Dubus, C. Le Priol, D. S. Abbot, F. Bouchet,
> P. Hassanzadeh, and J. Weare, "AI-boosted rare event sampling to characterize
> extreme weather", Physical Review Letters (2026). DOI: 10.1103/b1gc-9c2q.

## License

This code is released under the MIT License (see `LICENSE`). PlaSim itself is
distributed separately under the GNU GPLv2 by its authors (University of
Hamburg); the files in `plasim_patch/` that derive from PlaSim source code are
covered by the GPLv2.
