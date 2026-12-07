# Processing

`iobox.processing` turns resources into something useful: Markdown files, Claude-written summaries, and a local semantic search index.

## Markdown

### Events and files

```python
from iobox.processing.markdown import convert_event_to_markdown, convert_file_to_markdown

md = convert_event_to_markdown(event)   # YAML frontmatter + description
md = convert_file_to_markdown(file)     # YAML frontmatter + content (if fetched)
```

`convert_resource_to_markdown(resource)` dispatches on `resource["resource_type"]`. Email resources from `Workspace.search()` are accepted too: `title`, `from_`, `created_at` and list recipients are mapped to the email converter's `subject`, `from`, `date` and comma-joined `to`/`cc`.

### Email

```python
from iobox.processing.markdown_converter import (
    convert_email_to_markdown,
    convert_thread_to_markdown,
    email_data_to_dict,
)
from iobox.processing.file_manager import download_email_attachments, save_email_to_markdown

provider = ws.slot("email", "you-gmail").provider
data = email_data_to_dict(provider.get_email_content(message_id, preferred_content_type="text/html"))
# email_data_to_dict copies EmailData with the sender under "from" (the converters expect it)

md = convert_email_to_markdown(data)
path = save_email_to_markdown(data, md, "./emails")   # dedup-safe filename, returns path

result = download_email_attachments(
    data, "./emails", provider.download_attachment,
    attachment_filters=["pdf"],                     # optional; include_inline=False by default
)
# {"downloaded_count": ..., "skipped_count": ..., "errors": [...],
#  "saved": [{"filename", "path", "inline", "mime_type", "size"}, ...]}
```

`download_email_attachments(email_data, output_dir, download_fn, attachment_filters=None, include_inline=False)` takes the provider's `download_attachment` method as `download_fn`, so it works for Gmail and Outlook alike.

`convert_thread_to_markdown(messages)` renders a list of messages (from `get_thread`) as one document. HTML bodies are converted to Markdown, with trailing whitespace, runs of blank lines and empty image/link placeholders removed.

Formats are described in [Output format](../reference/output-format.md).

### Incremental sync

`iobox.processing.file_manager.SyncState` records, per output directory, the query, the start of the last complete run, and the IDs already saved, so repeated exports fetch only new messages — the mechanism behind `iobox email save --sync` and `save_emails_by_query(sync=True)`. `iobox.processing.batch_save.save_emails_matching(ws, query, output_dir, …)` runs the whole search-and-save across a workspace. The state file (`.iobox-sync.json`) is written atomically; if it is ever unreadable, `load()` logs a warning and returns `False`, so the next run does a full sync instead of failing.

## Summaries

Requires `pip install 'iobox[ai]'` and `ANTHROPIC_API_KEY`.

```python
from iobox.processing.summarize import summarize, summarize_batch

print(summarize(event))
summaries = summarize_batch(ws.search("Henderson"), max_workers=5)
```

| Function | Returns | Notes |
|---|---|---|
| `summarize(resource, *, model, max_tokens, api_key)` | `str` | Prompt is tailored to the resource type |
| `summarize_batch(resources, *, model, max_tokens, max_workers=5, api_key)` | `list[str]` | Parallel; failures log a warning and return `""` |

The default model is a small, fast Claude model; pass `model=` to override.

## Semantic search

Requires `pip install 'iobox[semantic]'` (installs `sqlite-vec` and `openai`). Builds a local SQLite index per workspace (with `sqlite-vec` acceleration when available) at `~/.iobox/indexes/WORKSPACE/index.db`.

```python
from iobox.processing.embed import embed_resources, semantic_search, get_backend

backend = get_backend("openai")      # "openai" | "voyage" | "local"
resources = ws.search("", types=["email", "event", "file"], max_results_per_type=200)

n = embed_resources(resources, workspace="personal", backend=backend)   # skips unchanged items
hits = semantic_search("plans for the kitchen renovation", workspace="personal",
                       top_k=5, backend=backend)
# [{"id": ..., "resource_type": "email", "provider_id": "gmail", "score": 0.82}, ...]
```

| Backend | Model | Dimensions | Needs |
|---|---|---|---|
| `openai` *(default)* | `text-embedding-3-small` | 1536 | `OPENAI_API_KEY` |
| `voyage` | `voyage-3-lite` | 512 | `VOYAGE_API_KEY` and `pip install voyageai` |
| `local` | `all-MiniLM-L6-v2` | 384 | `pip install sentence-transformers`; runs offline |

Results are stubs (`id`, `resource_type`, `provider_id`, `score`) — fetch the full resource from its provider. `score` is cosine similarity clamped to 0–1 (higher is closer), and is the same whether or not `sqlite-vec` is installed. The MCP tool `semantic_search_workspace` queries the same index.

**One backend per index.** Each index records the backend, model and vector size it was built with (the size is taken from the first embedding stored, not the table above). Using a different backend or model — for indexing or querying — raises `IndexMismatchError` rather than mixing incomparable vectors. To switch, rebuild explicitly:

```python
embed_resources(resources, workspace="personal", backend=get_backend("local"), rebuild=True)
```

`rebuild=True` discards every existing entry, so pass the full set of resources you want indexed. Indexes created by older iobox versions are upgraded in place on first open; their entries are re-embedded the next time you run `embed_resources`.
