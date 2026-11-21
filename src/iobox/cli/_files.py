"""``iobox files`` — cloud files (Google Drive, OneDrive) across a workspace."""

from __future__ import annotations

import typer

from iobox.cli._common import (
    HelpFirstGroup,
    check_slot_name,
    confirm,
    fail,
    format_datetime,
    gate,
    get_workspace,
    max_option,
    output_option,
    pick_slot,
    provider_option,
    warn_slot_errors,
    write_markdown,
    yes_option,
)
from iobox.providers.base import FileQuery
from iobox.utils import resource_filename

app = typer.Typer(help="Cloud files.", cls=HelpFirstGroup, no_args_is_help=True)


@app.callback()
def _files_callback(ctx: typer.Context) -> None:
    """Cloud files."""
    gate(ctx, "files")


@app.command("list")
def files_list(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search text"),
    max_results: int = max_option(20),
    provider: str | None = provider_option(),
) -> None:
    """Search files in every drive in the workspace (or one with --provider)."""
    ws = get_workspace(ctx)
    providers = check_slot_name(ws, "file", provider)
    files = ws.list_files(FileQuery(text=query, max_results=max_results), providers=providers)
    warn_slot_errors(ws)

    if not files:
        typer.echo("No files found.")
        return
    typer.echo(f"{'Name':<40} {'Modified':<17} {'Type':<30} {'Account'}")
    typer.echo("-" * 100)
    for f in files:
        typer.echo(
            f"{(f.get('name') or '')[:40]:<40} "
            f"{format_datetime(f.get('modified_at')):<17} "
            f"{(f.get('mime_type') or '')[:30]:<30} "
            f"{f.get('slot', '')}"
        )
        typer.echo(f"{'':<4}id: {f.get('id', '')}")


@app.command("get")
def files_get(
    ctx: typer.Context,
    file_id: str = typer.Argument(..., help="File ID"),
    provider: str | None = provider_option(),
) -> None:
    """Print file metadata as Markdown."""
    from iobox.processing.markdown import convert_file_to_markdown

    slot = pick_slot(get_workspace(ctx), "file", provider, "files get")
    try:
        file = slot.provider.get_file(file_id)
    except Exception as exc:
        fail(str(exc))
    typer.echo(convert_file_to_markdown(file))


@app.command("save")
def files_save(
    ctx: typer.Context,
    file_id: str = typer.Argument(..., help="File ID"),
    output: str = output_option(),
    provider: str | None = provider_option(),
) -> None:
    """Save file metadata as a Markdown file."""
    from iobox.processing.markdown import convert_file_to_markdown

    slot = pick_slot(get_workspace(ctx), "file", provider, "files save")
    try:
        file = slot.provider.get_file(file_id)
    except Exception as exc:
        fail(str(exc))
    filename = resource_filename(file.get("name"), file.get("id") or file_id, "file")
    path = write_markdown(output, filename, convert_file_to_markdown(file))
    typer.echo(f"Saved to {path}")


@app.command("upload")
def files_upload(
    ctx: typer.Context,
    local_path: str = typer.Argument(..., help="Local file to upload"),
    parent_id: str | None = typer.Option(None, "--parent-id", help="Parent folder ID"),
    name: str | None = typer.Option(None, "--name", help="Name in the drive (default: file name)"),
    provider: str | None = provider_option(),
) -> None:
    """Upload a local file."""
    slot = pick_slot(get_workspace(ctx), "file", provider, "files upload")
    try:
        file = slot.provider.upload_file(local_path, parent_id=parent_id, name=name)
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"Uploaded '{file['name']}' to {slot.name} (id: {file['id']})")


@app.command("delete")
def files_delete(
    ctx: typer.Context,
    file_id: str = typer.Argument(..., help="File ID"),
    permanent: bool = typer.Option(False, "--permanent", help="Delete permanently (skip trash)"),
    yes: bool = yes_option(),
    provider: str | None = provider_option(),
) -> None:
    """Delete a file (to the trash by default; OneDrive deletes are always permanent)."""
    slot = pick_slot(get_workspace(ctx), "file", provider, "files delete")
    action = "Permanently delete" if permanent else "Trash"
    confirm(f"{action} file '{file_id}' on {slot.name}?", yes)
    try:
        slot.provider.delete_file(file_id, permanent=permanent)
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"{'Permanently deleted' if permanent else 'Moved to trash'}: '{file_id}'.")


@app.command("mkdir")
def files_mkdir(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Folder name"),
    parent_id: str | None = typer.Option(None, "--parent-id", help="Parent folder ID"),
    provider: str | None = provider_option(),
) -> None:
    """Create a folder."""
    slot = pick_slot(get_workspace(ctx), "file", provider, "files mkdir")
    try:
        folder = slot.provider.create_folder(name, parent_id=parent_id)
    except Exception as exc:
        fail(str(exc))
    typer.echo(f"Created folder '{folder['name']}' on {slot.name} (id: {folder['id']})")
