"""Safe, workspace-confined OpenDocument Text generation.

The first production format is deliberately dependency-free ODT. Files are
built and verified in a private temporary file, then linked into place without
overwriting an existing document.
"""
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
        (ord(char) < 32 and char not in "\t\n\r")
        or 0xD800 <= ord(char) <= 0xDFFF
        or ord(char) in {0xFFFE, 0xFFFF}
        for char in content
    ):
        raise ValueError("Document content contains characters that are not valid in XML 1.0.")


def _document_xml(content: str) -> bytes:
    paragraphs = "".join(
        "<text:p>" + escape(line) + "</text:p>"
        for line in (content.splitlines() or [content])
    )
    source = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'office:version="1.2"><office:body><office:text>'
        + paragraphs + '</office:text></office:body></office:document-content>'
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
        'manifest:media-type="text/xml"/></manifest:manifest>'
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
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", filename)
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
    created = False
    try:
        with zipfile.ZipFile(temporary, "x") as archive:
            archive.writestr("mimetype", ODT_MIMETYPE, compress_type=zipfile.ZIP_STORED)
            archive.writestr("content.xml", document_content, compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr("META-INF/manifest.xml", _manifest_xml(), compress_type=zipfile.ZIP_DEFLATED)
        with temporary.open("rb") as handle:
            os.fsync(handle.fileno())
        _verify_package(temporary, document_content)
        data = temporary.read_bytes()
        # A same-volume hard link gives atomic create-if-absent semantics on
        # supported local filesystems; it cannot replace a file created in a race.
        os.link(temporary, target)
        created = True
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
        if not created and target.exists():
            # Do not remove a pre-existing target; only this call's temp is owned.
            pass
