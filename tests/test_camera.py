import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import create_app
from app.sensors.camera import camera


class CameraRouteTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app("default")
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    @patch("app.sensors.camera.routes.camera.capture_upper")
    def test_capture_failure_returns_503(self, mock_capture):
        mock_capture.side_effect = FileNotFoundError("fswebcam missing")
        resp = self.client.get("/camera/upper")
        self.assertEqual(resp.status_code, 503)

    @patch("app.sensors.camera.routes.send_file")
    @patch("app.sensors.camera.routes.camera.capture_lower")
    def test_capture_success_serves_file(self, mock_capture, mock_send_file):
        mock_send_file.return_value = "IMG"
        resp = self.client.get("/camera/lower")
        mock_capture.assert_called_once()
        self.assertEqual(resp.status_code, 200)


class CaptureTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "frame.jpg")

    def _fswebcam(self, writes):
        def run(cmd, **kwargs):
            if writes:
                with open(cmd[-1], "wb") as f:
                    f.write(b"\xff\xd8jpeg")
            return subprocess.CompletedProcess(cmd, 0, b"", b"stat: No such file or directory")

        return patch("app.sensors.camera.camera.subprocess.run", side_effect=run)

    def test_symlinked_device_is_resolved_for_fswebcam(self):
        # /dev/v4l/by-path names contain colons, which fswebcam can't open.
        target = os.path.join(self.tmp.name, "video0")
        open(target, "w").close()
        link = os.path.join(self.tmp.name, "usb-0:1.4:1.0-video-index0")
        os.symlink(target, link)
        with self._fswebcam(writes=True) as run:
            camera.capture(link, self.out, resolution="1280x960")
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[cmd.index("-d") + 1], os.path.realpath(target))

    def test_no_image_written_raises_and_stale_frame_is_gone(self):
        with open(self.out, "wb") as f:
            f.write(b"old frame")
        with self._fswebcam(writes=False):
            with self.assertRaises(camera.CaptureError):
                camera.capture("/dev/video9", self.out)
        self.assertFalse(os.path.exists(self.out))

    def test_capture_error_returns_503(self):
        app = create_app("default")
        app.config["TESTING"] = True
        with patch(
            "app.sensors.camera.routes.camera.capture_upper",
            side_effect=camera.CaptureError("no image"),
        ):
            resp = app.test_client().get("/camera/upper")
        self.assertEqual(resp.status_code, 503)


if __name__ == "__main__":
    unittest.main()
