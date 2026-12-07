"""Validated web suite and profile contracts."""

from testforge.web_suites.loader import SuiteLoadError, load_suite
from testforge.web_suites.models import WebSuite
from testforge.web_suites.profiles import (
    ProfileLoadError,
    WebProfile,
    load_named_profile,
    load_profile,
)

__all__ = [
    "ProfileLoadError",
    "SuiteLoadError",
    "WebProfile",
    "WebSuite",
    "load_named_profile",
    "load_profile",
    "load_suite",
]
