"""Tests for CSV import/export and header validation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from study import db, io_csv


class CsvTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "study.db"
        db.init_db(self.path)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def write_csv(self, text: str, name: str = "cards.csv") -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def cards(self, deck=None):
        return [(row["front"], row["back"], row["tags"]) for row in db.list_cards(self.conn, deck)]


class ExportTests(CsvTestCase):
    def test_export_writes_header_and_rows(self):
        db.add_card(self.conn, "2+2", "4", deck="math", tags="arithmetic")
        db.add_card(self.conn, "3+3", "6", deck="other")
        out = self.dir / "out" / "cards.csv"

        written = io_csv.export_cards(self.conn, out, deck="math")

        self.assertEqual(written, 1)
        lines = out.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "front,back,tags")
        self.assertEqual(lines[1], "2+2,4,arithmetic")

    def test_export_all_decks(self):
        db.add_card(self.conn, "a", "1", deck="one")
        db.add_card(self.conn, "b", "2", deck="two")
        out = self.dir / "all.csv"
        self.assertEqual(io_csv.export_cards(self.conn, out), 2)

    def test_export_quotes_special_characters(self):
        db.add_card(self.conn, 'comma, and "quotes"', "line1\nline2")
        out = self.dir / "special.csv"
        io_csv.export_cards(self.conn, out)
        db.add_card(self.conn, "placeholder", "x", deck="target")
        imported = io_csv.import_cards(self.conn, out, deck="target")
        self.assertEqual(imported, 1)
        self.assertIn(('comma, and "quotes"', "line1\nline2", ""), self.cards("target"))


class RoundtripTests(CsvTestCase):
    def test_export_then_import_is_lossless(self):
        db.add_card(self.conn, "hola", "hello", deck="source", tags="spanish,greeting")
        db.add_card(self.conn, "adiós", "goodbye", deck="source", tags="spanish")
        out = self.dir / "roundtrip.csv"
        io_csv.export_cards(self.conn, out, deck="source")

        imported = io_csv.import_cards(self.conn, out, deck="copy")

        self.assertEqual(imported, 2)
        self.assertEqual(sorted(self.cards("source")), sorted(self.cards("copy")))


class HeaderValidationTests(CsvTestCase):
    def test_missing_required_column(self):
        path = self.write_csv("question,back\na,b\n")
        with self.assertRaises(io_csv.CsvFormatError) as ctx:
            io_csv.import_cards(self.conn, path)
        self.assertIn("front", str(ctx.exception))

    def test_unknown_column(self):
        path = self.write_csv("front,back,hint\na,b,c\n")
        with self.assertRaises(io_csv.CsvFormatError) as ctx:
            io_csv.import_cards(self.conn, path)
        self.assertIn("unknown column", str(ctx.exception))
        self.assertIn("hint", str(ctx.exception))

    def test_duplicate_column(self):
        path = self.write_csv("front,back,front\na,b,c\n")
        with self.assertRaises(io_csv.CsvFormatError) as ctx:
            io_csv.import_cards(self.conn, path)
        self.assertIn("duplicate", str(ctx.exception))

    def test_empty_file(self):
        path = self.write_csv("")
        with self.assertRaises(io_csv.CsvFormatError):
            io_csv.import_cards(self.conn, path)

    def test_empty_column_name(self):
        path = self.write_csv("front,,back\na,b,c\n")
        with self.assertRaises(io_csv.CsvFormatError):
            io_csv.import_cards(self.conn, path)

    def test_validate_header_normalises_names(self):
        self.assertEqual(io_csv.validate_header([" FRONT ", "Back", "Tags"]), ["front", "back", "tags"])

    def test_validate_header_accepts_minimal_header(self):
        self.assertEqual(io_csv.validate_header(["front", "back"]), ["front", "back"])


class ImportTests(CsvTestCase):
    def test_import_reordered_columns_and_tags(self):
        path = self.write_csv("tags,back,front\ngreeting,hello,hola\n")
        self.assertEqual(io_csv.import_cards(self.conn, path, deck="spanish"), 1)
        self.assertEqual(self.cards("spanish"), [("hola", "hello", "greeting")])

    def test_import_without_tags_column(self):
        path = self.write_csv("front,back\na,b\n")
        io_csv.import_cards(self.conn, path)
        self.assertEqual(self.cards("default"), [("a", "b", "")])

    def test_import_strips_whitespace_and_handles_bom(self):
        path = self.dir / "bom.csv"
        path.write_text("\ufefffront,back\n  a  ,  b  \n", encoding="utf-8")
        io_csv.import_cards(self.conn, path)
        self.assertEqual(self.cards("default"), [("a", "b", "")])

    def test_import_skips_blank_rows(self):
        path = self.write_csv("front,back\na,b\n,\n\nc,d\n")
        self.assertEqual(io_csv.import_cards(self.conn, path), 2)

    def test_import_rejects_empty_front_with_line_number(self):
        path = self.write_csv("front,back\n,missing front\n")
        with self.assertRaises(io_csv.CsvFormatError) as ctx:
            io_csv.import_cards(self.conn, path)
        self.assertIn("line 2", str(ctx.exception))

    def test_import_rejects_empty_back(self):
        path = self.write_csv("front,back\nquestion,\n")
        with self.assertRaises(io_csv.CsvFormatError):
            io_csv.import_cards(self.conn, path)

    def test_import_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            io_csv.import_cards(self.conn, self.dir / "nope.csv")

    def test_import_is_idempotent_only_per_call(self):
        path = self.write_csv("front,back\na,b\n")
        self.assertEqual(io_csv.import_cards(self.conn, path), 1)
        self.assertEqual(io_csv.import_cards(self.conn, path), 1)
        self.assertEqual(len(self.cards("default")), 2)


if __name__ == "__main__":
    unittest.main()
