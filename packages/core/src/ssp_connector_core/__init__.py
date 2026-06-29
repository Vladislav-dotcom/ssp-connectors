"""Shared primitives for SSP connector snapshot packages."""

from ssp_connector_core.base import BaseConnector
from ssp_connector_core.db import Base, configure_session_factory, get_session_factory

__all__ = [
    "Base",
    "BaseConnector",
    "configure_session_factory",
    "get_session_factory",
]
