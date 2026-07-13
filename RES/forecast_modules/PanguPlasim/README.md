The AI-RES code only allows for using a single node for now (but we can use use multiple GPUs/CPUs on the same node).

For now, it distributes the forecats of each particules among the k-available GPUs. So if you have 4 GPUs, it will be 4 times faster than running on 1 GPU.
But if you decrease ensemble size, it will not be linearly faster. 
We have tested so far 100-members ensembles on one GPU (31GB of RAM used), and set the max to be that value. But we can go higher with more RAM.
If you put for num_ensemble_members a value that is not a multiple of the number of GPUs, it will use as many GPUs as possible.




