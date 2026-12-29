"""验证调度样例中不可静默自动处理的错误。"""
import unittest
from schedule_check import check, partition, read


class ScheduleChecks(unittest.TestCase):
    def test_bad_attributes(self):
        with self.assertRaisesRegex(ValueError, "验收集"):
            check(read("schedule.json"))

    def test_missing_conflict_side(self):
        with self.assertRaisesRegex(ValueError, "验收集"):
            check([r for r in read("schedule-retry.json") if r[0] != 7])

    def test_conflict(self):
        for rows in (read("schedule-retry.json"), read("schedule-retry.json")[::-1]):
            relations, blocked = partition(rows)
            self.assertEqual(len(relations), 3)
            self.assertNotIn("分配", [r["relation"] for r in relations])
            self.assertEqual(blocked[0]["questions"], [6, 7])

    def test_alias(self):
        rows = [[1, "alias", "工单", "", "生产订单"],
                [2, "required", "工单", "生成", "排产任务"],
                [3, "forbidden", "生产订单", "生成", "排产任务"]]
        relations, blocked = partition(rows)
        self.assertFalse(relations)
        self.assertEqual(blocked[0]["questions"], [2, 3])
        with self.assertRaisesRegex(ValueError, "多个实体"):
            partition(rows + [[4, "alias", "工单", "", "维修订单"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
