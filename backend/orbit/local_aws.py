"""Local AWS SDK clients with explicit emulator endpoints and dummy credentials."""

from functools import lru_cache
from typing import TYPE_CHECKING, TypedDict
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from orbit.config import get_settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_sqs import SQSClient

ASSET_BUCKET = "orbit-asset-exports"
WORKFLOW_QUEUE = "orbit-workflow"


class ClientOptions(TypedDict):
    endpoint_url: str
    region_name: str
    aws_access_key_id: str
    aws_secret_access_key: str


def client_options() -> ClientOptions:
    endpoint = get_settings().orbit_aws_endpoint.rstrip("/")
    if not endpoint:
        raise RuntimeError("A local AWS endpoint is required.")
    return {
        "endpoint_url": endpoint,
        "region_name": "us-east-1",
        "aws_access_key_id": "test",
        "aws_secret_access_key": "test",
    }


def client_config() -> Config:
    return Config(
        connect_timeout=2,
        read_timeout=5,
        retries={"total_max_attempts": 1},
        proxies={},
        s3={"addressing_style": "path"},
    )


@lru_cache
def asset_bucket() -> "S3Client":
    client = boto3.client("s3", config=client_config(), **client_options())
    try:
        client.head_bucket(Bucket=ASSET_BUCKET)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"404", "NoSuchBucket", "NotFound"}:
            raise
        client.create_bucket(Bucket=ASSET_BUCKET)
    return client


@lru_cache
def workflow_queue() -> tuple["SQSClient", str]:
    options = client_options()
    client = boto3.client("sqs", config=client_config(), **options)
    url = client.create_queue(QueueName=WORKFLOW_QUEUE)["QueueUrl"]
    return client, options["endpoint_url"] + urlsplit(url).path
