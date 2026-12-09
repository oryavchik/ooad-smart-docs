"""Documents and the GoF Decorator pattern over them."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from pathlib import Path
from time import perf_counter

from smart_docs.ocr import OcrEngine


class Document(ABC):
    @property
    @abstractmethod
    def key(self) -> str:
        """A string that identifies this document's content (used as the cache key)."""

    @abstractmethod
    def parse(self) -> str:
        """Return the text of the document."""


class FileDocument(Document, ABC):
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @property
    def key(self) -> str:
        stat = self.path.stat()
        return f"{self.path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}"


class TextDocument(FileDocument):
    def parse(self) -> str:
        return self.path.read_text(encoding="utf-8").strip()


class ImageDocument(FileDocument):
    """An image whose text is read by OCR (slow: this is what the decorators are for)."""

    def __init__(self, path: str | Path, ocr: OcrEngine):
        super().__init__(path)
        self.ocr = ocr

    def parse(self) -> str:
        return self.ocr.extract_text(self.path)


class DocumentDecorator(Document):
    """Forwards calls to the wrapped document."""

    def __init__(self, document: Document):
        self._document = document

    @property
    def key(self) -> str:
        return self._document.key

    def parse(self) -> str:
        return self._document.parse()


class TimedDocument(DocumentDecorator):
    """Records the duration of the last parse in seconds."""

    def __init__(self, document: Document):
        super().__init__(document)
        self.last_duration: float | None = None

    def parse(self) -> str:
        start = perf_counter()
        try:
            return super().parse()
        finally:
            self.last_duration = perf_counter() - start


class SqliteCache:
    """A text cache backed by an in-memory or on-disk SQLite database."""

    def __init__(self, path: str | Path = ":memory:"):
        self._connection = sqlite3.connect(path)
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, text TEXT NOT NULL)"
        )

    def get(self, key: str) -> str | None:
        row = self._connection.execute("SELECT text FROM cache WHERE key = ?", (key,)).fetchone()
        return row[0] if row is not None else None

    def put(self, key: str, text: str) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO cache (key, text) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET text = excluded.text",
                (key, text),
            )

    def close(self) -> None:
        self._connection.close()


class CachedDocument(DocumentDecorator):
    """Parses and stores the wrapped document's text on a cache miss."""

    def __init__(self, document: Document, cache: SqliteCache):
        super().__init__(document)
        self._cache = cache
        self.hit: bool | None = None

    def parse(self) -> str:
        key = self.key
        text = self._cache.get(key)
        if text is not None:
            self.hit = True
            return text
        text = super().parse()
        self._cache.put(key, text)
        self.hit = False
        return text
