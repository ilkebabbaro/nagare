import threading
import time
import unittest
from contextlib import nullcontext

from nagare_host import proc
from nagare_host.config import Limits
from nagare_host.errors import INTERNAL, INTERNAL_MESSAGE, NOT_FOUND, UPLOAD_INVALID, Cancelled, HostError
from nagare_host.jobs import EVENT_INTERVAL, FINAL_STATUSES, JobManager

JOB_KEYS = ["id", "kind", "title", "status", "stage", "detail", "progress", "speed", "eta",
            "file", "files", "poundsad", "error", "createdAt", "updatedAt"]


class Recorder:
    """Collects emitted job snapshots, like the server would send them."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []

    def __call__(self, snapshot):
        with self._lock:
            self._events.append(snapshot)

    def events(self, job):
        with self._lock:
            return [event for event in self._events if event["id"] == job.id]

    def statuses(self, job):
        return [event["status"] for event in self.events(job)]

    def wait_final(self, job, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            events = self.events(job)
            if events and events[-1]["status"] in FINAL_STATUSES:
                return events[-1]
            time.sleep(0.01)
        raise AssertionError(f"job {job.id} did not finish: {self.statuses(job)}")


class JobsTestCase(unittest.TestCase):
    def setUp(self):
        self.events = Recorder()
        self.manager = self.make_manager(Limits())

    def make_manager(self, limits):
        manager = JobManager(self.events, limits)
        self.addCleanup(manager.shutdown)
        return manager


class JobStateTest(JobsTestCase):
    def test_create_emits_the_initial_snapshot_at_once(self):
        job = self.manager.create("download", "Me at the zoo")
        self.assertRegex(job.id, r"^j[0-9a-f]{12}$")
        self.assertEqual(self.events.events(job), [job.snapshot()])
        snapshot = job.snapshot()
        self.assertEqual(list(snapshot), JOB_KEYS)
        self.assertEqual((snapshot["kind"], snapshot["title"], snapshot["status"]),
                         ("download", "Me at the zoo", "queued"))
        upload = self.manager.create("convert", "clip.mov", status="running")
        self.assertEqual(self.events.statuses(upload), ["running"])

    def test_create_rejects_bad_arguments(self):
        with self.assertRaises(ValueError):
            self.manager.create("stream", "x")
        with self.assertRaises(ValueError):
            self.manager.create("download", "x", status="done")

    def test_update_throttles_progress_but_not_stage_changes(self):
        job = self.manager.create("download", "x")
        job.update(stage="download", detail="video")
        job.update(progress=0.1)
        job.update(progress=0.2, speed=1000, eta=9)
        time.sleep(EVENT_INTERVAL + 0.05)
        job.update(progress=0.3)
        job.update(detail="audio")
        job.update(detail="audio")  # no change, no event
        events = self.events.events(job)
        self.assertEqual([(e["stage"], e["detail"], e["progress"]) for e in events[1:]],
                         [("download", "video", None), ("download", "video", 0.3), ("download", "audio", 0.3)])
        self.assertEqual(job.snapshot()["speed"], 1000)

    def test_files_and_poundsad(self):
        job = self.manager.create("download", "x")
        self.assertEqual((job.snapshot()["files"], job.snapshot()["poundsad"]), ([], None))
        job.update(progress=0.1)  # throttled: the next ones must still go out at once
        names = ["a [clip 00m01s-00m02s].mp4", "a [clip 00m05s-00m06s].mp4"]
        job.update(file=names[0], files=names)
        names.append("changed later by the caller")
        job.update(poundsad={"ok": False, "error": {"code": "POUNDSAD_CLOSED", "message": "PoundSad è chiuso."}})
        events = self.events.events(job)
        self.assertEqual([(e["files"], e["poundsad"]) for e in events[-2:]], [
            (names[:2], None),
            (names[:2], {"ok": False, "error": {"code": "POUNDSAD_CLOSED", "message": "PoundSad è chiuso."}})])
        self.assertEqual(job.snapshot()["files"], names[:2])
        job.update(files=tuple(names[:2]))  # the same list: no event
        self.assertEqual(len(self.events.events(job)), len(events))

    def test_update_rejects_unknown_fields(self):
        job = self.manager.create("download", "x")
        with self.assertRaises(ValueError):
            job.update(status="done")

    def test_attach_after_cancel_terminates_the_process(self):
        job = self.manager.create("convert", "x", status="running")
        self.manager.cancel(job.id)
        child = proc.spawn(["sleep", "30"])
        job.attach(child)
        self.assertEqual(child.wait(timeout=5), -15)
        child.stdout.close()
        child.stderr.close()


class JobRunTest(JobsTestCase):
    def test_work_that_returns_is_done(self):
        job = self.manager.create("download", "x")

        def work(running_job):
            self.assertIs(running_job, job)
            job.update(stage="download", progress=0.5, speed=10, eta=3)
            job.data["path"] = "/tmp/x.mp4"
            job.update(file="x.mp4")

        self.manager.submit(job, work, pool="download")
        final = self.events.wait_final(job)
        self.assertEqual(self.events.statuses(job), ["queued", "running", "running", "running", "done"])
        self.assertEqual((final["file"], final["error"], final["speed"], final["eta"]), ("x.mp4", None, None, None))
        self.assertEqual(final, job.snapshot())

    def test_failures(self):
        def raise_host_error(job):
            raise HostError("DOWNLOAD_FAILED", "Download non riuscito.")

        def raise_bug(job):
            raise KeyError("boom")

        def raise_cancelled(job):
            raise Cancelled()

        expected = [(raise_host_error, "error", {"code": "DOWNLOAD_FAILED", "message": "Download non riuscito."}),
                    (raise_bug, "error", {"code": INTERNAL, "message": INTERNAL_MESSAGE}),
                    (raise_cancelled, "canceled", None)]
        for work, status, error in expected:
            with self.subTest(work=work.__name__):
                job = self.manager.create("download", "x")
                with self.assertLogs("nagare_host.jobs") if work is raise_bug else nullcontext():
                    self.manager.submit(job, work, pool="download")
                    final = self.events.wait_final(job)
                self.assertEqual((final["status"], final["error"]), (status, error))

    def test_upload_phase_job_is_queued_until_a_worker_is_free(self):
        manager = self.make_manager(Limits(convert_workers=1))
        release = threading.Event()
        blocker = manager.create("convert", "first")
        manager.submit(blocker, lambda job: release.wait(5), pool="convert")
        job = manager.create("convert", "second", status="running")
        manager.submit(job, lambda job: None, pool="convert")
        self.assertEqual(job.snapshot()["status"], "queued")
        release.set()
        self.events.wait_final(job)
        self.assertEqual(self.events.statuses(job), ["running", "queued", "running", "done"])

    def test_pool_size_bounds_concurrency(self):
        manager = self.make_manager(Limits(download_workers=2))
        release = threading.Event()
        running = []
        lock = threading.Lock()

        def work(job):
            with lock:
                running.append(job.id)
            release.wait(5)

        jobs = [manager.create("download", str(i)) for i in range(3)]
        for job in jobs:
            manager.submit(job, work, pool="download")
        time.sleep(0.2)
        self.assertEqual(len(running), 2)
        self.assertEqual(sorted(job.snapshot()["status"] for job in jobs), ["queued", "running", "running"])
        release.set()
        for job in jobs:
            self.assertEqual(self.events.wait_final(job)["status"], "done")

    def test_submit_twice_is_a_bug(self):
        job = self.manager.create("download", "x")
        release = threading.Event()
        self.manager.submit(job, lambda job: release.wait(5), pool="download")
        with self.assertRaises(RuntimeError):
            self.manager.submit(job, lambda job: None, pool="download")
        release.set()
        self.events.wait_final(job)
        self.manager.submit(job, lambda job: None, pool="download")  # finished: a no-op


class CancelTest(JobsTestCase):
    def test_cancel_a_running_job_stops_its_process(self):
        job = self.manager.create("download", "x")
        attached = threading.Event()

        def work(job):
            def on_line(line):
                attached.set()

            streamed = proc.run_streaming(job, ["sh", "-c", "echo started; exec sleep 30"], on_line)
            job.raise_if_cancelled()
            raise HostError("DOWNLOAD_FAILED", f"exit {streamed.returncode}")

        self.manager.submit(job, work, pool="download")
        self.assertTrue(attached.wait(5))
        started = time.monotonic()
        self.manager.cancel(job.id)
        final = self.events.wait_final(job)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual((final["status"], final["error"]), ("canceled", None))

    def test_any_error_after_a_cancel_counts_as_canceled(self):
        job = self.manager.create("download", "x")
        cancelled = threading.Event()

        def work(job):
            cancelled.wait(5)
            raise HostError("DOWNLOAD_FAILED", "killed")

        self.manager.submit(job, work, pool="download")
        time.sleep(0.05)
        self.manager.cancel(job.id)
        cancelled.set()
        self.assertEqual(self.events.wait_final(job)["status"], "canceled")

    def test_cancel_a_queued_job_ends_it_at_once(self):
        manager = self.make_manager(Limits(download_workers=1))
        release = threading.Event()
        blocker = manager.create("download", "first")
        manager.submit(blocker, lambda job: release.wait(5), pool="download")
        job = manager.create("download", "second")
        ran, cleaned = [], []
        job.add_cleanup(lambda: cleaned.append(threading.current_thread()))
        manager.submit(job, lambda job: ran.append(job), pool="download")
        manager.cancel(job.id)
        self.assertEqual(job.snapshot()["status"], "canceled")
        self.assertEqual(cleaned, [threading.current_thread()])
        release.set()
        self.events.wait_final(blocker)
        manager.shutdown()
        self.assertEqual(ran, [])
        self.assertEqual(self.events.statuses(job), ["queued", "canceled"])

    def test_cancel_during_upload_and_late_submit(self):
        job = self.manager.create("convert", "clip.mov", status="running")
        cleaned = []
        job.add_cleanup(lambda: cleaned.append("temp file"))
        self.manager.cancel(job.id)
        self.manager.cancel(job.id)  # idempotent
        self.assertEqual(cleaned, ["temp file"])
        self.manager.submit(job, lambda job: self.fail("must not run"), pool="convert")
        self.assertEqual(self.events.statuses(job), ["running", "canceled"])

    def test_cancel_hooks(self):
        job = self.manager.create("download", "x")
        calls = []
        inside = threading.Event()
        release = threading.Event()

        def work(job):
            job.on_cancel(lambda: 1 / 0)  # a failing hook does not stop the others
            remove = job.on_cancel(lambda: calls.append("removed"))
            job.on_cancel(lambda: calls.append(("hook", job.cancelled, threading.current_thread())))
            remove()
            remove()  # harmless twice
            inside.set()
            release.wait(5)
            job.on_cancel(lambda: calls.append("late"))  # canceled already: runs at once, here
            job.update(stage="send")  # a canceled job may still report, then end done

        self.manager.submit(job, work, pool="download")
        self.assertTrue(inside.wait(5))
        with self.assertLogs("nagare_host.jobs", "ERROR"):
            self.manager.cancel(job.id)
        self.manager.cancel(job.id)  # hooks run once
        self.assertEqual(calls, [("hook", True, threading.current_thread())])
        release.set()
        final = self.events.wait_final(job)
        self.assertEqual(calls[1:], ["late"])
        self.assertEqual((final["status"], final["stage"]), ("done", "send"))

    def test_cancel_hooks_of_a_finished_job_never_run(self):
        job = self.manager.create("download", "x")
        calls = []
        self.manager.submit(job, lambda job: job.on_cancel(lambda: calls.append(1)) and None, pool="download")
        self.events.wait_final(job)
        self.manager.cancel(job.id)
        self.assertEqual(calls, [])

    def test_unknown_job(self):
        for call in (self.manager.get, self.manager.cancel):
            with self.assertRaises(HostError) as caught:
                call("j000000000000")
            self.assertEqual(caught.exception.code, NOT_FOUND)

    def test_fail_outside_the_pools(self):
        job = self.manager.create("convert", "clip.mov", status="running")
        cleaned = []
        job.add_cleanup(lambda: cleaned.append(1))
        self.manager.fail(job, HostError(UPLOAD_INVALID, "Caricamento interrotto."))
        self.assertEqual(job.snapshot()["error"], {"code": UPLOAD_INVALID, "message": "Caricamento interrotto."})
        self.assertEqual(cleaned, [1])


class CleanupTest(JobsTestCase):
    def test_cleanups_run_once_in_reverse_order_despite_failures(self):
        job = self.manager.create("download", "x")
        order = []
        job.add_cleanup(lambda: order.append(1))
        job.add_cleanup(lambda: 1 / 0)
        job.add_cleanup(lambda: order.append(3))
        with self.assertLogs("nagare_host.jobs", "ERROR"):
            self.manager.submit(job, lambda job: None, pool="download")
            self.events.wait_final(job)
        self.assertEqual(order, [3, 1])
        self.manager.cancel(job.id)  # already final: nothing runs again
        job.add_cleanup(lambda: order.append("late"))  # runs at once
        self.assertEqual(order, [3, 1, "late"])

    def test_updates_after_the_end_are_ignored(self):
        job = self.manager.create("download", "x")
        self.manager.submit(job, lambda job: None, pool="download")
        self.events.wait_final(job)
        count = len(self.events.events(job))
        job.update(stage="postprocess", progress=1)
        self.assertEqual(len(self.events.events(job)), count)
        self.assertEqual(job.snapshot()["stage"], None)


class ShutdownTest(JobsTestCase):
    def test_shutdown_cancels_everything_and_runs_cleanups(self):
        manager = self.make_manager(Limits(download_workers=1))
        cleaned = []
        attached = threading.Event()

        def work(job):
            job.add_cleanup(lambda: cleaned.append("running"))
            proc.run_streaming(job, ["sh", "-c", "echo started; exec sleep 30"], lambda line: attached.set())
            job.raise_if_cancelled()

        running = manager.create("download", "running")
        manager.submit(running, work, pool="download")
        queued = manager.create("download", "queued")
        queued.add_cleanup(lambda: cleaned.append("queued"))
        manager.submit(queued, work, pool="download")
        upload = manager.create("convert", "upload", status="running")
        upload.add_cleanup(lambda: cleaned.append("upload"))
        stray = proc.spawn(["sleep", "30"])  # e.g. a probe in flight, outside any job
        self.assertTrue(attached.wait(5))

        started = time.monotonic()
        manager.shutdown()
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(sorted(cleaned), ["queued", "running", "upload"])
        for job in (running, queued, upload):
            self.assertEqual(job.snapshot()["status"], "canceled")
        self.assertEqual(stray.wait(timeout=5), -15)
        stray.stdout.close()
        stray.stderr.close()
        with self.assertRaises(HostError):
            manager.create("download", "late")


if __name__ == "__main__":
    unittest.main()
