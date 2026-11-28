from io import BytesIO

import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from ontoreview_web.settings import Settings
from ontoreview_web.storage import ObjectStorage


@pytest.mark.parametrize("declared_size", [None, 100])
def test_bounded_reads_close_stream_on_oversize(declared_size):
    settings = Settings(
        database_url="postgresql://unused",
        session_secret="x" * 32,
        s3_endpoint="https://storage.example",
        s3_region="nbg1",
        s3_bucket="private-test",
        s3_access_key="test-key",
        s3_secret_key="test-secret",
    )
    storage = ObjectStorage(settings)
    stream = BytesIO(b"x" * 100)
    response = {"Body": StreamingBody(stream, 100)}
    if declared_size is not None:
        response["ContentLength"] = declared_size
    with Stubber(storage.client) as stub:
        stub.add_response(
            "get_object", response, {"Bucket": "private-test", "Key": "job/input.ttl"}
        )
        with pytest.raises(ValueError, match="read limit"):
            storage.read("job/input.ttl", 10)
        assert stream.closed
        stub.assert_no_pending_responses()
    storage.client.close()
