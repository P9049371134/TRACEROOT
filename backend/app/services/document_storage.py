"""Local-first persistent secure document storage (org-scoped, allowlisted, SHA-256).

IMPORTANT LIMITATION: Antivirus / malware scanning is NOT integrated in this phase.
Allowed formats are strictly limited to PDF, PNG, and JPEG validated by BOTH file
extension AND magic-byte signature. SVG, HTML, scripts, and executables are rejected.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

ALLOWED_FORMATS: dict[str, tuple[str, tuple[bytes, ...]]] = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
}


class DocumentStorageError(ValueError):
    """Raised on invalid file type, oversized upload, path traversal, or missing file."""


@dataclass(frozen=True)
class StoredFileInfo:
    storage_ref: str
    mime_type: str
    file_size_bytes: int
    checksum_sha256: str
    safe_original_filename: str


def _safe_filename(raw_name: str) -> str:
    # Strip any directory components to prevent path traversal in metadata too.
    base = os.path.basename(raw_name.replace("\\", "/")).strip()
    if not base or base in {".", ".."}:
        return "document"
    return base[:255]


def _resolve_safe_path(root: Path, relative_ref: str) -> Path:
    root_resolved = root.resolve()
    target = (root_resolved / relative_ref).resolve()
    if not str(target).startswith(str(root_resolved) + os.sep):
        raise DocumentStorageError("Invalid document storage reference (path traversal blocked).")
    return target


def store_validated_document(
    *,
    storage_root: str,
    org_id: uuid.UUID,
    original_filename: str,
    content: bytes,
    max_size_bytes: int,
    declared_mime: str | None = None,
) -> StoredFileInfo:
    """Validate extension, magic bytes, and size, then atomically write to org-scoped dir."""
    safe_name = _safe_filename(original_filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_FORMATS:
        raise DocumentStorageError(
            f"Unsupported file type '{ext or 'unknown'}'. Only PDF, PNG, and JPEG are allowed."
        )

    size = len(content)
    if size == 0:
        raise DocumentStorageError("Uploaded file is empty.")
    if size > max_size_bytes:
        max_mb = max_size_bytes // (1024 * 1024)
        raise DocumentStorageError(f"File exceeds maximum allowed size ({max_mb} MB).")

    expected_mime, signatures = ALLOWED_FORMATS[ext]
    if not any(content.startswith(sig) for sig in signatures):
        raise DocumentStorageError(
            "File content signature does not match its extension (upload rejected)."
        )

    # Check declared MIME if caller provided one (allow octet-stream only if magic bytes matched)
    if declared_mime and declared_mime.lower() not in {
        expected_mime,
        "application/octet-stream",
    }:
        if not (ext in {".jpg", ".jpeg"} and declared_mime.lower() == "image/jpg"):
            raise DocumentStorageError(
                f"MIME type '{declared_mime}' does not match expected '{expected_mime}'."
            )

    checksum = hashlib.sha256(content).hexdigest()
    file_id = uuid.uuid4().hex
    rel_ref = f"{org_id}/{file_id}{ext}"

    root = Path(storage_root)
    target = _resolve_safe_path(root, rel_ref)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    try:
        tmp_path.write_bytes(content)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return StoredFileInfo(
        storage_ref=rel_ref,
        mime_type=expected_mime,
        file_size_bytes=size,
        checksum_sha256=checksum,
        safe_original_filename=safe_name,
    )


def read_document_bytes(*, storage_root: str, storage_ref: str) -> bytes:
    target = _resolve_safe_path(Path(storage_root), storage_ref)
    if not target.is_file():
        raise DocumentStorageError("Stored document file is missing on disk.")
    return target.read_bytes()


def delete_document_file(*, storage_root: str, storage_ref: str) -> None:
    """Best-effort orphan cleanup when a DB transaction rolls back after file write."""
    try:
        target = _resolve_safe_path(Path(storage_root), storage_ref)
        target.unlink(missing_ok=True)
    except DocumentStorageError:
        return
