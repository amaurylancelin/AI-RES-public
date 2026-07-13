# PlaSim patch and configuration for AI-RES

PlaSim itself is not distributed with this repository: install it following
[PLASIM-utilities](https://github.com/amaurylancelin/PLASIM-utilities) (the
upstream model is [Edilbert/PLASIM](https://github.com/Edilbert/PLASIM),
GNU GPLv2). This folder contains everything RES-specific:

- `changes_plasim.diff` / `changes_plasimmod.diff`: the "kick restart" patch to
  apply to `plasim.f90` and `plasimmod.f90` before compiling. It adds the
  `KICKRESTART` / `EPSRESTART` namelist options used to randomly perturb
  restart files after cloning (essential for RES with a deterministic model).
  The patch was originally written by Francesco Ragone.
- `most_default_RES_config.cfg`: the MoSt (Model Starter) configuration used to
  compile PlaSim for the paper experiments (T42, 10 levels, 8 MPI processes).
- `default_namelists_RES_and_emulator/`: the PlaSim namelists matching the
  configuration used for the RES experiments and the emulator training data.

After compiling, copy the executable (`most_plasim_t42_l10_p8.x`) into
`RES/reference_run_dir/<cluster>/run/`.

Note: the diff files derive from PlaSim source code and are therefore covered
by the GNU GPLv2, unlike the rest of this repository (MIT).
