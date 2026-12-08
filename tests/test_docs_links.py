"""Tests for scripts/docs_links.py."""

from __future__ import annotations

from pathlib import Path

import docs_links
import pytest


def test_no_files_returns_two() -> None:
    """Invoking docs_links without files returns exit code 2."""
    assert docs_links.main([]) == 2


def test_missing_input_file_returns_two(tmp_path: Path) -> None:
    """A missing input Markdown file returns exit code 2."""
    missing = tmp_path / "missing.md"
    assert docs_links.main([str(missing)]) == 2


def test_good_relative_link_and_image_pass(tmp_path: Path) -> None:
    """Valid relative file, image, and reference links pass with exit code 0."""
    target = tmp_path / "docs" / "guide.md"
    target.parent.mkdir(parents=True)
    target.write_text("# Guide\n", encoding="utf-8")

    img = tmp_path / "docs" / "diagram.png"
    img.write_bytes(b"png")

    index = tmp_path / "index.md"
    index.write_text(
        (
            "# Index\n\n"
            "Read the [guide](docs/guide.md) and see ![diagram](docs/diagram.png).\n\n"
            "See also [ref-guide].\n\n"
            "[ref-guide]: docs/guide.md\n"
        ),
        encoding="utf-8",
    )

    assert docs_links.main([str(index)]) == 0


def test_root_relative_link_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A /path link resolves relative to the repository root (cwd)."""
    monkeypatch.chdir(tmp_path)
    sub = tmp_path / "nested"
    sub.mkdir()
    root_doc = tmp_path / "TOP.md"
    root_doc.write_text("# Top\n", encoding="utf-8")

    child = sub / "child.md"
    child.write_text("[top](/TOP.md)\n", encoding="utf-8")

    assert docs_links.main([str(child)]) == 0


def test_broken_relative_link_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Broken relative links fail with exit code 1 and report file:line: message."""
    doc = tmp_path / "doc.md"
    doc.write_text("# Title\n\nSee [missing](no-such-file.md).\n", encoding="utf-8")

    rc = docs_links.main([str(doc)])
    out = capsys.readouterr().out

    assert rc == 1
    assert f"{doc}:3:" in out
    assert "no-such-file.md" in out


def test_good_and_bad_anchors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Valid same-file and cross-file anchors pass; bad anchors fail."""
    other = tmp_path / "other.md"
    other.write_text("# Other Page\n\n## `schema_check` Usage\n", encoding="utf-8")

    good = tmp_path / "good.md"
    good.write_text(
        "# Main Title\n\nJump to [local](#main-title) or [remote](other.md#schema_check-usage).\n",
        encoding="utf-8",
    )
    assert docs_links.main([str(good)]) == 0

    bad = tmp_path / "bad.md"
    bad.write_text(
        "# Main Title\n\nBroken [local](#missing-heading) and [remote](other.md#nope).\n",
        encoding="utf-8",
    )
    rc = docs_links.main([str(bad)])
    out = capsys.readouterr().out

    assert rc == 1
    assert f"{bad}:3:" in out
    assert "#missing-heading" in out
    assert "#nope" in out


def test_links_inside_code_fence_ignored(tmp_path: Path) -> None:
    """Links inside backtick and tilde code fences are ignored."""
    doc = tmp_path / "fences.md"
    doc.write_text(
        (
            "# Fences\n\n"
            "```markdown\n"
            "[broken](does-not-exist.md)\n"
            "[bad-ref]: also-missing.md\n"
            "```\n\n"
            "~~~\n"
            "![broken-img](missing.png)\n"
            "~~~\n\n"
            "Inline `[code](not-checked.md)` is also ignored.\n"
        ),
        encoding="utf-8",
    )

    assert docs_links.main([str(doc)]) == 0


def test_external_urls_ignored(tmp_path: Path) -> None:
    """Links with external URL schemes (http, https, mailto) are ignored."""
    doc = tmp_path / "external.md"
    doc.write_text(
        (
            "# External\n\n"
            "- [HTTPS](https://example.com/nope)\n"
            "- [HTTP](http://example.com/nope)\n"
            "- [Email](mailto:team@example.com)\n"
            "- [Spec][spec-link]\n\n"
            "[spec-link]: https://json-schema.org/draft/2020-12/schema\n"
        ),
        encoding="utf-8",
    )

    assert docs_links.main([str(doc)]) == 0
