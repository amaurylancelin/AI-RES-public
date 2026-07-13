# Remarks:
- EFE1_ctrl: we decided to not perturb after plasim restarts, so we need to set EPSRESTART to a default value of 0.003 for the first run at least because some ICs are the same. I modified the QDMC.sh script to handle this (see the function run_particles_one_step in QDMC.sh).

