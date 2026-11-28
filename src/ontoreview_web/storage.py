"""S3 object storage. The database owns authorization and object references."""

import boto3
from botocore.config import Config


class ObjectStorage:
    def __init__(self, settings):
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path", "payload_signing_enabled": False},
                connect_timeout=10,
                read_timeout=30,
                retries={"max_attempts": 2},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def put(self, key, file, content_type="application/octet-stream"):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=file, ContentType=content_type)

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def download_url(self, key):
        # Issued only after a fresh workspace access check. No permanent public URLs.
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key, "ResponseContentDisposition": "attachment"},
            ExpiresIn=60,
        )

    def read(self, key, max_bytes):
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        with response["Body"] as body:
            if response.get("ContentLength", 0) > max_bytes:
                raise ValueError("Object exceeds the read limit")
            data = body.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("Object exceeds the read limit")
            return data
