# Reproducing the paper figures

This guide maps each figure of *"AI-boosted rare event sampling to
characterize extreme weather"* (DOI: 10.1103/b1gc-9c2q) to the notebook
sections and data folders needed to reproduce it.

## Prerequisites

```bash
conda env create -f environment.yml
conda activate aires
jupyter lab   # or jupyter notebook
```

All required data is shipped with the repository in
`RES/experiments/saved_results/`. No HPC access or PlaSim installation is
needed to replot the figures (exceptions noted below).

The canonical notebook is **`RES/plots_article_AIRES_PRL.ipynb`** (run it with
the `RES/` folder as working directory, which is the default when opened from
the repository). Figures are saved to `RES/plots/`.

## Figure-to-data mapping

| Figure | Notebook (section) | Data folders in `saved_results/` |
|---|---|---|
| Fig. 1 (histogram in schematic) | `plots_article_AIRES_PRL.ipynb` — "Histogram for schematic (Figure 1)" | `EXP15_AIRES_France`, `BASE5_ctrl_France` |
| Fig. 2 (main return-time plot) | `plots_article_AIRES_PRL.ipynb` — "Main return time plot (Fig2)" | `EXP15_AIRES_France`, `BASE5_ctrl_France`, `EXP15_Persistence_France`, `EXP21_PFS_France`, `data_for_fixed_period_AIRES` |
| Fig. 3 (France & Chicago results) | `plots_article_AIRES_PRL.ipynb` — "Results from France and Chicago EXP15, Fig 3" (run "Load data" with `region = "France"` then `"Chicago"`) | `EXP15_AIRES_{France,Chicago}`, `BASE5_ctrl_France`, `EXP15_Persistence_{France,Chicago}` |
| Fig. 4 (composite maps) | `plots_article_AIRES_PRL.ipynb` — "Composite plot (Figure 4)" (see also `notebooks/composite_plots_v2.ipynb`) | `EXP16_AIRES_{France,Chicago}`, `BASE5_ctrl_France`, `composites/` |
| Speed-up / variance diagnostics | `plots_article_AIRES_PRL.ipynb` — "Variance Computational speed up", "Sampling speed-up ratio & MRCA depth", "Speed-up Comparaison between different methods" | `EXP15_AIRES_*`, `EXP21_PFS_*`, `BASE5_ctrl_*` |
| AI-DNS comparison | `notebooks/analyse_AI-DNS.ipynb` | `EXP15_AI-DNS_{France,Chicago}`, `data_for_fixed_period_AIRES` |

## What cannot be reproduced from this repository alone

- The **"Traj + Hist plot"** section (full trajectory visualizations) requires
  the complete PlaSim experiment outputs (netCDF trajectories) on an HPC
  scratch directory; only aggregated observables are shipped here. The same
  applies to recomputing composites from raw trajectories.
- Re-running the experiments themselves requires PlaSim, the burn7
  postprocessor, and the Pangu-Plasim emulator weights (available from the
  authors on request); see the README and `USER_GUIDE.md`.
- The full long PlaSim control runs are not publicly posted (available from
  the authors on request).

## Data layout

Each archived experiment `saved_results/<EXP>_<region>/<EXP>_<region>_<i>/`
contains:

- `<name>_used_config.json`: exact configuration used for the run;
- `working_tree.pkl`: particle ancestry tree (anytree pickle);
- `A_exp_T<L>.npy`: target observable per particle;
- `proba_exp_T.<L>.npy`, `probas_speed_up*.npy`: probability estimates;
- `resampling/*.npy`: per-step scores, weights and clone counts.

`composites/` contains precomputed composite fields (and its `readme.txt`
documents how the climatologies were computed).
