"""Safe, workspace-confined OpenDocument Text generation."""
from __future__ import annotations

import hashlib
import os
import re
import zipfile
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree
from xml.sax.saxutils import escape


ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
MAX_DOCUMENT_BYTES = 50_000


def _validate_document_text(content: str) -> None:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Document content must be non-empty text.")
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_DOCUMENT_BYTES:
        raise ValueError("Document content exceeds the 50 KB limit.")
    if any(
        (ord(char) < 32 and char not in "\\t\\n\\r")
        or 0xD800 <= ord(char) <= 0xDFFF
        or ord(char) in {0xFFFE, 0xFFFF}
        for char in content
    ):
        raise ValueError("Document content contains characters that are not valid in XML 1.0.")


def _inline_markup(value: str) -> str:
    """Escape all user text; recognise only bounded **bold** spans."""
    parts = re.split(r"(\\*\\*[^*\\n]{1,500}\\*\\*)", value)
    rendered = []
    for part in parts:
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            rendered.append(
                '<text:span text:style-name="Strong">' + escape(part[2:-2]) + "</text:span>"
            )
        else:
            rendered.append(escape(part))
    return "".join(rendered)


def _document_xml(content: str) -> bytes:
    blocks = []
    for raw_line in content.splitlines() or [content]:
        line = raw_line.strip()
        if not line:
            blocks.append("<text:p/>")
        elif line.startswith("# "):
            blocks.append(
                '<text:h text:outline-level="1" text:style-name="Title">'
                + _inline_markup(line[2:]) + "</text:h>"
            )
        elif line.startswith("## "):
            blocks.append(
                '<text:h text:outline-level="2" text:style-name="Heading1">'
                + _inline_markup(line[3:]) + "</text:h>"
            )
        elif line.startswith("### "):
            blocks.append(
                '<text:h text:outline-level="3" text:style-name="Heading2">'
                + _inline_markup(line[4:]) + "</text:h>"
            )
        elif line.startswith(("- ", "* ")):
            blocks.append(
                '<text:p text:style-name="Bullet">• '
                + _inline_markup(line[2:]) + "</text:p>"
            )
        elif re.match(r"^[0-9]{1,3}\\.\\s+", line):
            blocks.append(
                '<text:p text:style-name="Numbered">'
                + _inline_markup(line) + "</text:p>"
            )
        else:
            blocks.append("<text:p>" + _inline_markup(line) + "</text:p>")

    source = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'office:version="1.2">'
        '<office:automatic-styles>'
        '<style:style style:name="Title" style:family="paragraph">'
        '<style:text-properties fo:font-size="24pt" fo:font-weight="bold"/>'
        '<style:paragraph-properties fo:margin-bottom="10pt"/>'
        '</style:style>'
        '<style:style style:name="Heading1" style:family="paragraph">'
        '<style:text-properties fo:font-size="16pt" fo:font-weight="bold"/>'
        '<style:paragraph-properties fo:margin-top="12pt" fo:margin-bottom="5pt"/>'
        '</style:style>'
        '<style:style style:name="Heading2" style:family="paragraph">'
        '<style:text-properties fo:font-size="13pt" fo:font-weight="bold"/>'
        '<style:paragraph-properties fo:margin-top="9pt" fo:margin-bottom="4pt"/>'
        '</style:style>'
        '<style:style style:name="Bullet" style:family="paragraph">'
        '<style:paragraph-properties fo:margin-left="18pt" fo:text-indent="-12pt"/>'
        '</style:style>'
        '<style:style style:name="Numbered" style:family="paragraph">'
        '<style:paragraph-properties fo:margin-left="18pt"/>'
        '</style:style>'
        '<style:style style:name="Strong" style:family="text">'
        '<style:text-properties fo:font-weight="bold"/>'
        '</style:style>'
        '</office:automatic-styles>'
        '<office:body><office:text>' + "".join(blocks)
        + '</office:text></office:body></office:document-content>'
    )
    return source.encode("utf-8")


def _manifest_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<manifest:manifest '
        'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.2">'
        '<manifest:file-entry manifest:full-path="/" '
        'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        '<manifest:file-entry manifest:full-path="content.xml" '
        'manifest:media-type="text/xml"/>'
        '</manifest:manifest>'
    ).encode("utf-8")


def _verify_package(path: Path, expected_content: bytes) -> None:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            names = set(archive.namelist())
            if not {"mimetype", "content.xml", "META-INF/manifest.xml"}.issubset(names):
                raise ValueError("The generated ODT package is missing required files.")
            if archive.read("mimetype") != ODT_MIMETYPE.encode("ascii"):
                raise ValueError("The generated ODT package has an invalid mimetype.")
            content_xml = archive.read("content.xml")
            if content_xml != expected_content:
                raise ValueError("The generated ODT content did not match the requested text.")
            ElementTree.fromstring(content_xml)
            ElementTree.fromstring(archive.read("META-INF/manifest.xml"))
            bad_member = archive.testzip()
            if bad_member is not None:
                raise ValueError("The generated ODT package failed its integrity check.")
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError("The generated ODT package could not be verified.") from exc


def create_verified_odt(root: Path, filename: str, content: str) -> dict:
    """Create a verified ODT in root/documents without replacing existing files."""
    root = Path(root).resolve()
    if (
        not isinstance(filename, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\\.odt", filename)
    ):
        raise ValueError("Document filename must be a simple .odt filename.")
    _validate_document_text(content)

    folder_candidate = root / "documents"
    if folder_candidate.is_symlink():
        raise ValueError("The workspace documents folder cannot be a symbolic link.")
    folder_candidate.mkdir(parents=True, exist_ok=True)
    folder = folder_candidate.resolve()
    try:
        folder.relative_to(root)
    except ValueError as exc:
        raise ValueError("The workspace documents folder escaped its approved root.") from exc

    target = folder / filename
    if target.is_symlink():
        raise ValueError("A workspace document cannot be a symbolic link.")
    temporary = folder / ("." + filename + "." + uuid4().hex + ".tmp")
    document_content = _document_xml(content)
    try:
        with zipfile.ZipFile(temporary, "x") as archive:
            archive.writestr("mimetype", ODT_MIMETYPE, compress_type=zipfile.ZIP_STORED)
            archive.writestr("content.xml", document_content, compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr("META-INF/manifest.xml", _manifest_xml(), compress_type=zipfile.ZIP_DEFLATED)
        descriptor = os.open(temporary, os.O_RDWR)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        _verify_package(temporary, document_content)
        data = temporary.read_bytes()
        os.link(temporary, target)
        temporary.unlink()
        return {
            "tool": "workspace.create_document",
            "path": "documents/" + filename,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "created": True,
            "format": "ODT",
        }
    finally:
        temporary.unlink(missing_ok=True)
