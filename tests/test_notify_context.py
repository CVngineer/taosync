import unittest
from unittest.mock import patch

from common.LNG import set_context_lang
from service.notify.taskContext import build_task_context
from service.syncJob import taskService


def item(name, status=2, kind=0, is_path=0, destination="/target/"):
    return {"fileName": name, "srcPath": "/source/", "dstPath": destination,
            "fileSize": 1024, "type": kind, "isPath": is_path,
            "status": status, "errMsg": "copy failed" if status == 7 else None}


class TaskNotificationContextTests(unittest.TestCase):
    def setUp(self):
        set_context_lang("zh-CN")
        self.job = {"id": 7, "remark": "同步示例", "srcPath": "/source/", "dstPath": "/target/"}
        self.counts = {"allNum": 5, "successNum": 3, "failNum": 1, "otherNum": 1, "sumSize": 3072}

    def context(self, items, **kwargs):
        return build_task_context(9, self.job, 3, "完成（部分失败）", self.counts, items,
                                  create_time=100, end_time=112, **kwargs)

    def test_only_successful_copies_and_moves_are_in_successful_files(self):
        value = self.context([item("ok.mp4"), item("move.mkv", kind=2),
                              item("bad.mp4", status=7), item("folder", is_path=1),
                              item("delete.mp4", kind=1), item("waiting.mp4", status=0),
                              item("canceled.mp4", status=4)])
        self.assertEqual(value["fileNames"], ["move.mkv", "ok.mp4"])
        self.assertEqual(value["fileCount"], 2)
        self.assertEqual(value["failedFileCount"], 1)
        self.assertEqual(value["failedFiles"][0]["name"], "bad.mp4")
        self.assertNotIn("delete.mp4", value["filesText"])
        self.assertNotIn("bad.mp4", value["filesText"])
        self.assertIn("bad.mp4", value["failedFilesText"])
        self.assertEqual(value["files"][0]["operation"], "move")

    def test_full_paths_and_distinct_destinations_preserved(self):
        value = self.context([item("电影 \"1\".mkv", destination="/target/a"),
                              item("电影 \"1\".mkv", destination="/target/b/")])
        self.assertEqual(value["fileCount"], 2)
        self.assertEqual(value["files"][0]["srcPath"], "/source/电影 \"1\".mkv")
        self.assertEqual(value["files"][0]["dstPath"], "/target/a/电影 \"1\".mkv")
        self.assertEqual(value["files"][1]["dstPath"], "/target/b/电影 \"1\".mkv")
        self.assertIn("/target/a/", value["filesText"])

    def test_event_metadata_and_empty_runs(self):
        value = self.context([], error="scan failed", size_text="3.00 KB")
        self.assertEqual(value["event"], "task.finished")
        self.assertEqual(value["taskId"], 9)
        self.assertEqual(value["jobId"], 7)
        self.assertEqual(value["duration"], 12)
        self.assertEqual(value["sizeText"], "3.00 KB")
        self.assertEqual(value["error"], "scan failed")
        self.assertEqual(value["files"], [])
        self.assertEqual(value["filesText"], "")
        self.assertIn("T", value["endTime"])

    @patch.object(taskService.notifyService, "sendNotify")
    @patch.object(taskService.notifyService, "getNotifyList", return_value=[{"method": 5}])
    @patch.object(taskService, "jobMapper")
    def test_finished_run_passes_structured_context_and_readable_names(self, mapper, _notifications, send):
        mapper.getJobByTaskId.return_value = self.job
        groups = {2: [item("episode.mp4"), item("folder", is_path=1)],
                  7: [item("failed.mkv", status=7)], -1: []}
        with patch.object(taskService.time, "time", return_value=112):
            taskService.updateJobTaskStatus(9, 3, taskList=groups, createTime=100)
        args, kwargs = send.call_args
        self.assertIn("episode.mp4", args[2])
        self.assertIn("failed.mkv", args[2])
        self.assertFalse(args[3])
        self.assertEqual(kwargs["context"]["fileNames"], ["episode.mp4"])
        self.assertEqual(kwargs["context"]["failedFileCount"], 1)
        self.assertEqual(kwargs["context"]["statusName"], "完成（部分失败）")
        mapper.getJobTaskItemList.assert_not_called()

    @patch.object(taskService.notifyService, "sendNotify")
    @patch.object(taskService.notifyService, "getNotifyList", return_value=[{"method": 5}])
    @patch.object(taskService, "jobMapper")
    def test_database_fallback_includes_persisted_files(self, mapper, _notifications, send):
        mapper.getJobByTaskId.return_value = self.job
        mapper.getJobTaskItemList.return_value = [item("persisted.mp4")]
        with patch.object(taskService, "getCuTaskNum", return_value=self.counts):
            taskService.updateJobTaskStatus(9, 4)
        mapper.getJobTaskItemList.assert_called_once_with({"taskId": 9})
        self.assertEqual(send.call_args.kwargs["context"]["fileNames"], ["persisted.mp4"])

    @patch.object(taskService.notifyService, "sendNotify")
    @patch.object(taskService.notifyService, "getNotifyList", return_value=[{"method": 5}])
    @patch.object(taskService, "jobMapper")
    def test_no_sync_run_remains_marked_for_ignore_setting(self, mapper, _notifications, send):
        mapper.getJobByTaskId.return_value = self.job
        taskService.updateJobTaskStatus(9, 2, taskList={2: [], 7: [], -1: []}, createTime=100)
        self.assertTrue(send.call_args.args[3])
        self.assertEqual(send.call_args.kwargs["context"]["files"], [])


if __name__ == "__main__":
    unittest.main()
