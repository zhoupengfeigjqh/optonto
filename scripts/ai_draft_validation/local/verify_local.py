"""在合成样例上检查本地引擎和禁用规则。"""
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

from scan import scan




class LocalChecks(unittest.TestCase):
    def test_themis(self):
        results = scan("themis", demo, "Order type Class", "Order subClassOf SchedTask",
                       "UnknownType type Class")
        self.assertEqual([r["Results"][0]["Result"] for r in results],
                         ["Passed", "Absent", "Undefined"])

    def test_local(self):
        result = scan("oops", demo)
        self.assertEqual(set(result["checkers"]), set(range(2, 39)) - {9,14,15,16,17,18,23,37})
        self.assertEqual(result["report"]["exceptions"], [])
        self.assertEqual(result["report"]["numClasses"], 8)
        self.assertNotIn("P11", result["report"]["pitfalls"])

    def test_missing(self):
        xml = ET.parse(cases / "missing.xml").findtext("OntologyContent").encode()
        result = scan("oops", xml, "11")["report"]
        self.assertEqual(result["numPitfalls"], 5)
        self.assertEqual({r["uri"].split("#")[-1] for p in result["pitfalls"]["P11"]
                          for r in p["resources"]},
                         {"hasPriority", "drivesScheduling", "hasDetail", "priorityScore", "orderCode"})

    def test_blocked(self):
        for rule in ("37", "39", "40", "41", "999"):
            with self.subTest(rule=rule), self.assertRaises(subprocess.CalledProcessError) as exc:
                scan("oops", demo, "11", rule)
            self.assertIn(b"Disabled checker", exc.exception.stderr)
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            scan("themis", demo)
        self.assertIn(b"Missing tests", exc.exception.stderr)


if __name__ == "__main__":
    cases = Path(sys.argv.pop(1))
    demo = (cases / "demo.owl").read_bytes()
    unittest.main(verbosity=2)
