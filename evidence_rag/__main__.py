"""Forward the previous module command to SourceSpan."""
from sourcespan.__main__ import cli, entrypoint, main, serve

__all__ = ["cli", "main", "serve"]

if __name__ == "__main__":
    entrypoint()
