# Experiment configuration files

Each experiment is fully described by a JSON configuration file passed to
`RES/QDMC.sh` (or `RES/AI-DNS.sh`). The configs kept in this repository are the
ones used for the paper:

| Config | Description |
|---|---|
| `derecho/AIRES/EXP15_AIRES.json` | **Reference AI+RES experiment of the paper** (6h Pangu-Plasim emulator) |
| `derecho/AIRES/EXP16_AIRES.json` | AI+RES variant with target_duration=3 (days) used for the composite plots |
| `derecho/BASE5_ctrl.json` | Control (DNS) baseline ensemble |
| `derecho/PFS/EXP21_PFS.json` | RES baseline with model-based (PFS) forecasts |
| `derecho/Persistence/EXP15_Persistence.json` | RES baseline with persistence score |
| `derecho/AI-DNS/EXP15_AI-DNS.json` | AI-DNS experiment (emulator-only estimates) |

Before running, replace all `/path/to/...` placeholders with paths valid on
your machine.

## Field reference

Experiment definition:

- `experiment_name`: base experiment label (region and an index are appended automatically).
- `region`: target region; must be a key of `RES/regions.json` (`France`, `PNW`, `Chicago`).
- `N_particles`: number of walkers/particles (N in the paper).
- `dtau`: days between two resampling steps.
- `num_steps`: number of resampling steps (K in the paper).
- `target_duration`: duration of the target event in days (L in the paper).
- `lower_tail` (optional, default false): target the lower instead of upper tail.
- `EPS_perturb`: amplitude of the restart perturbation applied by PlaSim after cloning.
- `create_ICs_script`: script (relative to `RES/`) printing the list of initial restart files.
- `perturb_from_past`: whether to perturb initial conditions from past states.

Resampling:

- `resampling_method`: `pivotal` (recommended) or `multinomial`.
- `use_quantile`: use quantile mapping instead of z-score normalization of theta.
- `step_first_resampling`: first step at which forecast-based selection is active
  (set larger than `num_steps` to disable selection entirely).
- `resampling_last_step`: whether to resample at the final step.
- `theta_type`: `ensemble_mean`, `ensemble_median`, or `log_MGF_<beta>`.
- `splitting_constant`: selection strength (C in the paper).
- `alpha`: exponential decay factor in the splitting function V.
- `divide_by_parent_weights`: weight-update formula option (true for the paper).

Forecasts:

- `forecast_method`: `Pangu-Plasim`, `PFS`, `Persistence`, `control`, or `control_random`.
- `N_members_fcst`: forecast ensemble size (M in the paper).
- `PanguPlasim_perturb` (Pangu-Plasim only): initial-condition perturbation factor of the emulator.
- `run_num` (Pangu-Plasim only): emulator training run number (checkpoint subfolder).

Paths and cluster:

- `PATH_CODE`: absolute path to the `RES/` folder of this repository.
- `PATH_SCRATCH`: scratch directory root where experiment output is written.
- `PATH_REFERENCE_RUN_DIR`: PlaSim reference run directory (copied for each particle).
- `POSTPROC_SCRIPT`: burn7 submission script, e.g. `RES/postprocessor2.0/burn7/derecho/submit_burn.sh`.
- `PATH_POSTPROC_NL_DIR` (Pangu-Plasim only): directory where the postprocessor namelist is generated.
- `PATH_POSTPROC_NL` (non-Pangu-Plasim): path to an existing postprocessor namelist.
- `PATH_YAML_CONFIG` (Pangu-Plasim only): emulator YAML config (see `RES/forecast_modules/PanguPlasim/yaml_config/`).
- `DIR_PANGUPLASIM_MODEL` (Pangu-Plasim only): directory of the emulator code and weights.
- `job_manager`: `PBS` or `SLURM`.
- `debug_mode`: if true, skips PlaSim runs (for testing the workflow logic).
- `delete_output`: if true, deletes intermediate step folders to save storage
  (keep false while debugging a new setup).
- `save_srv_output` (optional, default true): keep the raw PlaSim SRV output files.
