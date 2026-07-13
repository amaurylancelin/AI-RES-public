# RES — AI+RES algorithm and analysis code

This folder contains everything needed to run and analyse AI+RES experiments
with PlaSim. For a detailed walkthrough, see `../USER_GUIDE.md`; for the
algorithm itself, see `pseudocode.md` and the paper.

## Workflow overview

```
config JSON (experiments/configs/)
        │
        ▼
QDMC.sh  ──────────────  for each step k = 0..K:
        │                 1. forecast module scores each particle
        │                    (forecast_modules/PanguPlasim or PFS, or Persistence/control)
        │                 2. resampling/resampling.py computes weights, clones/kills
        │                    particles and updates the ancestry tree (working_tree.pkl)
        │                 3. PlaSim advances each particle by dtau days
        │                    (run dir copied from reference_run_dir/)
        │                 4. postprocessor2.0/ converts SRV output to netCDF
        ▼
experiment folder on PATH_SCRATCH  ──►  archived to experiments/saved_results/
                                        and analysed with notebooks/ + src/
```

## Contents

- `QDMC.sh` — main driver for AI+RES / RES experiments.
- `AI-DNS.sh` — driver for AI-DNS experiments (one PlaSim step, then
  emulator-only estimates of the observable).
- `resampling/` — core algorithm: `create_working_tree.py` (initialize the
  particle ancestry tree) and `resampling.py` (scores, weights, cloning).
  This part is model-agnostic.
- `forecast_modules/` — scoring forecasts: `PanguPlasim/` (AI emulator,
  multi-GPU via torchrun) and `PFS/` (Perfect Forecast System PlaSim forecasts).
- `postprocessor2.0/` — PlaSim SRV → netCDF pipeline (see its README, including
  known limitations).
- `create_ICs/` — scripts that print the list of initial restart files for an
  experiment (contract: only space-separated paths on stdout).
- `reference_run_dir/` — PlaSim run directory template (namelists; you must
  add your compiled PlaSim executable, see its readme).
- `namelists_postproc/` — burn7 namelists used by the paper experiments.
- `experiments/` — configs (`configs/README.md` documents every field), PBS
  submission templates, and archived results (`saved_results/`).
- `evaluate_fcst_extremes/` — standalone pipeline to evaluate emulator
  forecast skill on a curated catalog of extremes (see its README).
- `notebooks/` — analysis notebooks; `plots_article_AIRES_PRL.ipynb` (in this
  folder) is the canonical notebook for the paper figures (see
  `../REPRODUCING.md`).
- `src/` — analysis utilities: `utils.py` (RES probability/variance
  estimators, trajectory helpers), `evt.py` (extreme value theory / return
  periods), `plot_config*.py` (plot styling).
- `regions.json` — target region definitions (`France`, `PNW`, `Chicago`).

## Quick start

```bash
conda activate aires
bash QDMC.sh experiments/configs/derecho/AIRES/EXP15_AIRES.json
```

after replacing the `/path/to/...` placeholders in the config. PBS users can
adapt `experiments/submit_job_derecho_AIRES.pbs` and submit with

```bash
cd experiments
qsub -v EXP_NAME=EXP15_AIRES submit_job_derecho_AIRES.pbs
```
