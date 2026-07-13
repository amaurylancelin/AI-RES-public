# Postprocessor 2.0

Pipeline converting raw PlaSim SRV output into netCDF files with the variables
required by the AI emulator and the analysis scripts.

Contents:

- `postprocess_data.py`: main entry point (called by `QDMC.sh`/`AI-DNS.sh` for
  the Pangu-Plasim workflow). Runs burn7, interpolates to pressure levels,
  renames/derives variables and (partially, see below) accumulates
  precipitation.
- `regrid_data.py`: applies a common grid (`grid.txt`) to netCDF files via CDO.
- `burn7/`: source of the burn7 PlaSim postprocessor (`burn7.cpp`) with
  per-cluster build (`make_burn.sh`) and submission scripts (`submit_burn.sh`).
  Compile burn7 on your machine before running experiments; the `submit_burn.sh`
  script of your cluster is what `POSTPROC_SCRIPT` should point to in the
  experiment configs.
- `config/`: example YAML configuration.
- `src/`: utilities (sigma-to-pressure interpolation, NCL scripts, YParams).

## Known limitations

- The `Accumulator` class currently only accumulates **precipitation**; other
  variable types cannot be accumulated and can only be output at the base time
  step of the data (e.g. 6 hours).
- Accumulated precipitation over windows longer than the saving time step
  (e.g. 24h) may be written at wrong time indices in some workflows. Validate
  accumulated variables before using them as training or evaluation truth.
