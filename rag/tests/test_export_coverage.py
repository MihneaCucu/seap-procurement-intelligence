"""Small in-memory cases for the optional, read-only export verification."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from rag.tests.check_export_coverage import match_counts, ods_pairs


class ExportTests(unittest.TestCase):
    def test_value_precision_cannot_hide_a_different_reference_or_a_cent(self):
        expected = {i: ("DA1", Decimal("19.01")) for i in range(1, 7)}
        actual = {
            1: ("DA1", Decimal("19.01")),
            2: ("DA1", Decimal("19.010000000000002")),
            3: ("DA1", Decimal("19.02")),
            4: ("DA2", Decimal("19.01")),
            5: ("DA1", None),
        }
        self.assertEqual(match_counts(expected, actual), (1, 2, "0.01"))

    def test_ods_coordinates_include_header_blank_columns_and_repeated_rows(self):
        document = """<root xmlns:t="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
             xmlns:o="urn:oasis:names:tc:opendocument:xmlns:office:1.0">
            <t:table t:name="Other"><t:table-row/></t:table>
            <t:table t:name="Sheet1">
            <t:table-row/>
            <t:table-row t:number-rows-repeated="2">
                <t:table-cell t:number-columns-repeated="2"/>
                <t:table-cell><p>DA42</p></t:table-cell>
                <t:table-cell t:number-columns-repeated="8"/>
                <t:table-cell o:value="19.010000000000002"><p>19.01</p></t:table-cell>
            </t:table-row>
            </t:table></root>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.ods"
            with ZipFile(path, "w") as archive:
                archive.writestr("content.xml", document)
            self.assertEqual(ods_pairs(path, {3}), {3: ("DA42", Decimal("19.010000000000002"))})
