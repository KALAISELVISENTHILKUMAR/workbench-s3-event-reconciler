import json
from pathlib import Path
import unittest
from lab import run


class ReconcileTests(unittest.TestCase):
    def test_fixture_orders_variable_length_hex_and_decodes_keys(self):
        result = run({"text": Path("s3-events.json").read_text()})
        self.assertEqual(result["duplicate_deliveries"], 1)
        self.assertEqual(result["out_of_order"][0]["sequencer"], "F")
        self.assertEqual(result["objects"][0]["last_seen_sequence"], "10")
        self.assertEqual(result["objects"][0]["key"], "reports/June summary.csv")

    def test_nested_delivery_and_ambiguous_sequence(self):
        root = json.loads(Path("s3-events.json").read_text())
        root["Records"] = [root["Records"][0], json.loads(json.dumps(root["Records"][0]))]
        root["Records"][1]["eventName"] = "ObjectRemoved:Delete"
        sqs = {"Records": [{"eventSource": "aws:sqs", "body": json.dumps(root)}]}
        result = run({"text": json.dumps(sqs)})
        self.assertEqual(result["objects"][0]["conflicting_sequences"], ["10"])

    def test_does_not_guess_at_invalid_hex(self):
        root = json.loads(Path("s3-events.json").read_text())
        root["Records"][0]["s3"]["object"]["sequencer"] = "oops"
        with self.assertRaisesRegex(ValueError, "hexadecimal"):
            run({"text": json.dumps(root)})
