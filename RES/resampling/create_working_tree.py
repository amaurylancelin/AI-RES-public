"""
create_working_tree.py

Creates an initial working ancestry tree for an ensemble experiment, 
where each particle at step 0 is a child of the root node. 
Each particle node stores its initial condition (IC). 
The tree is saved as a pickle and a human-readable text file.

Arguments:
    PATH_EXP (str):     Output experiment directory where files will be saved.
    N_particles (int):  Number of ensemble members/particles.
    list_ICs (list):    List of initial conditions, one per particle (passed as subsequent arguments).

Outputs:
    - working_tree.pkl:     Serialized pickle of the tree structure for further use.
    - working_tree_initial.txt: String representation of the tree (ASCII), for visualization or debugging.

Author: Amaury Lancelin
"""

import sys
from anytree import Node, RenderTree
import pickle

PATH_EXP = sys.argv[1]
N_particles = int(sys.argv[2])
list_ICs = sys.argv[3:]

# Create root node and assign root-level informative attributes
working_tree = Node("root")
working_tree.norm_weight = 1.0
working_tree.V = 0.0
working_tree.norm_constant = 1.0

# Create step_0 nodes, one child per particle, each with an initial condition (IC)
for i in range(N_particles):
    Node(
        f"step_0_particle_{i}",
        parent=working_tree,
        norm_weight=1.0,
        IC=list_ICs[i]
    )

# Serialize and save the working tree
with open(f"{PATH_EXP}/working_tree.pkl", "wb") as f:
    pickle.dump(working_tree, f)

# Also save a string-visualization of the tree structure
with open(f"{PATH_EXP}/working_tree_initial.txt", "w") as f:
    f.write(str(RenderTree(working_tree)))
