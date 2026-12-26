"""Compatibility imports for existing SourceSpan clients."""
import sys

from sourcespan import __version__, contracts, demo, http, indexing, providers, retrieval, service, store

# Keep class and exception identity across imports from either package.
for _module in (contracts, demo, http, indexing, providers, retrieval, service, store):
    sys.modules[f"{__name__}.{_module.__name__.split('.')[-1]}"] = _module
