"""
Markdown Conversion Module.

This module handles converting email content to markdown format with YAML frontmatter.
"""

import logging
import re
from datetime import datetime
from typing import Any

import html2text
import yaml

logger = logging.getLogger(__name__)


def _to_yaml_safe(value: Any) -> Any:
    """Coerce *value* into types ``yaml.safe_dump`` can represent."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, dict):
        return {str(k): _to_yaml_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_yaml_safe(v) for v in value]
    return str(value)


def dump_frontmatter(frontmatter: dict[str, Any]) -> str:
    """Serialise *frontmatter* as a ``---``-delimited YAML block.

    Uses ``yaml.safe_dump`` so values containing ``:``, ``#``, newlines, or
    YAML-significant words (``yes``, ``null``, ``12345``) are quoted and
    round-trip through ``yaml.safe_load`` unchanged.
    """
    body = yaml.safe_dump(
        _to_yaml_safe(frontmatter),
        sort_keys=True,
        allow_unicode=True,
        default_flow_style=False,
        width=2**31 - 1,  # never fold long values across lines
    )
    return f"---\n{body}---\n\n"


def generate_yaml_frontmatter(email_data: dict[str, Any]) -> str:
    """
    Generate YAML frontmatter from email metadata.

    Args:
        email_data: Dictionary containing email metadata

    Returns:
        str: YAML frontmatter string
    """
    message_id = email_data.get("message_id", "") or email_data.get("id", "")

    frontmatter = {
        "message_id": message_id,
        "thread_id": email_data.get("thread_id") or "",
        "subject": (
            email_data["subject"] if email_data.get("subject") is not None else "No Subject"
        ),
        "from": email_data.get("from") or "Unknown",
        "to": email_data.get("to") or "",
        "date": email_data.get("date") or datetime.now().isoformat(),
        "labels": email_data.get("labels") or [],
        "saved_date": datetime.now().isoformat(),
    }

    # Optional recipient headers — only emitted when present.
    for opt_key in ("cc", "reply_to"):
        if email_data.get(opt_key):
            frontmatter[opt_key] = email_data[opt_key]

    if "attachments" in email_data:
        frontmatter["attachments"] = [
            {
                "filename": attachment.get("filename", ""),
                "mime_type": attachment.get("mime_type", ""),
            }
            for attachment in email_data["attachments"] or []
        ]

    return dump_frontmatter(frontmatter)


def convert_html_to_markdown(html_content: str) -> str:
    """
    Convert HTML content to markdown format.

    Args:
        html_content: HTML content to convert

    Returns:
        str: Markdown content
    """
    h = html2text.HTML2Text()

    h.ignore_links = False
    h.ignore_images = False
    h.ignore_tables = False
    h.ignore_emphasis = False
    h.body_width = 0
    h.unicode_snob = True
    h.mark_code = True
    h.wrap_links = False
    h.protect_links = True
    h.default_image_alt = ""
    h.single_line_break = False

    h.bypass_tables = False
    h.pad_tables = True

    try:
        markdown: str = h.handle(html_content)
        markdown = _clean_email_markdown(markdown)
        return markdown
    except Exception as e:
        logger.warning(f"Error converting HTML to markdown: {e}")
        return strip_html_tags(html_content)


def convert_html_to_text(html_content: str) -> str:
    """
    Convert HTML content to readable plain text (no links, images or emphasis).

    Args:
        html_content: HTML content to convert

    Returns:
        str: Plain text content
    """
    h = html2text.HTML2Text()

    h.ignore_links = True
    h.ignore_images = True
    h.ignore_emphasis = True
    h.body_width = 0
    h.unicode_snob = True
    h.single_line_break = False

    try:
        text: str = h.handle(html_content)
        return _clean_email_markdown(text)
    except Exception as e:
        logger.warning(f"Error converting HTML to text: {e}")
        return strip_html_tags(html_content)


def _clean_email_markdown(markdown_content: str) -> str:
    """
    Clean up common email HTML artifacts in markdown content.

    Args:
        markdown_content: Raw markdown content from html2text

    Returns:
        str: Cleaned markdown content
    """
    markdown_content = markdown_content.replace("\r\n", "\n").replace("\r", "\n")

    lines = markdown_content.split("\n")
    lines = [line.rstrip() for line in lines]
    markdown_content = "\n".join(lines)

    while "\n\n\n" in markdown_content:
        markdown_content = markdown_content.replace("\n\n\n", "\n\n")

    markdown_content = re.sub(r"!\[\]\([^)]*\)", "", markdown_content)
    markdown_content = re.sub(r"\[\s*\]\([^)]*\)", "", markdown_content)
    markdown_content = re.sub(r"^\s*[-=]{3,}\s*$", "---", markdown_content, flags=re.MULTILINE)
    markdown_content = re.sub(r"\]\(<([^>]+)>\)", r"](\1)", markdown_content)

    return markdown_content.strip()


def convert_email_to_markdown(email_data: dict[str, Any]) -> str:
    """
    Convert email data to markdown format with YAML frontmatter.

    Args:
        email_data: Dictionary containing email data and metadata

    Returns:
        str: Markdown content with YAML frontmatter
    """
    try:
        markdown_content = generate_yaml_frontmatter(email_data)

        subject = email_data.get("subject", "No Subject")
        heading = " ".join(str(subject).split()) or "No Subject"
        markdown_content += f"# {heading}\n\n"

        content = email_data.get("body", "") or email_data.get("content", "")
        content_type = email_data.get("content_type", "text/plain")

        if content_type == "text/html":
            markdown_content += convert_html_to_markdown(content)
        else:
            markdown_content += content

        return markdown_content

    except Exception as e:
        logger.error(f"Error converting email to markdown: {e}")
        raise


def convert_thread_to_markdown(messages: list[dict[str, Any]]) -> str:
    """
    Convert a list of thread messages to a combined markdown document.

    Generates a YAML frontmatter block with thread-level metadata, then renders
    each message as a section separated by horizontal rules.

    Args:
        messages: List of email data dicts as returned by get_thread_content()

    Returns:
        str: Combined markdown string with YAML frontmatter
    """
    if not messages:
        return ""

    first = messages[0]
    thread_id = first.get("thread_id", "")
    subject = first.get("subject", "No Subject")
    message_count = len(messages)

    # Collect unique labels across all messages
    all_labels: list[str] = []
    seen: set[str] = set()
    for msg in messages:
        for lbl in msg.get("labels", []):
            if lbl not in seen:
                all_labels.append(lbl)
                seen.add(lbl)

    # Date range
    dates = [msg.get("date", "") for msg in messages if msg.get("date")]
    date_start = dates[0] if dates else ""
    date_end = dates[-1] if len(dates) > 1 else date_start

    # Build YAML frontmatter
    yaml_str = dump_frontmatter(
        {
            "thread_id": thread_id,
            "message_count": message_count,
            "subject": subject,
            "date_start": date_start,
            "date_end": date_end,
            "labels": all_labels,
            "saved_date": datetime.now().isoformat(),
        }
    )

    # Build message sections
    sections = []
    for msg in messages:
        sender = msg.get("from", "Unknown")
        date = msg.get("date", "")
        body = msg.get("body", "")
        content_type = msg.get("content_type", "text/plain")

        section = f"## From: {sender} — {date}\n\n"
        recipients = msg.get("to", "")
        if recipients:
            section += f"**To:** {recipients}\n\n"
        cc = msg.get("cc", "")
        if cc:
            section += f"**Cc:** {cc}\n\n"
        if content_type == "text/html":
            section += convert_html_to_markdown(body)
        else:
            section += body
        sections.append(section)

    return yaml_str + "\n\n---\n\n".join(sections)


def strip_html_tags(html_content: str) -> str:
    """
    Remove HTML tags from content.

    Args:
        html_content: HTML content to strip tags from

    Returns:
        str: Plain text content without HTML tags
    """
    clean_text = re.sub(r"<[^>]*>", "", html_content)

    clean_text = clean_text.replace("&nbsp;", " ")
    clean_text = clean_text.replace("&lt;", "<")
    clean_text = clean_text.replace("&gt;", ">")
    clean_text = clean_text.replace("&amp;", "&")
    clean_text = clean_text.replace("&quot;", '"')
    clean_text = clean_text.replace("&apos;", "'")

    clean_text = re.sub(r"\s+", " ", clean_text)

    return clean_text.strip()


def email_data_to_dict(data: Any) -> dict[str, Any]:
    """Return a copy of provider ``EmailData`` with the sender under ``"from"``.

    Providers store the sender under ``from_`` (``from`` is a Python keyword);
    the Markdown converters, file manager and MCP results use ``from``.
    """
    result = dict(data)
    if "from_" in result and "from" not in result:
        result["from"] = result.pop("from_")
    return result
