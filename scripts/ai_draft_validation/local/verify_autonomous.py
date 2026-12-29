"""用固定反例检查误判和注释修正边界。"""
import unittest
from rdflib.compare import isomorphic
from autonomous_check import EXPECTED, annotate, compile_rows, match, verify


def order(required=False):
    return dict(source="订单", relation="产生", target="排产任务", required=required)


class Regression(unittest.TestCase):
    def test_direction(self):
        with self.assertRaisesRegex(ValueError, "方向"):
            match(compile_rows([dict(order(), source="排产任务", target="订单")]), EXPECTED[0])

    def test_missing(self):
        with self.assertRaisesRegex(ValueError, "缺失"):
            match(compile_rows([dict(order(), source="供应商", relation="供应", target="原材料")]), EXPECTED[2])

    def test_extra(self):
        with self.assertRaisesRegex(ValueError, "额外"):
            match(compile_rows([order(), dict(order(), relation="取消")]), EXPECTED[0])

    def test_invalid_flag(self):
        with self.assertRaises(ValueError):
            compile_rows([order("false")])

    def test_modality(self):
        for flag in (True, False):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "强制条件"):
                verify(annotate(compile_rows([order(flag)])), EXPECTED[int(not flag)])

    def test_annotation(self):
        graph = compile_rows([order(True)])
        fixed = annotate(graph)
        self.assertEqual(len(fixed), len(graph) + 1)
        self.assertTrue(isomorphic(fixed, annotate(fixed)))
        self.assertEqual(verify(graph, EXPECTED[1])["findings"]["P08-A"], 3)
        self.assertEqual(verify(fixed, EXPECTED[1])["findings"]["P08-A"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
