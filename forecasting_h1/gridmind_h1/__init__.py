"""GridMind's H1 baseline. Importing this module does not train any model."""
from .pipeline import H1Forecaster, read_history, evaluate

__all__ = ['H1Forecaster', 'read_history', 'evaluate']
