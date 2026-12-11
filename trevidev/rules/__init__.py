"""Pure host guardrails, usable without a contract."""
from trevidev.rules.boundaries import preflight
from trevidev.rules.evaluate import evaluate

__all__ = ["evaluate", "preflight"]
