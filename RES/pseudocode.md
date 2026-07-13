This is a pseudocode for the implementation of the Rare Event Sampling (RES) method based on DMC with a score function based on the emulator forecasts.


# Pseudo-code DMC

```pseudo
Input:
    - N walkers {X_0^n}_{1 ≤ n ≤ N} from an initial condition
    - Resampling times {t_0, t_1, ..., t_K} with t_0 = 0
    - Splitting functions {V_k} depending on score function θ

Initialize:
    - If no initial selection is desired, set V_0 = 0

For k = 0 to K:
    (i) Reweighting:
        For each walker i:
            If k = 0:
                w_0^i = exp( V_0( X_0^i ) )
            Else:
                w_k^i = w̄_{k-1} * exp( V_k( X_k^i ) - V_{k-1}( X̂_{k-1}^i ) )

        Compute average weight:
            w̄_k = (1/N) * Σ_{i=1}^N w_k^i

    (ii) Resampling:
        - Create updated ensemble {X̂_k^i} by sampling N_k^i copies of each X_k^i
        - Ensure:
            Σ_i N_k^i = N
            E[N_k^i] = w_k^i / w̄_k
        - Walkers with N_k^i = 0 are removed
        - Extra copies of walkers with N_k^j ≥ 2 replace them

        Note:
            - Use pivotal sampling for resampling
            - For deterministic chaotic systems, perturb walkers after resampling
              (e.g., spherical harmonics perturbations with amplitude 3 × 10^{-3})

    (iii) Simulation:
        - Propagate each walker forward:
            X̂_k^i → X_{k+1}^i
        - Integrate model from t_k to t_{k+1}

End For
```

# Score Function for AI+RES

At each resampling time:
1. Run ensemble forecasts from the emulator:
    - $N$ walkers × $M$ ensemble members
    - Forecast observable: $\hat{A}^{i,j}_T(t_f ,|, X^i_k)$
2.	Define score function as ensemble mean:

$$
\theta(X^i_k) = \frac{1}{M} \sum_{j=1}^M \hat{A}^{i,j}_T(t_f ,|, X^i_k)
$$

## Rescale $\theta$ for robustness:

$$
\tilde{\theta}_k(X^i_k) = \frac{\theta(X^i_k) - \mu_{\theta_k}}{\sigma_{\theta_k}}
$$

with
$\mu_{\theta_k} =$ mean of $\theta$ across all walkers,
$\sigma_{\theta_k} =$ standard deviation of $\theta$ across all walkers.

The splitting function is then:

$$
V_k = C_k \tilde{\theta}_k
$$

# Estimator

For any observable $\psi(X)$:

$$
\mathbb{E}[ \psi(X_k) ] \approx \frac{\bar{w}_{k-1}}{N} \sum_{i=1}^N \psi(X_k^i) , e^{-V_{k-1}(\hat{X}_{k-1}^i)}
$$

This yields an unbiased estimator of the climatological expectation.

# Notes
- The constants $C_k$ control the selection strength.
- Rescaling $\theta$ (or quantile mapping) improves robustness.
- Duplicated walkers separate naturally in stochastic models; perturbations are necessary in deterministic ones.

