"""Filesystem confinement for MCP tools.

Every path a tool reads or writes must resolve inside the MCP root
(``IOBOX_MCP_ROOT``, default ``~/iobox``). The iobox home (tokens, configs) and
the Google OAuth client file are always refused, even inside the root.
"""

from __future__ import annotations

import os
from pathlib import Path

from iobox.mcp_server._core import ToolInputError
from iobox.processing.file_manager import create_output_directory


class PathNotAllowedError(ToolInputError):
    """A filesystem path supplied to a tool falls outside the MCP root."""


_DEFAULT_MCP_ROOT = "~/iobox"


def _real(path: str | Path) -> Path:
    return Path(os.path.realpath(os.path.expanduser(str(path))))


def _mcp_root() -> Path:
    """Return the resolved directory every MCP filesystem path is confined to (created)."""
    raw = os.environ.get("IOBOX_MCP_ROOT", "").strip() or _DEFAULT_MCP_ROOT
    root = _real(raw)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _denied_paths() -> tuple[list[Path], list[Path]]:
    """Return (denied directories, denied files) holding credentials or tokens."""
    import iobox.space_config as sc

    return [_real(sc.IOBOX_HOME)], [_real(sc.google_client_secrets_file())]


def _confine_path(path: str | None, *, purpose: str = "path") -> Path:
    """Resolve *path* inside the MCP root, or raise ``PathNotAllowedError``.

    Relative paths resolve under the root; absolute (and ``~``) paths must
    resolve inside it. Symlinks are resolved first so a link inside the root
    can't point outside it.
    """
    root = _mcp_root()
    raw = (path or "").strip() or "."
    expanded = os.path.expanduser(raw)
    resolved = _real(expanded if os.path.isabs(expanded) else os.path.join(root, expanded))

    if resolved != root and not resolved.is_relative_to(root):
        raise PathNotAllowedError(
            f"{purpose} {raw!r} is outside the iobox MCP root {str(root)!r}. "
            "Use a path inside it (relative paths resolve under it), or set "
            "IOBOX_MCP_ROOT to change it."
        )
    denied_dirs, denied_files = _denied_paths()
    if any(resolved == d or resolved.is_relative_to(d) for d in denied_dirs) or (
        resolved in denied_files
    ):
        raise PathNotAllowedError(f"{purpose} {raw!r} points at iobox credentials or tokens.")
    return resolved


def _confine_existing_file(path: str, *, purpose: str) -> Path:
    """Confine *path* and require it to be an existing regular file."""
    resolved = _confine_path(path, purpose=purpose)
    if not resolved.is_file():
        raise PathNotAllowedError(f"{purpose} not found or not a regular file: {path!r}")
    return resolved


def _confine_output_dir(output_dir: str | None) -> str:
    """Confine and create an output directory; return it as a string."""
    return create_output_directory(str(_confine_path(output_dir, purpose="output_dir")))


def _confine_attachments(attachments: list[str] | None) -> list[str] | None:
    """Confine each outgoing attachment path; return the resolved paths."""
    if not attachments:
        return attachments
    return [str(_confine_existing_file(fp, purpose="Attachment")) for fp in attachments]


def _write_new_file(path: Path, data: bytes) -> None:
    """Write *data* to *path*, refusing to overwrite anything (``O_EXCL`` also refuses symlinks)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise PathNotAllowedError(
            f"Refusing to overwrite existing file {str(path)!r}; choose a new output_path."
        ) from None


def _write_text(directory: str, filename: str, text: str) -> str:
    """Write *text* to ``directory/filename`` after confining it; return the path."""
    filepath = str(_confine_path(os.path.join(directory, filename), purpose="output file"))
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(text)
    return filepath
