"""Private Amazon S3 storage used for student uploads."""

from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError


class StorageError(RuntimeError):
    """An S3 operation could not be completed."""


def content_disposition_filename(filename):
    candidate = filename if isinstance(filename, str) else ""
    candidate = "".join(character for character in candidate if character.isprintable())
    candidate = candidate.replace("/", "_").strip()
    if not candidate:
        candidate = "student-file"
    return candidate.replace("\\", "\\\\").replace('"', '\\"')


@lru_cache(maxsize=8)
def _client_for_region(region):
    # boto3's default provider chain supplies local profiles or the EC2 role.
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=f"https://s3.{region}.amazonaws.com",
    )


class S3Storage:
    def __init__(self, bucket, region, client=None):
        if not bucket:
            raise StorageError("AWS_S3_BUCKET is not configured")
        if not region:
            raise StorageError("AWS_REGION is not configured")
        self.bucket = bucket
        self.region = region
        self.client = client if client is not None else _client_for_region(region)

    def upload(self, stream, key, content_type, size_bytes):
        try:
            stream.seek(0)
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=stream,
                ContentLength=size_bytes,
                ContentType=content_type,
                ServerSideEncryption="AES256",
            )
            stream.seek(0)
        except (BotoCoreError, ClientError, OSError) as error:
            raise StorageError("Could not upload the student file to S3") from error

    def delete(self, key):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as error:
            raise StorageError("Could not delete the student file from S3") from error

    def presigned_get_url(self, key, content_type, filename, download=False, expires_in=300):
        safe_filename = content_disposition_filename(filename)
        disposition = "attachment" if download else "inline"
        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentType": content_type or "application/octet-stream",
                    "ResponseContentDisposition": f'{disposition}; filename="{safe_filename}"',
                },
                ExpiresIn=expires_in,
            )
        except (BotoCoreError, ClientError) as error:
            raise StorageError("Could not create a temporary student file link") from error
