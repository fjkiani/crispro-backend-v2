"""Variant coordinate resolution services."""

from .myvariant_resolver import (  # noqa: F401
    MYVARIANT_QUERY_URL,
    ResolutionError,
    normalise_protein_change,
    resolve_hgvs_p,
    resolve_mutations,
)
