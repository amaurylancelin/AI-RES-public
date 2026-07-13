Reference PlaSim run directory
==============================

The "run" directory contains everything needed to run PlaSim during an
experiment: the model namelists (plasim_namelist, planet_namelist, ...) and,
once you add it, the PlaSim executable. QDMC.sh copies this directory into the
scratch directory for each particle run.

IMPORTANT: compiled PlaSim executables are NOT distributed with this
repository. You must compile PlaSim on your machine (see the PlaSim
installation instructions in the top-level README and the patch/configuration
files in plasim_patch/) and copy the resulting executable, e.g.

    most_plasim_t42_l10_p8.x   (T42 resolution, 10 levels, 8 MPI processes)

into the "run" directory referenced by PATH_REFERENCE_RUN_DIR in your
experiment config. The executable name is expected by QDMC.sh; if you compile
with a different number of processes, also adjust "ppr" in QDMC.sh.

One reference run directory should be created per cluster (here: derecho/run).
For a new cluster, create <cluster_name>/run with your namelists and
executable and point PATH_REFERENCE_RUN_DIR to it in the experiment config.
