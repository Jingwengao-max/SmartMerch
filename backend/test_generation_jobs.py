import unittest

from generation_jobs import complete, create, event, fail, get


class GenerationJobsTests(unittest.TestCase):
    def test_tracks_and_updates_keyed_progress(self):
        create("job-progress")
        event("job-progress", "正在生成装饰 A", key="decor-a", status="running")
        event("job-progress", "已生成装饰 A", key="decor-a", status="done")
        event("job-progress", "正在合成", key="render", status="running")
        job = get("job-progress")
        self.assertEqual(job["status"], "running")
        self.assertEqual(len(job["events"]), 2)
        self.assertEqual(job["events"][0]["status"], "done")
        self.assertEqual(job["events"][0]["message"], "已生成装饰 A")

    def test_completes_and_fails_jobs(self):
        create("job-complete")
        complete("job-complete", {"jobId": "job-complete", "document": {}})
        self.assertEqual(get("job-complete")["status"], "completed")
        create("job-fail")
        fail("job-fail", "生成失败")
        self.assertEqual(get("job-fail")["status"], "failed")
        self.assertEqual(get("job-fail")["error"], "生成失败")


if __name__ == "__main__":
    unittest.main()
