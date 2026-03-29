"""Aggregation components for candidate and final findings."""

from .merger import FindingAggregator, build_raw_finding_map

__all__ = ["FindingAggregator", "build_raw_finding_map"]
