"""Return-model interface; contributions and rebalancing belong to the ledger."""

from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class ReturnPaths:
    returns: np.ndarray
    metadata: dict


class ReturnModel(Protocol):
    def sample(self, history: np.ndarray, horizon: int, paths: int, seed: int) -> ReturnPaths:
        """Return simple returns with shape paths × months × assets."""
        ...