"""
iobox provider package.

Exports the provider ABCs (``EmailProvider``, ``CalendarProvider``,
``FileProvider``), the query and resource types, and token storage. Provider
implementations live in ``providers.google`` and ``providers.o365`` and are
built by ``Workspace.from_config``; importing this package never imports an
optional dependency such as O365.
"""

from iobox.providers.base import (
    AttachmentInfo,
    AttendeeInfo,
    CalendarProvider,
    Email,
    EmailData,
    EmailMetadata,
    EmailProvider,
    EmailQuery,
    Event,
    EventQuery,
    File,
    FileProvider,
    FileQuery,
    FilterAction,
    FilterCriteria,
    MissingScopeError,
    Resource,
    ResourceQuery,
)
from iobox.providers.token_store import FilesystemTokenStore, TokenStore

__all__ = [
    # Original email types — unchanged
    "AttachmentInfo",
    "EmailData",
    "EmailMetadata",
    "EmailProvider",
    "EmailQuery",
    "FilterAction",
    "FilterCriteria",
    "MissingScopeError",
    # Workspace resource hierarchy
    "Resource",
    "Email",
    "Event",
    "File",
    "AttendeeInfo",
    # Query types
    "ResourceQuery",
    "EventQuery",
    "FileQuery",
    # Provider ABCs
    "CalendarProvider",
    "FileProvider",
    # Token storage
    "TokenStore",
    "FilesystemTokenStore",
]
