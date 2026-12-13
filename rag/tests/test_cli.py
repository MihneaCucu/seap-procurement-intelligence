import json
from pathlib import Path
import subprocess
import sys
import unittest


class CLITest(unittest.TestCase):
    def test_json_response_preserves_exact_amount_and_source_location(self):
        result = subprocess.run(
            [sys.executable, "-m", "rag", "Cât a costat un top în DA40737840?", "--demo", "--json"],
            cwd=Path(__file__).resolve().parents[2],
            check=True,
            capture_output=True,
            encoding="utf-8",
        )
        answer = json.loads(result.stdout)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(answer["rows"][0]["amount_total"], "800.50")
        self.assertIsNone(answer["rows"][0]["sale_unit_price"])
        self.assertEqual(answer["evidence"][0]["source_row_number"], 2394)
        self.assertEqual(answer["facts"][0]["evidence_ids"], [answer["evidence"][0]["id"]])
