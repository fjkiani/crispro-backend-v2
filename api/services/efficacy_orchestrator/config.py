"""
Configuration for efficacy orchestrator.

Includes confidence threshold and other configurable parameters.
"""
import os


# Confidence threshold for drug predictions
# Predictions below this threshold will be filtered out
# Can be overridden via environment variable EFFICACY_MIN_CONFIDENCE
MIN_CONFIDENCE_THRESHOLD = float(os.getenv("EFFICACY_MIN_CONFIDENCE", "0.30"))
