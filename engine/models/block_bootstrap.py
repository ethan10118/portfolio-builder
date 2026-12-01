"""Joint non-circular moving-block bootstrap of observed monthly returns."""

import numpy as np

from engine.cashflows import validate_returns
from engine.models.base import ReturnPaths
from engine.portfolio import MAX_RETURN_CELLS


class JointBlockBootstrap:
    model_id = "block_bootstrap"
    version = "1.0"

    def __init__(self, block_months=3):
        if type(block_months) is not int or block_months < 1:
            raise ValueError("Block length must be a positive integer.")
        self.block_months = block_months

    def sample(self, history, horizon, paths, seed):
        values = validate_returns(history)
        if values.ndim != 2:
            raise ValueError("A bootstrap history must be months × assets.")
        observations, assets = values.shape
        if self.block_months > observations:
            raise ValueError("Block length cannot exceed the available history.")
        if type(horizon) is not int or horizon < 1:
            raise ValueError("Future months must be a positive integer.")
        if type(paths) is not int or paths < 1:
            raise ValueError("Path count must be a positive integer.")
        if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
            raise ValueError("Seed must be an integer from 0 to 4294967295.")
        if horizon * paths * assets > MAX_RETURN_CELLS:
            raise ValueError("Simulation exceeds the return-array memory budget.")

        rng = np.random.default_rng(seed)
        result = np.empty((paths, horizon, assets), dtype=float)
        # Every path selects one start row per block. All asset columns share
        # those rows; drawing assets independently would destroy dependence.
        for offset in range(0, horizon, self.block_months):
            block_size = min(self.block_months, horizon - offset)
            starts = rng.integers(0, observations - self.block_months + 1, size=paths)
            rows = starts[:, np.newaxis] + np.arange(block_size)[np.newaxis, :]
            result[:, offset:offset + block_size, :] = values[rows, :]
        return ReturnPaths(result, {
            "id": self.model_id,
            "name": "Joint moving-block bootstrap",
            "version": self.version,
            "block_months": self.block_months,
            "historical_months": observations,
            "horizon_months": horizon,
            "paths": paths,
            "seed": seed,
            "frequency": "monthly",
            "resampling": "Contiguous, non-circular blocks; all assets sampled jointly",
        })
        