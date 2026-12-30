"""DataStack Secure FastAPI Backend package (Milestone 10)."""

from __future__ import annotations

__all__ = ["create_app"]


def create_app(*args, **kwargs):
    """Lazy wrapper around ``datastack.api.app.create_app`` (avoids eager imports)."""
    from datastack.api.app import create_app as _create_app

    return _create_app(*args, **kwargs)
