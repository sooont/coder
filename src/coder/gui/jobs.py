"""Small job slots with cancellation and stale-result suppression across project changes."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..config import Cancelled, CoderError


@dataclass
class Job:
    cancel: threading.Event
    done: Callable
    fail: Callable
    progress: Callable | None


class Jobs(QObject):
    arrived = Signal(str, object, str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.current = {}
        self.arrived.connect(self.dispatch, Qt.ConnectionType.QueuedConnection)

    def start(self, name, work, done, fail, progress=None):
        self.stop(name)
        job = Job(threading.Event(), done, fail, progress)
        self.current[name] = job

        def emit(kind, value):
            if not job.cancel.is_set():
                try:
                    self.arrived.emit(name, job, kind, value)
                except RuntimeError:
                    pass  # The owning window has already been destroyed.

        def run():
            try:
                result = work(job.cancel, lambda value: emit("progress", value))
            except Cancelled:
                return
            except (CoderError, OSError) as exc:
                emit("fail", str(exc))
            except Exception as exc:  # noqa: BLE001 - last boundary for a background GUI thread
                logging.getLogger(__name__).error("Coder job %s failed (%s)", name, type(exc).__name__)
                emit("fail", "暂时无法完成，请检查项目和模型设置。")
            else:
                emit("done", result)

        threading.Thread(target=run, name=f"coder-{name}", daemon=True).start()
        return job

    @Slot(str, object, str, object)
    def dispatch(self, name, job, kind, result):
        if job.cancel.is_set() or self.current.get(name) is not job:
            return
        if kind != "progress":
            self.current.pop(name)
        handler = getattr(job, kind)
        if handler:
            handler(result)

    def stop(self, name: str):
        old = self.current.pop(name, None)
        if old:
            old.cancel.set()

    def stop_all(self):
        for name in list(self.current):
            self.stop(name)
