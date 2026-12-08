"""Check Markdown relative links and heading anchors outside code fences."""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
from collections.abc import Iterator, Sequence
from pathlib import Path

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_REF_DEF_RE = re.compile(
    r"^ {0,3}\[(?!\^)(?:[^\]\\]|\\.)+\]:[ \t]*(?:<([^>\n]+)>|(\S+))"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_IMAGE_INLINE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_INLINE_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_LINK_REF_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
_EDGE_UNDERSCORE_RE = re.compile(r"(?<!\w)_+|_+(?!\w)")


def _fence_state(line: str, fence_char: str, fence_len: int) -> tuple[bool, str, int]:
    """Update fenced code block state and report whether the line is inside a fence."""
    stripped = line.rstrip("\r\n")
    if fence_char:
        close_re = re.compile(
            rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$"
        )
        if close_re.match(stripped):
            return True, "", 0
        return True, fence_char, fence_len

    match = _FENCE_OPEN_RE.match(stripped)
    if match:
        marker = match.group(1)
        info = match.group(2)
        if marker[0] == "`" and "`" in info:
            return False, "", 0
        return True, marker[0], len(marker)
    return False, "", 0


def _strip_heading_markdown(text: str) -> str:
    """Strip inline Markdown syntax from a heading while keeping visible text."""
    cleaned = _IMAGE_INLINE_RE.sub(r"\1", text)
    cleaned = _LINK_INLINE_RE.sub(r"\1", cleaned)
    cleaned = _LINK_REF_RE.sub(r"\1", cleaned)
    cleaned = cleaned.replace("`", "")
    cleaned = _HTML_TAG_RE.sub("", cleaned)
    cleaned = cleaned.replace("*", "").replace("~", "")
    cleaned = _EDGE_UNDERSCORE_RE.sub("", cleaned)
    return cleaned


def github_slug(heading_text: str) -> str:
    """Convert heading text into a GitHub-style anchor slug."""
    plain = _strip_heading_markdown(heading_text).strip().lower()
    kept = "".join(ch for ch in plain if ch.isalnum() or ch in {" ", "-", "_"})
    return kept.replace(" ", "-")


def extract_heading_slugs(path: Path) -> set[str]:
    """Return all GitHub-style heading slugs defined in a Markdown file."""
    content = path.read_text(encoding="utf-8")
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    fence_char = ""
    fence_len = 0

    for raw_line in content.splitlines():
        in_fence, fence_char, fence_len = _fence_state(raw_line, fence_char, fence_len)
        if in_fence:
            continue
        match = _ATX_HEADING_RE.match(raw_line)
        if not match:
            continue
        heading_body = (match.group(2) or "").strip()
        heading_body = re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", heading_body)
        if not heading_body:
            continue
        base = github_slug(heading_body)
        if not base:
            continue
        seen = counts.get(base, 0)
        counts[base] = seen + 1
        slug = base if seen == 0 else f"{base}-{seen}"
        slugs.add(slug)

    return slugs


def _find_code_span_end(line: str, start: int) -> int | None:
    """Return index after closing backticks if a code span starts at start, else None."""
    tick_end = start
    while tick_end < len(line) and line[tick_end] == "`":
        tick_end += 1
    tick_len = tick_end - start
    pos = tick_end
    while pos < len(line):
        if line[pos] == "`":
            close_end = pos
            while close_end < len(line) and line[close_end] == "`":
                close_end += 1
            if close_end - pos == tick_len:
                return close_end
            pos = close_end
        else:
            pos += 1
    return None


def _parse_paren_target(line: str, open_paren: int) -> tuple[str, int] | None:
    """Parse the link target inside (...) starting at open_paren."""
    i = open_paren + 1
    n = len(line)
    while i < n and line[i] in " \t":
        i += 1
    if i >= n:
        return None
    if line[i] == ")":
        return "", i + 1
    if line[i] == "<":
        i += 1
        start = i
        while i < n and line[i] != ">":
            if line[i] == "\\" and i + 1 < n:
                i += 2
            else:
                i += 1
        if i >= n:
            return None
        target = line[start:i]
        i += 1
        while i < n and line[i] != ")":
            i += 1
        return (target, i + 1) if i < n else None

    start = i
    depth = 1
    target_end: int | None = None
    while i < n and depth > 0:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                if target_end is None:
                    target_end = i
                return line[start:target_end], i + 1
        elif ch in " \t" and target_end is None:
            target_end = i
        i += 1
    return None


def _iter_line_targets(line: str) -> Iterator[str]:
    """Yield inline link/image targets and reference definition targets from one line."""
    ref_match = _REF_DEF_RE.match(line)
    if ref_match:
        yield (ref_match.group(1) or ref_match.group(2) or "").strip()
        return

    brackets: list[int] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "`":
            code_end = _find_code_span_end(line, i)
            if code_end is not None:
                i = code_end
                continue
        if ch == "[":
            brackets.append(i)
            i += 1
            continue
        if ch == "]" and brackets:
            brackets.pop()
            if i + 1 < n and line[i + 1] == "(":
                parsed = _parse_paren_target(line, i + 1)
                if parsed is not None:
                    target, next_i = parsed
                    yield target.strip()
                    i = next_i
                    continue
        i += 1


def _validate_target(
    source_file: Path,
    line_no: int,
    target: str,
    repo_root: Path,
    slug_cache: dict[Path, set[str]],
) -> str | None:
    """Validate a single link target; return an error message or None if valid."""
    if not target:
        return f"{source_file}:{line_no}: empty link target"
    if _SCHEME_RE.match(target):
        return None

    before_frag, hash_sep, fragment = target.partition("#")
    raw_path, _, _query = before_frag.partition("?")
    path_str = urllib.parse.unquote(raw_path)

    if not path_str:
        target_path = source_file
    elif path_str.startswith("/"):
        target_path = repo_root / path_str.lstrip("/")
    else:
        target_path = source_file.parent / path_str

    if not target_path.exists():
        return f"{source_file}:{line_no}: broken link '{target}' (target does not exist: {target_path})"

    if hash_sep:
        resolved = target_path.resolve()
        if resolved.is_file() and (
            not path_str or resolved.suffix.lower() in {".md", ".markdown"}
        ):
            if resolved not in slug_cache:
                slug_cache[resolved] = extract_heading_slugs(resolved)
            if not fragment or fragment not in slug_cache[resolved]:
                return f"{source_file}:{line_no}: broken anchor '#{fragment}' in '{target}'"

    return None


def check_files(paths: Sequence[Path], repo_root: Path | None = None) -> int:
    """Check Markdown links in all given files; return 0 on success, 1 on broken links, 2 on error."""
    if not paths:
        print("error: no Markdown files provided", file=sys.stderr)
        return 2

    missing = [path for path in paths if not path.is_file()]
    if missing:
        for path in missing:
            print(f"error: Markdown file not found: {path}", file=sys.stderr)
        return 2

    root = (repo_root if repo_root is not None else Path.cwd()).resolve()
    slug_cache: dict[Path, set[str]] = {}
    errors: list[str] = []

    for source_file in paths:
        resolved_source = source_file.resolve()
        if resolved_source not in slug_cache:
            slug_cache[resolved_source] = extract_heading_slugs(resolved_source)

        fence_char = ""
        fence_len = 0
        lines = source_file.read_text(encoding="utf-8").splitlines()
        for line_no, raw_line in enumerate(lines, start=1):
            in_fence, fence_char, fence_len = _fence_state(
                raw_line, fence_char, fence_len
            )
            if in_fence:
                continue
            for target in _iter_line_targets(raw_line):
                err = _validate_target(source_file, line_no, target, root, slug_cache)
                if err is not None:
                    errors.append(err)

    for err in errors:
        print(err)

    return 1 if errors else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and run Markdown link checking."""
    parser = argparse.ArgumentParser(
        description="Check relative links and heading anchors in Markdown files.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Markdown files to check",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    paths = [Path(str(item)) for item in args.files]
    return check_files(paths)


if __name__ == "__main__":
    raise SystemExit(main())
