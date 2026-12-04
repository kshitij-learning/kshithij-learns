"""Where uploaded papers are kept (B11 decision 1): a private Cloud Storage bucket in dev,
staging and prod; a folder on disk locally and in tests.

Objects are named by the file's SHA-256, so storing the same file twice writes one object.
"""

import asyncio
import contextlib
from pathlib import Path
from typing import Any, Protocol


class PaperStore(Protocol):
    async def put(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        """Stores the bytes under `key` and returns the object's URI."""
        ...

    async def get(self, uri: str) -> bytes: ...


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    async def put(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            partial = path.with_suffix(path.suffix + ".part")
            partial.write_bytes(data)
            partial.replace(path)
        return path.resolve().as_uri()

    async def get(self, uri: str) -> bytes:
        prefix = "file://"
        if not uri.startswith(prefix):
            raise ValueError(f"not a local paper: {uri}")
        path = Path(uri.removeprefix(prefix)).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"outside the paper folder: {uri}")
        return path.read_bytes()


class GcsStore:
    def __init__(self, project: str, bucket: str) -> None:
        self.project = project
        self.bucket = bucket
        self._client: Any = None

    def _bucket(self) -> Any:
        if self._client is None:
            from google.cloud import storage  # type: ignore[attr-defined,import-untyped,unused-ignore]  # loaded only when used

            self._client = storage.Client(project=self.project)
        return self._client.bucket(self.bucket)

    async def put(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        def upload() -> None:
            from google.api_core.exceptions import PreconditionFailed

            blob = self._bucket().blob(key)
            # The name is the content's hash, so an existing object is this file.
            with contextlib.suppress(PreconditionFailed):
                blob.upload_from_string(data, content_type=content_type, if_generation_match=0)

        await asyncio.to_thread(upload)
        return f"gs://{self.bucket}/{key}"

    async def get(self, uri: str) -> bytes:
        prefix = f"gs://{self.bucket}/"
        if not uri.startswith(prefix):
            raise ValueError(f"not in the paper bucket: {uri}")
        key = uri.removeprefix(prefix)

        def download() -> bytes:
            from google.api_core.exceptions import NotFound

            try:
                data: bytes = self._bucket().blob(key).download_as_bytes()
            except NotFound as exc:
                raise FileNotFoundError(uri) from exc
            return data

        return await asyncio.to_thread(download)
