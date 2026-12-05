"""MkDocs hooks for the documentation site (ADR-0012).

- Every ADR in ``doc/adr/`` is added to the navigation, so a new ADR needs no edit here.
- A page whose Markdown is ``<!-- include: FILE -->`` shows that file from the repository
  root (the contributing guide, the code of conduct), with its links made to work.
- Relative links that leave ``doc/`` (the ADRs link to ``../../README.md``) point to the
  file on GitHub instead; accepted ADRs are not edited for the site.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "doc"
GITHUB = "https://github.com/gardeman/pooltrace"
INCLUDE = re.compile(r"^<!-- include: (?P<file>[\w./-]+) -->\s*$", re.MULTILINE)
LINK = re.compile(r"(?P<head>\]\()(?P<target>[^)\s]+)(?P<tail>\))")
ADR_SECTION = "Architecture decisions"
ADR_LIST = "<!-- adr-list -->"
FRONT_MATTER = re.compile(r"^---\n(?P<body>.*?)\n---\n", re.DOTALL)


def on_config(config: Any, **_: Any) -> Any:
    """Add every ADR, in number order, to the "Architecture decisions" section."""
    for entry in config["nav"]:
        if isinstance(entry, dict) and ADR_SECTION in entry:
            pages = entry[ADR_SECTION]
            for adr in sorted((DOCS / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
                pages.append(f"adr/{adr.name}")
    return config


def on_page_markdown(markdown: str, page: Any, **_: Any) -> str:
    page_dir = (DOCS / page.file.src_uri).parent
    markdown = markdown.replace(ADR_LIST, _adr_table())
    included = INCLUDE.search(markdown)
    if included:
        source = ROOT / included["file"]
        text = source.read_text()
        return LINK.sub(lambda m: _relink(m, source.parent, page_dir), text)
    return LINK.sub(lambda m: _relink(m, page_dir, page_dir), markdown)


def _relink(match: re.Match[str], base: Path, page_dir: Path) -> str:
    """The link resolved from ``base``: relative if it lands in ``doc/``, else on GitHub."""
    target = match["target"]
    if re.match(r"^[a-z]+:|^#|^/", target):
        return match[0]
    path, _, anchor = target.partition("#")
    resolved = Path(posixpath.normpath((base / path).as_posix()))
    fragment = f"#{anchor}" if anchor else ""
    if resolved.is_relative_to(DOCS) and resolved.is_file():
        relative = posixpath.relpath(resolved.as_posix(), page_dir.as_posix())
        return f"{match['head']}{relative}{fragment}{match['tail']}"
    if resolved.is_relative_to(ROOT) and resolved.exists():
        kind = "tree" if resolved.is_dir() else "blob"
        url = f"{GITHUB}/{kind}/main/{resolved.relative_to(ROOT).as_posix()}"
        return f"{match['head']}{url}{fragment}{match['tail']}"
    return match[0]


def _adr_table() -> str:
    """A table of every ADR with its status and date, from the ADRs' front matter."""
    rows = ["| ADR | Title | Status | Date |", "| --- | --- | --- | --- |"]
    for adr in sorted((DOCS / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
        found = FRONT_MATTER.match(adr.read_text())
        fields = dict(
            line.split(": ", 1) for line in (found["body"] if found else "").splitlines()
            if ": " in line and not line.startswith((" ", "-"))
        )  # fmt: skip
        number = adr.name[:4]
        title = fields.get("title", adr.stem)
        rows.append(
            f"| [{number}](adr/{adr.name}) | {title} | {fields.get('status', '')} | "
            f"{fields.get('date', '')} |"
        )
    return "\n".join(rows)
