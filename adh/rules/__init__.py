"""Pure host guardrails, usable without a contract."""
from adh.rules.boundaries import preflight
from adh.rules.evaluate import evaluate

__all__ = ["evaluate", "preflight"]
