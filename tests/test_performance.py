import unittest
from types import SimpleNamespace
from unittest.mock import patch

import performance


class PerformanceTests(unittest.TestCase):
    def test_top_five(self):
        before={(pid,1):(0,"test",100) for pid in range(1,9)}
        after={(pid,1):(pid/4,"test",100) for pid in range(1,8)}
        after[(8,2)]=(100,"reused",100)
        rows=performance.busiest(before,after,1,4)
        self.assertEqual([r["pid"] for r in rows],[7,6,5,4,3])
        self.assertEqual(rows[0]["cpu"],43.8)

    def test_disk_mapping_lvm(self):
        disks=[{"type":"disk","size":1000000000000,"children":[
              {"type":"part","children":[{"type":"lvm","maj:min":"253:0"}]}]},
              {"type":"disk","size":2000000000000,"maj:min":"8:0"}]
        self.assertEqual(performance.backing_sizes(disks,"253:0"),[1000000000000])
        self.assertEqual(performance.backing_sizes(disks,"0:5"),[])

    def test_reserved_space(self):
        usage=SimpleNamespace(total=100,used=46,free=49)
        with patch("performance.psutil.disk_usage",return_value=usage), patch(
                "performance.physical_disks",return_value=[]), patch("performance.cpu_sample",return_value={}):
            report=performance.system_stats(".")
        self.assertEqual(report["disk"],46)
        self.assertEqual(report["diskFree"],49)
