from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from src.analysis import Span, is_inside, sentence_spans
from src.chunking import Chunk, fixed_chunks, structural_chunks
from src.index_store import load_rows, write_index
from src.ingest import Document, Section


class ChunkingTests(unittest.TestCase):
    def test_fixed_chunks_have_size_and_overlap(self) -> None:
        text = "Первое предложение. " * 80
        doc = Document("doc", "a.md", "A", "markdown", text, [Section("A", 0, len(text))])
        chunks = fixed_chunks(doc, size=80, overlap=20)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(chunk.char_count <= 80 for chunk in chunks[:-1]))
        self.assertEqual(chunks[1].start - chunks[0].start, 60)

    def test_structural_chunk_keeps_heading(self) -> None:
        text = "# Заголовок\n\nПервый текст.\n\n## Раздел\n\n" + ("Длинный текст. " * 300)
        sections = [
            Section("Заголовок", 0, text.index("## Раздел")),
            Section("Раздел", text.index("## Раздел"), len(text)),
        ]
        doc = Document("doc", "a.md", "A", "markdown", text, sections)
        chunks = structural_chunks(doc, max_chars=200)
        section_chunks = [chunk for chunk in chunks if chunk.section == "Раздел"]
        self.assertGreater(len(section_chunks), 1)
        self.assertTrue(all("## Раздел" in chunk.content for chunk in section_chunks))

    def test_sentence_boundary_detection(self) -> None:
        spans = sentence_spans("Первое предложение. Второе предложение!")
        self.assertEqual(len(spans), 2)
        self.assertTrue(is_inside(spans[0].end - 2, spans))
        self.assertFalse(is_inside(spans[0].end + 1, spans))


class IndexTests(unittest.TestCase):
    def test_sqlite_roundtrip(self) -> None:
        chunk = Chunk(
            chunk_id="fixed:test:0",
            strategy="fixed",
            source="a.md",
            title="A",
            section="Раздел",
            content_type="markdown",
            chunk_index=0,
            start=0,
            end=10,
            content="0123456789",
            token_count=3,
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "index.sqlite"
            write_index(path, [chunk], np.ones((1, 4), dtype=np.float32), {"model": "test"})
            rows = load_rows(path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["chunk_id"], "fixed:test:0")
            vector = np.frombuffer(rows[0]["embedding"], dtype=np.float32)
            self.assertEqual(vector.shape, (4,))


if __name__ == "__main__":
    unittest.main()
