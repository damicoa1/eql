"""Single-object imports from S3 and Google Cloud Storage."""

import re
from contextlib import closing
from urllib.parse import quote

from data_remote import MAX_BYTES, RemoteError


def client(kind, auth):
    if kind == "s3":
        import boto3
        from botocore import UNSIGNED
        from botocore.config import Config

        config = Config(
            signature_version="s3v4" if auth else UNSIGNED,
            ignore_configured_endpoint_urls=True,
            connect_timeout=8,
            read_timeout=20,
            retries={"total_max_attempts": 2, "mode": "standard"},
        )
        return boto3.client("s3", config=config)
    from google.cloud import storage

    return storage.Client() if auth else storage.Client.create_anonymous_client()


def browse(target, args):
    with closing(client(target.kind, args.auth)) as cloud:
        if target.kind == "s3":
            page = cloud.list_objects_v2(
                Bucket=target.scope, Prefix=target.path, MaxKeys=args.limit + 1
            )
            items = [(obj["Key"], obj["Size"]) for obj in page.get("Contents", [])]
        else:
            blobs = cloud.list_blobs(
                target.scope, prefix=target.path, max_results=args.limit + 1, timeout=20, retry=None
            )
            items = [(b.name, b.size) for b in blobs]
    return [
        {"uri": f"{target.kind}://{target.scope}/{quote(key)}", "bytes": size}
        for key, size in items
    ]


def check_size(size):
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise RemoteError("choose a nonempty object up to 64 MiB")


def s3(cloud, target, stream, revision):
    params = {"Bucket": target.scope, "Key": target.path, "ChecksumMode": "ENABLED"}
    if revision:
        if revision.startswith("etag:"):
            etag = revision[5:]
            if not re.fullmatch("[a-fA-F0-9-]+", etag):
                raise RemoteError("invalid S3 ETag")
            params["IfMatch"] = f'"{etag}"'
        else:
            params["VersionId"] = revision
    response = cloud.get_object(**params)
    with closing(response["Body"]) as body:
        size = response["ContentLength"]
        check_size(size)
        while chunk := body.read(65536):
            if stream.tell() + len(chunk) > size:
                raise RemoteError("S3 object exceeded its advertised size")
            stream.write(chunk)
        if stream.tell() != size:
            raise RemoteError("incomplete S3 download")
    version = response.get("VersionId")
    etag = response["ETag"].strip('"')
    if (
        "VersionId" in params
        and version != revision
        or "IfMatch" in params
        and params["IfMatch"] != response["ETag"]
    ):
        raise RemoteError("unexpected S3 object revision")
    return version if version and version != "null" else "etag:" + etag


def gcs(cloud, target, stream, revision):
    if revision and not re.fullmatch("[0-9]{1,20}", revision):
        raise RemoteError("use a numeric Google Cloud Storage generation")
    blob = cloud.bucket(target.scope).get_blob(
        target.path, generation=int(revision) if revision else None, timeout=15, retry=None
    )
    if blob is None:
        raise RemoteError("object or generation not found")
    check_size(blob.size)
    if not blob.generation or (revision and str(blob.generation) != revision):
        raise RemoteError("unexpected object generation")
    blob.download_to_file(
        stream,
        if_generation_match=blob.generation,
        raw_download=True,
        checksum="crc32c",
        timeout=30,
        retry=None,
    )
    if stream.tell() != blob.size:
        raise RemoteError("incomplete Google Cloud Storage download")
    return str(blob.generation)


def fetch(target, path, args):
    if args.revision is not None and (
        not args.revision.isprintable() or not 1 <= len(args.revision) <= 1024
    ):
        raise RemoteError("invalid object revision")
    reader = s3 if target.kind == "s3" else gcs
    with closing(client(target.kind, args.auth)) as cloud, path.open("wb") as stream:
        revision = reader(cloud, target, stream, args.revision)
    return f"{target.uri} · revision {revision}"
