"""Camera capture thread (Qt). Frames are conflated: the GUI always gets the newest one."""

import logging
import threading

from PySide6.QtCore import QThread, Signal

from .frame import frame_to_celsius, frame_to_raw_bytes, open_camera

log = logging.getLogger("m256app.camera")


class CameraWorker(QThread):
    opened = Signal(str)       # backend name
    failed = Signal(str)       # user-facing error message
    frameReady = Signal()      # a new frame can be fetched with take()

    def __init__(self, index, poll_interval_ms, parent=None):
        super().__init__(parent)
        self.index, self.poll_ms = index, poll_interval_ms
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest = None
        self._pending = False

    def stop(self):
        self._stop.set()

    def take(self):
        """(temps, raw bytes) of the newest frame, or None."""
        with self._lock:
            self._pending = False
            return self._latest

    def run(self):
        cap = None
        try:
            cap, backend = open_camera(self.index)
            self.opened.emit(backend)
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    raise RuntimeError("Camera stopped delivering frames.")
                try:
                    item = (frame_to_celsius(frame), frame_to_raw_bytes(frame))
                except ValueError as exc:
                    log.warning("Skipping bad frame: %s", exc)
                    continue
                with self._lock:
                    self._latest = item
                    emit = not self._pending
                    self._pending = True
                if emit:
                    self.frameReady.emit()
                self.msleep(self.poll_ms)
        except Exception as exc:   # surfaced to the user in a dialog by the main window
            log.exception("Camera thread failed")
            self.failed.emit(str(exc))
        finally:
            if cap is not None:
                cap.release()
