# AI-RES User Guide (RES-focused)

This guide is a comprehensive, practical manual for using the `RES/` part of this repository.
It is written for running and analyzing AI+RES experiments, with PlaSim as the physical model.

Scope:
- Focuses on `RES/` workflows and files.
- Uses the AI+RES paper as conceptual context: [AI-boosted rare event sampling to characterize extreme weather](https://arxiv.org/abs/2510.27066).

---

## 1) What AI+RES does

AI+RES combines:
- A physics model trajectory ensemble (here PlaSim walkers/particles),
- A rare event sampling algorithm (DMC-style splitting/resampling),
- An AI weather emulator forecast (or alternative score methods) to guide splitting.

At each resampling step:
1. Forecast each particle forward to estimate how "promising" it is for the target extreme.
2. Compute a score `theta` and splitting function `V`.
3. Clone/kill particles via weighted resampling.
4. Continue PlaSim runs from selected particle restarts.

The objective is to efficiently characterize very rare extremes while keeping an unbiased estimator through weights.

---

## 2) RES directory map (practical view)

Top-level in `RES/`:

- `QDMC.sh`
  - Main driver for multi-step AI+RES / RES experiments.
  - Handles cluster resources, loop over steps, forecasts, resampling, PlaSim runs, postprocessing.

- `AI-DNS.sh`
  - Variant workflow for AI-DNS style experiments: one PlaSim step, then a single
    emulator forecast stage providing the AI-DNS estimates (no further PlaSim runs).

- `resampling/`
  - `create_working_tree.py`: initializes particle ancestry tree.
  - `resampling.py`: computes `theta`, `V`, weights, clone counts, updates tree, copies restart files.

- `create_ICs/`
  - Shell scripts that return list of initial restart paths.
  - Used by `QDMC.sh` and `AI-DNS.sh` to seed particle runs.

- `forecast_modules/`
  - `PanguPlasim/`: Pangu-Plasim forecasting module and YAML configs.
  - `PFS/`: Perfect Forecast System forecast module.

- `postprocessor2.0/`
  - Postprocessing pipeline and burn scripts (NetCDF production, regridding helpers, configs).

- `experiments/`
  - Job scripts (`submit_job_*.pbs`), configs (`configs/derecho/...`), logs, and archived `saved_results/`.

- `evaluate_fcst_extremes/`
  - Forecast skill/evaluation pipelines for PanguPlasim catalogs.

- `src/`
  - `utils.py`: RES probability/variance utilities and trajectory helpers.
  - `evt.py`: EVT/statistical utilities for return period analysis.

- `regions.json`
  - Region grids used by experiments (`France`, `PNW`, `Chicago`).

- `plots_article_AIRES_PRL.ipynb`
  - Canonical notebook reproducing the paper figures (see `REPRODUCING.md`).

- `notebooks/`
  - Additional analysis notebooks (`analyse_exp_v2.ipynb`, `composite_plots_v2.ipynb`,
    `analyse_AI-DNS.ipynb`, ...).

---

## 3) End-to-end workflow at a glance

Minimal mental model:

1. Choose or create a config JSON in `RES/experiments/configs/derecho/...`.
2. Submit PBS job (`submit_job_derecho_*.pbs`) or run `bash RES/QDMC.sh <config>`.
3. Driver creates experiment folder under scratch.
4. For each step:
   - Run forecast module (Pangu-Plasim, PFS, Persistence, or control),
   - Run `resampling.py`,
   - Run PlaSim for selected particles,
   - Postprocess outputs and write next restarts.
5. Analyze archived outputs with notebooks and `src/` utilities.

---

## 4) Prerequisites and environment

### 4.1 Python environment

Repository environment files exist at root:
- `environment.yml` (minimal, recommended)
- `aires-lock.yaml` (fully pinned Linux environment used for the paper)

Create and activate:

```bash
conda env create -f environment.yml
conda activate aires
```

Notes:
- `QDMC.sh` activates `aires` internally; adapt the activation lines at the top
  of the script to your cluster's module system.

### 4.2 System/tool dependencies

From scripts and runtime logic, you need:
- `jq` and `yq` (JSON/YAML parsing),
- `mpiexec`,
- `python3`,
- cluster scheduler tooling (`qsub`, `qstat` for PBS, optional SLURM support in drivers),
- `torchrun` and GPU runtime for Pangu-Plasim workflows,
- working PlaSim run directory and executable.

### 4.3 External paths that must exist

In configs, verify these path fields for your machine:
- `PATH_CODE`
- `PATH_SCRATCH`
- `PATH_REFERENCE_RUN_DIR`
- `POSTPROC_SCRIPT`
- For Pangu-Plasim:
  - `DIR_PANGUPLASIM_MODEL`
  - `PATH_POSTPROC_NL_DIR`
  - `PATH_YAML_CONFIG`

---

## 5) Core experiment drivers

### 5.1 `QDMC.sh` (primary driver)

Command:

```bash
bash RES/QDMC.sh /abs/path/to/config.json
```

What it does:
- Parses config fields with `jq`.
- Detects scheduler resources (`PBS` or `SLURM`) and computes parallel capacity.
- Creates experiment directory and `*_used_config.json`.
- Gets initial restart list from `create_ICs_script`.
- Builds initial `working_tree.pkl`.
- For each step:
  - forecast stage (depending on `forecast_method`),
  - resampling stage (`resampling.py`),
  - PlaSim run stage and postprocessing.
- Handles optional cleanup (`delete_output`) and writes timestamps.

### 5.2 `AI-DNS.sh` (AI-DNS flow)

Command:

```bash
bash RES/AI-DNS.sh /abs/path/to/config.json
```

Purpose:
- Similar setup logic, but with a reduced AI-DNS control flow (single dedicated forecast/resampling stage in current script).
- Use only if this is the intended method for your experiment family.

---

## 6) Configuration guide (JSON)

Most configs live under:
- `RES/experiments/configs/derecho/AIRES/`
- `RES/experiments/configs/derecho/AI-DNS/`
- `RES/experiments/configs/derecho/PFS/`
- `RES/experiments/configs/derecho/Persistence/`
- plus baseline/control JSON files directly under `.../derecho/`.

### 6.1 Required/common fields

- `experiment_name`: base experiment label.
- `region`: one of region keys in `regions.json`.
- `N_particles`: number of walkers.
- `dtau`: days between resampling stages.
- `num_steps`: number of RES steps.
- `target_duration`: final event duration (days).
- `EPS_perturb`: perturbation applied in PlaSim restart handling.
- `create_ICs_script`: shell script returning IC file list.
- `resampling_method`: usually `pivotal` or `multinomial`.
- `use_quantile`: quantile mapping for score normalization.
- `step_first_resampling`: first step where forecast-based selection is active.
- `resampling_last_step`: whether to resample on final step.
- `theta_type`: `ensemble_mean`, `ensemble_median`, or `log_MGF_<beta>`.
- `splitting_constant`: strength of splitting.
- `alpha`: decay factor in `V`.
- `divide_by_parent_weights`: weight formula option.
- `forecast_method`: `Pangu-Plasim`, `PFS`, `Persistence`, `control`, or `control_random`.
- `N_members_fcst`: forecast ensemble size.
- `PATH_CODE`, `PATH_SCRATCH`, `PATH_REFERENCE_RUN_DIR`, `POSTPROC_SCRIPT`.
- `job_manager`: `PBS` or `SLURM`.
- `debug_mode`, `delete_output`.

### 6.2 Pangu-Plasim-only fields

- `PanguPlasim_perturb`
- `DIR_PANGUPLASIM_MODEL`
- `PATH_POSTPROC_NL_DIR`
- `PATH_YAML_CONFIG`
- `run_num`

### 6.3 Useful optional fields

- `lower_tail` (if omitted, treated as false in `QDMC.sh`).
- `save_srv_output` (defaults to true if missing in `QDMC.sh`).

### 6.4 Practical parameter interpretation

- `step_first_resampling`:
  - If large (for example greater than `num_steps`), forecast-based selection is effectively disabled and run behaves close to control cloning.
- `use_quantile`:
  - If false, script uses z-score normalization of `theta`.
- `resampling_last_step=false`:
  - Final stage can be forced to control/no-resampling behavior.
- `delete_output=true`:
  - Saves storage by deleting intermediate step folders (with script-specific safeguards).

---

## 7) Running experiments

### 7.1 Quick test run

For a first test, clone `configs/derecho/AIRES/EXP15_AIRES.json`, reduce
`N_particles` (e.g. 10), `num_steps` (e.g. 2) and `N_members_fcst`, set
`debug_mode` to `true` if you want to skip the PlaSim runs, and submit it as in
7.2.

### 7.2 Standard AIRES submission by config name

```bash
cd RES/experiments
qsub -v EXP_NAME=EXP15_AIRES submit_job_derecho_AIRES.pbs
```

Script resolves:
- `.../configs/derecho/AIRES/${EXP_NAME}.json`.

### 7.3 Batch submission (multiple experiments)

Edit array in:
- `RES/experiments/submit_multiple_exps_AIRES.sh`

Then run:

```bash
bash RES/experiments/submit_multiple_exps_AIRES.sh
```

### 7.4 AI-DNS submission

```bash
cd RES/experiments
qsub -v EXP_NAME=EXP15_AI-DNS submit_job_derecho_AI-DNS.pbs
```

### 7.5 Persistence submission

```bash
cd RES/experiments
qsub -v EXP_NAME=EXP15_Persistence submit_job_derecho_Persistence.pbs
```

### 7.6 PFS submission

Current PFS PBS script uses a fixed path (verify and edit before use):
- `submit_job_derecho_PFS.pbs` points to a baseline config in `configs/derecho/`.

---

## 8) What gets written to disk

Main runtime output root (from config):
- `PATH_SCRATCH/RES/experiments/`

Per experiment:
- `PATH_SCRATCH/RES/experiments/<experiment_basename>/<experiment_name>/`
  - where `experiment_basename = <experiment_name>_<region>`.
  - if name exists, script auto-appends index suffix (`_0`, `_1`, ...).

Typical structure:
- `<exp>_used_config.json`
- `working_tree.pkl`
- `date_start_end.txt`
- `outerr_postproc.log`
- `outerr_forecasts.log`
- `resampling/`
  - `thetas_step_k.npy`
  - `thetas_prime_step_k.npy`
  - `Vs_step_k.npy`
  - `norm_weights_step_k.npy`
  - `norm_constant_step_k.npy`
  - `N_clones_step_k.npy`
- `step_k/particle_i/`
  - `restart/restart_start`, `restart/restart_end`
  - `output/plasim_out.step_k.particle_i.nc`
  - optionally `output/panguplasim_in.step_k.particle_i.nc`
  - optionally raw `output/plasim_output`
  - `forecast/` files (`PanguPlasimFS_...` or `PFS_...`)
- `run/run_i/` PlaSim run dirs (may be deleted if cleanup enabled)

Archived analysis-ready experiments in repo:
- `RES/experiments/saved_results/`

---

## 9) Forecast methods and behavior

`resampling.py` behavior by `forecast_method`:

- `Pangu-Plasim`
  - Loads `PanguPlasimFS_s{k}_p{i}_A_<region>.npy` forecasts.
  - Computes `theta` from ensemble summary (mean/median/log_MGF).

- `PFS`
  - Loads `PFS_s{k}_p{i}_A_<region>.npy`.

- `Persistence`
  - Computes `theta` from regional mean variable in current output NetCDF.

- `control`
  - No selection pressure (`theta=0`, `V=0`, clone count all ones).

- `control_random`
  - Random normal `theta` (debug/diagnostic usage).

Resampling options:
- `multinomial`: standard multinomial draw from normalized weights.
- `pivotal`: pivotal sampling-based integer clone allocation.

---

## 10) Initial condition scripts (`create_ICs/`)

Contract required by driver scripts:
- The IC script must print only space-separated restart paths (no extra logs on stdout).

Important examples:
- `multiple_3_ICs.sh`: builds repeated list from `PATH_SCRATCH/data/IC_RES/multiple_3`.
- `single_1_ICs.sh`: selects one target restart and duplicates it across particles.

If your experiment horizon changes:
- Re-validate that selected IC dates still align with target event window assumptions in the script comments.

---

## 11) Postprocessing notes

Main pipeline:
- `RES/postprocessor2.0/postprocess_data.py`

Known caveats from `postprocessor2.0/README.md`:
- Accumulator currently accumulates precipitation but not all variable types.
- Possible time-index issue for long-window accumulated precipitation (for example 24h) depending on workflow.

Implication:
- Validate accumulated variable outputs before using them as training/evaluation truth.

---

## 12) Forecast evaluation module (`evaluate_fcst_extremes/`)

This is a separate pipeline to produce data to evaluate the emulators' forecast skill on a curated catalog of extremes. See its README for usage.

---

## 13) Analysis workflow (`src/` + notebooks)

Primary notebooks:
- `RES/plots_article_AIRES_PRL.ipynb` (canonical paper figures)
- `RES/notebooks/analyse_exp_v2.ipynb`
- `RES/notebooks/composite_plots_v2.ipynb`

Supporting modules:
- `RES/src/utils.py`
  - Weighted probability estimates from RES trees, variance diagnostics, trajectory extraction, anomalies.
- `RES/src/evt.py`
  - Distribution fitting and return period/return level uncertainty analysis.

Typical analysis flow:
1. Copy experiment output from scratch to a stable path (often `experiments/saved_results/`).
2. Load `*_used_config.json` and `working_tree.pkl`.
3. Compute observables and RES probabilities.
4. Build return period curves and uncertainty bounds.
5. Plot trajectories/composites.

---

## 14) Region definitions and event setup

Region boxes are defined in:
- `RES/regions.json`

Current keys:
- `France`
- `PNW`
- `Chicago`

In the paper context:
- Heatwave index is a spatial average over region and temporal average over event window (`L`, commonly 7 days).
- This repo's default experiments use these predefined region boxes and July/August target windows.

---

## 15) Reproducing paper-like settings

Paper-side representative setup mentions (conceptually):
- Around `N=400` particles,
- `M=100` forecast members,
- `K=6` steps,
- `dtau=5` days,
- event duration `L=7` days.

In repo examples:
- `EXP15_AIRES.json` is a key reference config pattern for AIRES.
- Related variants (`EXP25`, `EXP26`) explore 24h and additional land-variable contexts.

Use these as templates, but always adjust:
- account/project IDs,
- queue/walltime,
- filesystem paths,
- model checkpoint locations.

---

## 16) Troubleshooting and gotchas

- Environment mismatch:
  - Some submission scripts activate different conda env names.
  - Ensure all runtime deps (`jq`, `yq`, `torchrun`, `xarray`, etc.) exist in the activated env.

- IC script output pollution:
  - Extra stdout text from `create_ICs/*.sh` can break parsing in drivers.

- PanguPlasim constraints:
  - Forecast code/comments indicate constraints like particle/batch compatibility in some versions.

- Resource sizing:
  - `num_parallel` in driver is derived from scheduler resources and PlaSim compile assumptions (`ppr=8` in script).
  - If PlaSim binary compile options differ, adjust script logic.

- Delete-output behavior:
  - Cleanup can remove intermediate diagnostics.
  - Keep `delete_output=false` while debugging new setups.

- Postprocessor accumulation caveat:
  - Re-check precip accumulation indexing for long accumulation windows.

- Existing experiment naming:
  - Driver auto-increments experiment folder names if collision exists; track final resolved name in logs and `*_used_config.json`.

---

## 17) Recommended workflow for new users

1. Clone `EXP15_AIRES.json` with small `N_particles`, `num_steps`, and `N_members_fcst`.
2. Run one short test (optionally with `debug_mode=true` to skip PlaSim runs).
3. Verify output structure and forecast/resampling logs.
4. Move to the full `EXP15_AIRES.json` settings for your first serious run.
5. Keep `delete_output=false` until validated.
6. Archive one complete experiment to `saved_results/` and run notebook analysis.
7. Scale particles/members and walltime only after successful dry run.

---

## 18) File-level quick reference

- Main drivers:
  - `RES/QDMC.sh`
  - `RES/AI-DNS.sh`

- Core algorithm:
  - `RES/resampling/resampling.py`
  - `RES/resampling/create_working_tree.py`

- Experiment launch:
  - `RES/experiments/submit_job_derecho_*.pbs`
  - `RES/experiments/submit_multiple_exps_AIRES.sh`

- Config templates (all fields documented in `RES/experiments/configs/README.md`):
  - `RES/experiments/configs/derecho/AIRES/EXP15_AIRES.json`
  - `RES/experiments/configs/derecho/BASE5_ctrl.json`
  - `RES/experiments/configs/derecho/PFS/EXP21_PFS.json`
  - `RES/experiments/configs/derecho/Persistence/EXP15_Persistence.json`
  - `RES/experiments/configs/derecho/AI-DNS/EXP15_AI-DNS.json`

- Analysis:
  - `RES/src/utils.py`
  - `RES/src/evt.py`
  - `RES/plots_article_AIRES_PRL.ipynb`
  - `RES/notebooks/analyse_exp_v2.ipynb`
  - `RES/notebooks/composite_plots_v2.ipynb`

---

## 19) Final notes

- This repository is operational for advanced HPC workflows; the provided configs
  and PBS scripts are tested templates, not universal defaults.
- All machine-specific values have been replaced by placeholders
  (`/path/to/...`, `YOUR_PROJECT_CODE`, `YOUR_EMAIL`): set them for your cluster
  before running anything.
- For portability to a new cluster, start by normalizing paths, env activation,
  queue/resource directives, and postprocessor model paths.
