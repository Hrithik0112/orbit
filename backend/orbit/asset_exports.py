"""Materialize canonical asset revisions through a local file or S3 object store."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from botocore.exceptions import ClientError

from orbit.config import get_settings
from orbit.local_aws import ASSET_BUCKET, asset_bucket


def key_for(workspace_id: UUID, asset_id: UUID, version: int) -> str:
    return f"{workspace_id}/assets/{asset_id}/{version}.json"


def file_export(root: Path, key: str, content: bytes) -> bytes:
    path = root / key
    try:
        stored = path.read_bytes()
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temporary:
            temporary.write(content)
            temporary.close()
            Path(temporary.name).replace(path)
        return content
    return stored


def s3_export(key: str, content: bytes) -> bytes:
    client = asset_bucket()
    try:
        response = client.get_object(Bucket=ASSET_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"404", "NoSuchKey", "NotFound"}:
            raise
        client.put_object(
            Bucket=ASSET_BUCKET, Key=key, Body=content, ContentType="application/json"
        )
        return content
    with response["Body"] as body:
        return body.read(len(content) + 1)


def materialize(workspace_id: UUID, asset_id: UUID, version: int, content: bytes) -> bytes:
    settings = get_settings()
    key = key_for(workspace_id, asset_id, version)
    stored = (
        s3_export(key, content)
        if settings.asset_export_backend == "s3"
        else file_export(Path(settings.asset_export_dir), key, content)
    )
    if stored != content:
        raise ValueError("Stored asset export differs from its canonical revision.")
    return stored
