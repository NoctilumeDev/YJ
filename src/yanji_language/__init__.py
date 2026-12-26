"""Optional language tools. Core verification does not import this package."""

from .down import compile_draft, confirm, preview, validate_draft
from .profile import read as read_profile

__all__ = ["read_profile", "compile_draft", "validate_draft", "preview", "confirm",
           "render", "render_both", "ReportError"]


def __getattr__(name):
    # Drafting and confirmation do not depend on result reconciliation.
    if name in {"render", "render_both", "ReportError"}:
        from . import up
        return getattr(up, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))
