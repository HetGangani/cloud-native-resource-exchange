import io
import zipfile
from unittest.mock import patch

import pytest
from werkzeug.datastructures import FileStorage

from app.models import ActivityLog, Resource, db
from app.resources import _validate_upload_file


def _build_ooxml_bytes(root_folder: str, extra_entries: int = 0) -> bytes:
    """Create a minimal valid OOXML ZIP archive with [Content_Types].xml and format folder."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr(f"{root_folder}/document.xml", "<root/>")
        for idx in range(extra_entries):
            zf.writestr(f"{root_folder}/part_{idx}.xml", f"<part>{idx}</part>")
    return buf.getvalue()


class _NonSeekableStream:
    """Stream wrapper that disallows seek/tell to simulate non-seekable WSGI input."""

    def __init__(self, data: bytes, fail_after_bytes: int | None = None):
        self._buf = io.BytesIO(data)
        self._fail_after_bytes = fail_after_bytes
        self._bytes_read = 0

    def seekable(self) -> bool:
        return False

    def seek(self, *args, **kwargs):
        raise io.UnsupportedOperation("seek not supported")

    def tell(self):
        raise io.UnsupportedOperation("tell not supported")

    def read(self, size: int = -1) -> bytes:
        chunk = self._buf.read(size)
        self._bytes_read += len(chunk)
        if self._fail_after_bytes is not None and self._bytes_read > self._fail_after_bytes:
            raise OSError("Simulated stream read error")
        return chunk


class _BrokenSeekStream(io.BytesIO):
    """Stream claiming seekable() == True whose seek() raises UnsupportedOperation."""

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        raise io.UnsupportedOperation("broken seek")


def _build_plain_zip_bytes() -> bytes:
    """Create a valid non-OOXML ZIP archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("payload.exe", b"MZ\x90\x00")
    return buf.getvalue()


@patch("app.resources.upload_file_to_s3")
def test_valid_pdf_upload_resets_stream_and_creates_record(
    mock_upload, client, app, regular_user_headers
):
    """Valid PDF upload passes validation, resets stream to 0, calls S3, and creates DB record."""
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
    captured = {}

    def _capture_upload(file_obj, original_filename, content_type=None):
        captured["pos_before_read"] = file_obj.tell()
        captured["data"] = file_obj.read()
        captured["filename"] = original_filename
        captured["content_type"] = content_type
        return "resources/valid_doc.pdf"

    mock_upload.side_effect = _capture_upload

    with app.app_context():
        before_count = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Valid PDF Blueprint",
                "description": "Architecture PDF",
                "file": (io.BytesIO(pdf_bytes), "blueprint.pdf", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        payload = res.get_json()
        assert payload["status"] == "pending"
        assert payload["approved"] is False
        assert Resource.query.count() == before_count + 1
        assert captured["pos_before_read"] == 0
        assert captured["data"] == pdf_bytes
        assert captured["filename"] == "blueprint.pdf"

        pub_log = (
            ActivityLog.query.filter_by(action="resource_published")
            .order_by(ActivityLog.id.desc())
            .first()
        )
        assert pub_log is not None
        assert str(payload["id"]) in pub_log.detail

        # Clean up created record
        created_row = db.session.get(Resource, payload["id"])
        db.session.delete(created_row)
        db.session.commit()


@patch("app.resources.upload_file_to_s3")
def test_valid_txt_upload_succeeds(mock_upload, client, app, regular_user_headers):
    """Valid UTF-8 TXT upload passes validation and reaches MinIO upload."""
    txt_bytes = b"CloudOps Sentinel runbook\nLine 2\tindented\r\n"
    mock_upload.return_value = "resources/valid_runbook.txt"

    with app.app_context():
        before_count = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Valid Runbook TXT",
                "description": "Operations notes",
                "file": (io.BytesIO(txt_bytes), "runbook.txt", "text/plain"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        mock_upload.assert_called_once()
        assert Resource.query.count() == before_count + 1

        created_row = db.session.get(Resource, res.get_json()["id"])
        db.session.delete(created_row)
        db.session.commit()


@pytest.mark.parametrize(
    "filename,content,mime_type",
    [
        (
            "spec.docx",
            _build_ooxml_bytes("word"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "deck.pptx",
            _build_ooxml_bytes("ppt"),
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ),
        (
            "sheet.xlsx",
            _build_ooxml_bytes("xl"),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        ("legacy.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\x00\x00doc", "application/msword"),
        ("legacy.ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\x00\x00ppt", "application/vnd.ms-powerpoint"),
        ("legacy.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\x00\x00xls", "application/vnd.ms-excel"),
    ],
)
@patch("app.resources.upload_file_to_s3")
def test_valid_office_formats_succeed(
    mock_upload, filename, content, mime_type, client, app, regular_user_headers
):
    """Valid Office document formats (.doc, .docx, .ppt, .pptx, .xls, .xlsx) are accepted."""
    mock_upload.return_value = f"resources/{filename}"
    with app.app_context():
        res = client.post(
            "/resources",
            data={
                "title": f"Valid {filename}",
                "description": "Office upload",
                "file": (io.BytesIO(content), filename, mime_type),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        mock_upload.assert_called_once()

        created_row = db.session.get(Resource, res.get_json()["id"])
        db.session.delete(created_row)
        db.session.commit()


@pytest.mark.parametrize(
    "filename,content,mime_type",
    [
        ("malware.exe", b"MZ\x90\x00", "application/x-msdownload"),
        ("main.tf", b"terraform {}", "text/plain"),
        ("script.sh", b"#!/bin/bash\necho hi", "text/x-shellscript"),
        ("no_extension", b"plain bytes", "application/octet-stream"),
        (".pdf", b"%PDF-1.4 dotfile", "application/pdf"),
    ],
)
@patch("app.resources.upload_file_to_s3")
def test_unsupported_or_missing_extension_rejected(
    mock_upload, filename, content, mime_type, client, app, regular_user_headers
):
    """Unsupported extensions or missing filenames/stems return 400 with no DB or S3 side effects."""
    with app.app_context():
        before_resources = Resource.query.count()
        before_logs = ActivityLog.query.count()

        res = client.post(
            "/resources",
            data={
                "title": "Blocked Extension",
                "description": "Should fail",
                "file": (io.BytesIO(content), filename, mime_type),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "error" in res.get_json()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources
        assert ActivityLog.query.count() == before_logs


@patch("app.resources.upload_file_to_s3")
def test_empty_file_rejected(mock_upload, client, app, regular_user_headers):
    """Zero-byte files are rejected with 400 and never reach S3 or PostgreSQL."""
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Empty File",
                "description": "Zero bytes",
                "file": (io.BytesIO(b""), "empty.pdf", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "empty" in res.get_json()["error"].lower()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


@patch("app.resources.upload_file_to_s3")
def test_missing_filename_rejected(mock_upload, client, app, regular_user_headers):
    """Missing filename is rejected with 400 and never reaches S3 or PostgreSQL."""
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Missing Filename",
                "description": "No filename",
                "file": (io.BytesIO(b"%PDF-1.4 data"), "", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "error" in res.get_json()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


@patch("app.resources.upload_file_to_s3")
def test_exact_10mib_file_is_allowed(mock_upload, client, app, regular_user_headers):
    """A valid file of exact 10 MiB size is accepted without hitting MAX_CONTENT_LENGTH 413."""
    max_bytes = 10 * 1024 * 1024
    pdf_header = b"%PDF-1.4\n"
    payload = pdf_header + (b"A" * (max_bytes - len(pdf_header)))
    assert len(payload) == max_bytes
    mock_upload.return_value = "resources/exact_10mib.pdf"

    with app.app_context():
        res = client.post(
            "/resources",
            data={
                "title": "Exact 10 MiB PDF",
                "description": "Boundary check",
                "file": (io.BytesIO(payload), "exact_10mib.pdf", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        mock_upload.assert_called_once()

        created_row = db.session.get(Resource, res.get_json()["id"])
        db.session.delete(created_row)
        db.session.commit()


@patch("app.resources.upload_file_to_s3")
def test_file_larger_than_10mib_within_request_limit_returns_400(
    mock_upload, client, app, regular_user_headers
):
    """File > 10 MiB (within Flask MAX_CONTENT_LENGTH) returns 400 with no DB or S3 write."""
    oversized = b"%PDF-1.4\n" + (b"A" * (10 * 1024 * 1024))
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Oversized 10 MiB + header",
                "description": "Should fail with 400",
                "file": (io.BytesIO(oversized), "oversized.pdf", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "10 mib" in res.get_json()["error"].lower()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


@patch("app.resources.upload_file_to_s3")
def test_request_exceeding_max_content_length_returns_413_json(
    mock_upload, client, app, regular_user_headers
):
    """Multipart request exceeding Flask MAX_CONTENT_LENGTH returns JSON 413 error."""
    oversized_request = b"%PDF-1.4\n" + (b"B" * (11 * 1024 * 1024 + 4096))
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Too Large Request",
                "description": "Triggers 413",
                "file": (io.BytesIO(oversized_request), "huge.pdf", "application/pdf"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 413
        data = res.get_json()
        assert data is not None
        assert "error" in data
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


@pytest.mark.parametrize(
    "filename,content,mismatched_mime",
    [
        ("doc.pdf", b"%PDF-1.4 valid header", "text/plain"),
        ("doc.pdf", b"%PDF-1.4 valid header", "application/octet-stream"),
        ("notes.txt", b"hello world", "application/pdf"),
        ("notes.txt", b"hello world", "application/octet-stream"),
        ("sheet.xlsx", _build_ooxml_bytes("xl"), "text/html"),
        ("legacy.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1data", "image/png"),
    ],
)
@patch("app.resources.upload_file_to_s3")
def test_extension_mime_mismatch_rejected(
    mock_upload, filename, content, mismatched_mime, client, app, regular_user_headers
):
    """Mismatched MIME types are rejected with 400 and never reach S3 or PostgreSQL."""
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "MIME Mismatch",
                "description": "Should fail",
                "file": (io.BytesIO(content), filename, mismatched_mime),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "mime" in res.get_json()["error"].lower()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


@pytest.mark.parametrize(
    "filename,bad_content,mime_type",
    [
        ("spoofed.pdf", b"<html><script>alert(1)</script></html>", "application/pdf"),
        ("spoofed.pdf", b"MZ\x90\x00\x03\x00\x00\x00", "application/pdf"),
        ("spoofed.doc", b"not an ole2 document", "application/msword"),
        ("spoofed.ppt", b"%PDF-1.4 disguised as ppt", "application/vnd.ms-powerpoint"),
        ("spoofed.xls", b"plain text pretending to be xls", "application/vnd.ms-excel"),
        (
            "spoofed.docx",
            b"not a zip archive",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "plain_zip_as.docx",
            _build_plain_zip_bytes(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "xlsx_renamed_as.docx",
            _build_ooxml_bytes("xl"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "binary_as.txt",
            b"MZ\x90\x00\x03\x00\x00\x00binary",
            "text/plain",
        ),
    ],
)
@patch("app.resources.upload_file_to_s3")
def test_invalid_file_signature_rejected(
    mock_upload, filename, bad_content, mime_type, client, app, regular_user_headers
):
    """Files with invalid magic bytes or archive structure are rejected with 400."""
    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Spoofed Signature",
                "description": "Should fail signature check",
                "file": (io.BytesIO(bad_content), filename, mime_type),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "error" in res.get_json()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


def test_frontend_ui_contains_upload_policy_and_accept_attribute(client):
    """Frontend upload modal specifies accept attribute, allowed formats, and 10 MiB limit."""
    res = client.get("/ui")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert 'accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.txt"' in html
    assert "10 MiB" in html
    assert "validateSelectedFile" in html


# ----------------------------------------------------------------------------
# Targeted Improvement 1: Non-seekable & broken-seek stream handling
# ----------------------------------------------------------------------------


def test_non_seekable_valid_stream_is_spooled_and_reset(app):
    """Non-seekable valid PDF stream is safely spooled into a seekable stream at position 0."""
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
    non_seekable = _NonSeekableStream(pdf_bytes)
    storage = FileStorage(
        stream=non_seekable,
        filename="streamed.pdf",
        content_type="application/pdf",
    )

    with app.app_context():
        err = _validate_upload_file(storage)
        assert err is None
        assert storage.stream is not non_seekable
        assert storage.stream.seekable() is True
        assert storage.stream.tell() == 0
        assert storage.stream.read() == pdf_bytes
        storage.stream.close()


def test_non_seekable_empty_stream_rejected_without_seek_error(app):
    """Empty non-seekable stream returns a controlled validation error without raising."""
    storage = FileStorage(
        stream=_NonSeekableStream(b""),
        filename="empty.pdf",
        content_type="application/pdf",
    )
    with app.app_context():
        err = _validate_upload_file(storage)
        assert err is not None
        assert "empty" in err.lower()


def test_non_seekable_oversized_stream_rejected_early(app):
    """Non-seekable stream exceeding max size stops reading early and returns validation error."""
    oversized = b"%PDF-1.4\n" + (b"A" * (10 * 1024 * 1024))
    storage = FileStorage(
        stream=_NonSeekableStream(oversized),
        filename="oversized_stream.pdf",
        content_type="application/pdf",
    )
    with app.app_context():
        err = _validate_upload_file(storage)
        assert err is not None
        assert "10 mib" in err.lower()


def test_non_seekable_stream_read_error_returns_controlled_error(app):
    """I/O failures while reading a non-seekable stream return a controlled validation error."""
    storage = FileStorage(
        stream=_NonSeekableStream(b"%PDF-1.4" + b"X" * 1024, fail_after_bytes=10),
        filename="broken.pdf",
        content_type="application/pdf",
    )
    with app.app_context():
        err = _validate_upload_file(storage)
        assert err is not None
        assert "unable to read" in err.lower()


def test_broken_seekable_stream_falls_back_safely_without_uncaught_exception(app):
    """A stream reporting seekable()=True whose seek() fails never leaks an uncaught exception."""
    pdf_bytes = b"%PDF-1.4\nbroken seek fallback test"
    broken_stream = _BrokenSeekStream(pdf_bytes)
    storage = FileStorage(
        stream=broken_stream,
        filename="fallback.pdf",
        content_type="application/pdf",
    )
    with app.app_context():
        err = _validate_upload_file(storage)
        assert err is None
        assert storage.stream.tell() == 0
        assert storage.stream.read() == pdf_bytes
        storage.stream.close()


# ----------------------------------------------------------------------------
# Targeted Improvement 2: Full TXT stream chunked binary/control byte check
# ----------------------------------------------------------------------------


@patch("app.resources.upload_file_to_s3")
def test_multichunk_valid_txt_passes_and_resets_stream(
    mock_upload, client, app, regular_user_headers
):
    """Multi-chunk TXT (> UPLOAD_SIGNATURE_CHUNK_BYTES) passes and reaches S3 intact at pos 0."""
    # 24 KiB (> default 8 KiB chunk size) of valid UTF-8 text with tabs and newlines
    txt_bytes = (b"CloudOps Sentinel line\twith tabs\r\n" * 800)
    assert len(txt_bytes) > 8192
    captured = {}

    def _capture(file_obj, original_filename, content_type=None):
        captured["pos"] = file_obj.tell()
        captured["data"] = file_obj.read()
        return "resources/multichunk.txt"

    mock_upload.side_effect = _capture

    with app.app_context():
        res = client.post(
            "/resources",
            data={
                "title": "Large Valid TXT",
                "description": "Multi-chunk TXT validation",
                "file": (io.BytesIO(txt_bytes), "large_notes.txt", "text/plain"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        assert captured["pos"] == 0
        assert captured["data"] == txt_bytes

        created_row = db.session.get(Resource, res.get_json()["id"])
        db.session.delete(created_row)
        db.session.commit()


@pytest.mark.parametrize("bad_byte", [b"\x00", b"\x07", b"\x1b", b"\x7f"])
@patch("app.resources.upload_file_to_s3")
def test_txt_with_prohibited_byte_beyond_first_chunk_rejected(
    mock_upload, bad_byte, client, app, regular_user_headers
):
    """Prohibited NUL/control bytes appearing after the first 8 KiB chunk are still rejected."""
    clean_prefix = b"A" * 16384  # > 8192 byte signature chunk
    payload = clean_prefix + bad_byte + b"trailing text"

    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": "Hidden Binary TXT",
                "description": "Disallowed byte late in file",
                "file": (io.BytesIO(payload), "late_binary.txt", "text/plain"),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "plain text" in res.get_json()["error"].lower()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


def test_txt_validation_restores_stream_position_after_multichunk_scan(app):
    """Direct validation of multi-chunk TXT restores stream cursor to 0 on both pass and fail."""
    with app.app_context():
        valid_stream = io.BytesIO(b"Line\n" * 5000)
        valid_storage = FileStorage(
            stream=valid_stream, filename="ok.txt", content_type="text/plain"
        )
        assert _validate_upload_file(valid_storage) is None
        assert valid_storage.stream.tell() == 0

        bad_stream = io.BytesIO((b"Line\n" * 4000) + b"\x00")
        bad_storage = FileStorage(
            stream=bad_stream, filename="bad.txt", content_type="text/plain"
        )
        assert _validate_upload_file(bad_storage) is not None
        assert bad_storage.stream.tell() == 0


# ----------------------------------------------------------------------------
# Targeted Improvement 3: Configurable max ZIP entry count for OOXML
# ----------------------------------------------------------------------------


@patch("app.resources.upload_file_to_s3")
def test_ooxml_at_exact_max_zip_entries_allowed(
    mock_upload, client, app, regular_user_headers, monkeypatch
):
    """OOXML archive with exact MAX_OOXML_ZIP_ENTRIES entries is allowed (boundary case)."""
    monkeypatch.setitem(app.config, "MAX_OOXML_ZIP_ENTRIES", 5)
    # 2 base entries ([Content_Types].xml + word/document.xml) + 3 extra = 5 entries
    docx_bytes = _build_ooxml_bytes("word", extra_entries=3)
    mock_upload.return_value = "resources/boundary_ok.docx"

    with app.app_context():
        res = client.post(
            "/resources",
            data={
                "title": "Boundary Entry Count DOCX",
                "description": "Exact limit",
                "file": (
                    io.BytesIO(docx_bytes),
                    "boundary.docx",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 201
        mock_upload.assert_called_once()

        created_row = db.session.get(Resource, res.get_json()["id"])
        db.session.delete(created_row)
        db.session.commit()


@pytest.mark.parametrize(
    "ext,root_folder,mime_type",
    [
        (
            ".docx",
            "word",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            ".pptx",
            "ppt",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ),
        (
            ".xlsx",
            "xl",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ],
)
@patch("app.resources.upload_file_to_s3")
def test_ooxml_exceeding_max_zip_entries_rejected(
    mock_upload, ext, root_folder, mime_type, client, app, regular_user_headers, monkeypatch
):
    """DOCX, PPTX, and XLSX archives exceeding MAX_OOXML_ZIP_ENTRIES are rejected with 400."""
    monkeypatch.setitem(app.config, "MAX_OOXML_ZIP_ENTRIES", 5)
    # 2 base entries + 4 extra = 6 entries > limit of 5
    ooxml_bytes = _build_ooxml_bytes(root_folder, extra_entries=4)

    with app.app_context():
        before_resources = Resource.query.count()
        res = client.post(
            "/resources",
            data={
                "title": f"Too Many Entries {ext}",
                "description": "Exceeds ZIP entry limit",
                "file": (io.BytesIO(ooxml_bytes), f"too_many{ext}", mime_type),
            },
            headers=regular_user_headers,
            content_type="multipart/form-data",
        )
        assert res.status_code == 400
        assert "entry count" in res.get_json()["error"].lower()
        mock_upload.assert_not_called()
        assert Resource.query.count() == before_resources


# ----------------------------------------------------------------------------
# Route-level Temporary Spooled-Stream Lifecycle Tests
# ----------------------------------------------------------------------------


def _install_non_seekable_hook(app):
    """Register a temporary before_request hook to swap uploaded stream with _NonSeekableStream."""
    from flask import request as flask_request

    def _swap_stream():
        if flask_request.path == "/resources" and flask_request.method == "POST":
            uploaded = flask_request.files.get("file")
            if uploaded is not None:
                raw = uploaded.stream.read()
                uploaded.stream = _NonSeekableStream(raw)

    app.before_request_funcs.setdefault(None, []).append(_swap_stream)
    return _swap_stream


def _remove_before_request_hook(app, hook):
    hooks = app.before_request_funcs.get(None, [])
    if hook in hooks:
        hooks.remove(hook)


@patch("app.resources.upload_file_to_s3")
def test_route_non_seekable_valid_upload_streams_full_content_and_closes_temp_stream(
    mock_upload, client, app, regular_user_headers, monkeypatch
):
    """Valid non-seekable upload reaches S3 at position 0 with full content and closes temp stream."""
    import tempfile

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
    created_spooled = []
    real_spooled = tempfile.SpooledTemporaryFile

    def _spy_spooled(*args, **kwargs):
        obj = real_spooled(*args, **kwargs)
        created_spooled.append(obj)
        return obj

    monkeypatch.setattr("app.resources.tempfile.SpooledTemporaryFile", _spy_spooled)

    captured = {}

    def _capture_s3(file_obj, original_filename, content_type=None):
        captured["stream"] = file_obj
        captured["pos"] = file_obj.tell()
        captured["data"] = file_obj.read()
        captured["closed_during_s3"] = file_obj.closed
        return "resources/non_seekable_valid.pdf"

    mock_upload.side_effect = _capture_s3
    hook = _install_non_seekable_hook(app)

    try:
        with app.app_context():
            before_resources = Resource.query.count()
            res = client.post(
                "/resources",
                data={
                    "title": "Route Non-Seekable Valid PDF",
                    "description": "Tests spooled stream lifecycle",
                    "file": (io.BytesIO(pdf_bytes), "route_stream.pdf", "application/pdf"),
                },
                headers=regular_user_headers,
                content_type="multipart/form-data",
            )
            assert res.status_code == 201
            assert len(created_spooled) == 1
            assert captured["stream"] is created_spooled[0]
            assert captured["pos"] == 0
            assert captured["data"] == pdf_bytes
            assert captured["closed_during_s3"] is False
            assert created_spooled[0].closed is True
            assert Resource.query.count() == before_resources + 1

            created_row = db.session.get(Resource, res.get_json()["id"])
            db.session.delete(created_row)
            db.session.commit()
    finally:
        _remove_before_request_hook(app, hook)


@patch("app.resources.upload_file_to_s3")
def test_route_non_seekable_signature_rejection_closes_temp_stream(
    mock_upload, client, app, regular_user_headers, monkeypatch
):
    """Non-seekable upload rejected during signature validation closes its temporary stream."""
    import tempfile

    bad_pdf = b"<html>not a real pdf</html>"
    created_spooled = []
    real_spooled = tempfile.SpooledTemporaryFile

    def _spy_spooled(*args, **kwargs):
        obj = real_spooled(*args, **kwargs)
        created_spooled.append(obj)
        return obj

    monkeypatch.setattr("app.resources.tempfile.SpooledTemporaryFile", _spy_spooled)
    hook = _install_non_seekable_hook(app)

    try:
        with app.app_context():
            before_resources = Resource.query.count()
            res = client.post(
                "/resources",
                data={
                    "title": "Route Non-Seekable Bad Sig",
                    "description": "Should fail signature check and close temp stream",
                    "file": (io.BytesIO(bad_pdf), "fake_stream.pdf", "application/pdf"),
                },
                headers=regular_user_headers,
                content_type="multipart/form-data",
            )
            assert res.status_code == 400
            assert "signature" in res.get_json()["error"].lower()
            mock_upload.assert_not_called()
            assert Resource.query.count() == before_resources
            assert len(created_spooled) == 1
            assert created_spooled[0].closed is True
    finally:
        _remove_before_request_hook(app, hook)


@patch("app.resources.upload_file_to_s3")
def test_route_non_seekable_s3_exception_closes_temp_stream_and_rolls_back_db(
    mock_upload, client, app, regular_user_headers, monkeypatch
):
    """If upload_file_to_s3 raises, temp stream is closed and DB transaction is rolled back."""
    import tempfile

    pdf_bytes = b"%PDF-1.4\nvalid header before s3 error"
    created_spooled = []
    real_spooled = tempfile.SpooledTemporaryFile

    def _spy_spooled(*args, **kwargs):
        obj = real_spooled(*args, **kwargs)
        created_spooled.append(obj)
        return obj

    monkeypatch.setattr("app.resources.tempfile.SpooledTemporaryFile", _spy_spooled)
    mock_upload.side_effect = RuntimeError("MinIO connection failure")

    rollback_calls = []
    real_rollback = db.session.rollback

    def _spy_rollback():
        rollback_calls.append(True)
        return real_rollback()

    monkeypatch.setattr(db.session, "rollback", _spy_rollback)
    hook = _install_non_seekable_hook(app)

    try:
        with app.app_context():
            before_resources = Resource.query.count()
            before_logs = ActivityLog.query.count()
            res = client.post(
                "/resources",
                data={
                    "title": "Route Non-Seekable S3 Failure",
                    "description": "Triggers S3 exception",
                    "file": (io.BytesIO(pdf_bytes), "s3_fail.pdf", "application/pdf"),
                },
                headers=regular_user_headers,
                content_type="multipart/form-data",
            )
            assert res.status_code == 500
            assert "failed to publish" in res.get_json()["error"].lower()
            assert len(rollback_calls) >= 1
            assert Resource.query.count() == before_resources
            assert ActivityLog.query.count() == before_logs
            assert len(created_spooled) == 1
            assert created_spooled[0].closed is True
    finally:
        _remove_before_request_hook(app, hook)


def test_unexpected_exception_during_validate_upload_file_closes_temp_stream(
    app, monkeypatch
):
    """Unexpected exception during _validate_upload_file closes its temporary spooled stream."""
    import tempfile

    created_spooled = []
    real_spooled = tempfile.SpooledTemporaryFile

    def _spy_spooled(*args, **kwargs):
        obj = real_spooled(*args, **kwargs)
        created_spooled.append(obj)
        return obj

    monkeypatch.setattr("app.resources.tempfile.SpooledTemporaryFile", _spy_spooled)
    monkeypatch.setattr(
        "app.resources._validate_file_signature",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("unexpected parser crash")),
    )

    storage = FileStorage(
        stream=_NonSeekableStream(b"%PDF-1.4\nvalid"),
        filename="crash.pdf",
        content_type="application/pdf",
    )

    with app.app_context():
        with pytest.raises(RuntimeError, match="unexpected parser crash"):
            _validate_upload_file(storage)

        assert len(created_spooled) == 1
        assert created_spooled[0].closed is True


def test_non_seekable_stream_unexpected_runtime_error_during_read_closes_temp_stream(
    app, monkeypatch
):
    """Unexpected RuntimeError during non-seekable stream read() closes spooled file and preserves original stream."""
    import tempfile

    class _CrashingNonSeekableStream:
        def __init__(self):
            self.closed = False

        def seekable(self) -> bool:
            return False

        def read(self, size: int = -1) -> bytes:
            raise RuntimeError("unexpected stream read crash")

    created_spooled = []
    real_spooled = tempfile.SpooledTemporaryFile

    def _spy_spooled(*args, **kwargs):
        obj = real_spooled(*args, **kwargs)
        created_spooled.append(obj)
        return obj

    monkeypatch.setattr("app.resources.tempfile.SpooledTemporaryFile", _spy_spooled)

    original_stream = _CrashingNonSeekableStream()
    storage = FileStorage(
        stream=original_stream,
        filename="runtime_crash.pdf",
        content_type="application/pdf",
    )

    with app.app_context():
        with pytest.raises(RuntimeError, match="unexpected stream read crash"):
            _validate_upload_file(storage)

        assert len(created_spooled) == 1
        assert created_spooled[0].closed is True
        assert storage.stream is original_stream
        assert original_stream.closed is False
