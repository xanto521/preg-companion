from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app.db.models import Attachment
from app.storage.attachments import (
    MAX_UPLOAD_BYTES, InvalidAttachment, publish_blob, safe_filename, stage_attachment,
)


def check_upload(request: Request) -> None:
    try:
        length = int(request.headers["content-length"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(411, "上传需包含文件大小。") from exc
    if length < 0 or length > MAX_UPLOAD_BYTES + 64 * 1024:
        raise HTTPException(413, "每个附件最多 20 MB。")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "请通过附件表单上传文件。")


def attachment_root(request: Request) -> Path:
    return request.app.state.settings.database_path.parent / "attachments"


def attachment_response(request: Request, attachment: Attachment, *, inline: bool = False) -> FileResponse:
    root = attachment_root(request).resolve()
    path = (root / attachment.storage_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "附件文件不存在。")
    return FileResponse(
        path,
        filename=attachment.filename or "附件",
        media_type=attachment.mime or "application/octet-stream",
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


def store_attachment(
    db: Session, root: Path, *, owner_type: str, owner_id: int, kind: str, upload: UploadFile,
) -> Attachment:
    """把上传文件落到附件目录并登记；同一条记录里重复上传同一文件时复用。"""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as staging:
        temp_path = Path(staging) / "upload"
        try:
            mime, extension, size, digest = stage_attachment(upload.file, temp_path)
        except InvalidAttachment as exc:
            raise HTTPException(422, str(exc)) from exc

        same = db.scalar(
            select(Attachment)
            .where(
                Attachment.owner_type == owner_type, Attachment.owner_id == owner_id,
                Attachment.sha256 == digest, Attachment.kind == kind,
            )
            .limit(1)
        )
        if same is not None and (root / same.storage_path).is_file():
            return same

        storage_path = publish_blob(db, root, temp_path, digest, extension, same)
        if same is None:
            same = Attachment(
                owner_type=owner_type, owner_id=owner_id, kind=kind,
                filename=safe_filename(upload.filename, extension),
                mime=mime, size_bytes=size, sha256=digest, storage_path=storage_path,
            )
            db.add(same)
        db.flush()
        return same
