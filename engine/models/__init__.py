"""Register interchangeable return generators here.

A registered factory accepts PortfolioConfig and returns a ReturnModel. The
generator does not know about cash flows, metrics, Flask or visualization.
"""

from engine.models.block_bootstrap import JointBlockBootstrap


MODEL_REGISTRY = {
    "block_bootstrap": lambda config: JointBlockBootstrap(config.block_months),
}