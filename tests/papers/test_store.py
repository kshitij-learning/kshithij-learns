"""Paper storage (B11 decision 1): objects named by hash, written once, read back only from
the paper folder or bucket."""

from pathlib import Path
from typing import Any

import pytest
from google.api_core.exceptions import PreconditionFailed

from kshitij.papers.store import GcsStore, LocalStore


async def test_local_store_writes_once_and_reads_back(tmp_path: Path) -> None:
    store = LocalStore(tmp_path / "papers")
    uri = await store.put("papers/abc.pdf", b"%PDF-1 first")
    again = await store.put("papers/abc.pdf", b"%PDF-1 second")

    assert uri == again == (tmp_path / "papers" / "papers" / "abc.pdf").resolve().as_uri()
    assert await store.get(uri) == b"%PDF-1 first"
    assert [p.name for p in (tmp_path / "papers" / "papers").iterdir()] == ["abc.pdf"]


async def test_local_store_reads_only_its_own_folder(tmp_path: Path) -> None:
    store = LocalStore(tmp_path / "papers")
    outside = tmp_path / "secret.txt"
    outside.write_text("no")
    with pytest.raises(ValueError, match="outside the paper folder"):
        await store.get(outside.resolve().as_uri())
    with pytest.raises(ValueError, match="not a local paper"):
        await store.get("gs://bucket/papers/abc.pdf")


class FakeBlob:
    def __init__(self, objects: dict[str, bytes], key: str) -> None:
        self.objects = objects
        self.key = key

    def upload_from_string(self, data: bytes, content_type: str, if_generation_match: int) -> None:
        assert (content_type, if_generation_match) == ("application/pdf", 0)
        if self.key in self.objects:
            raise PreconditionFailed("exists")  # type: ignore[no-untyped-call]
        self.objects[self.key] = data

    def download_as_bytes(self) -> bytes:
        return self.objects[self.key]


class FakeClient:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.buckets: list[str] = []

    def bucket(self, name: str) -> Any:
        self.buckets.append(name)
        objects = self.objects

        class Bucket:
            def blob(self, key: str) -> FakeBlob:
                return FakeBlob(objects, key)

        return Bucket()


async def test_gcs_store_writes_once_and_reads_back() -> None:
    store = GcsStore("project", "kshitij-dev-papers")
    client = FakeClient()
    store._client = client

    uri = await store.put("papers/abc.pdf", b"%PDF-1 first")
    again = await store.put("papers/abc.pdf", b"%PDF-1 second")  # exists: not overwritten

    assert uri == again == "gs://kshitij-dev-papers/papers/abc.pdf"
    assert await store.get(uri) == b"%PDF-1 first"
    assert set(client.buckets) == {"kshitij-dev-papers"}
    with pytest.raises(ValueError, match="not in the paper bucket"):
        await store.get("gs://another-bucket/papers/abc.pdf")
