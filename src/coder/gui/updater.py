"""Check and download in the existing notice strip, with an explicit install decision."""

from __future__ import annotations

from shiboken6 import isValid

from .. import updates
from ..config import CoderError


def check_updates(window):
    jobs = window.jobs
    if "update" in jobs.current or window.approval:
        return

    def fail(message):
        window.notice(message, [("重新检查", window.check_updates)])

    def cancel():
        jobs.stop("update")
        window.notice("已取消更新。")

    def occupied():
        if (
            window.busy
            or window.approval
            or window.settings_form
            or window.draft.dirty
            or window.input.raw()
            or window.pending
            or window.when_ready
        ):
            window.notice("有正在进行的任务、未发送的消息或未保存的内容，请处理后再更新。")
            return True
        return False

    def offer(release):
        if not release.available:
            window.notice(release.summary)
            return
        label = "更新并重启" if release.name.endswith("-Setup.exe") else "下载更新"
        window.notice(
            release.summary, [(label, lambda: fetch(release)), ("稍后", window.dismiss_notice)]
        )

    def fetch(release):
        if occupied():
            return
        title = window.notice("正在下载 Coder…", [("取消下载", cancel)])

        def progress(percent):
            if isValid(title):
                title.setText(f"正在下载 Coder {release.version}  ·  {percent}%")

        def ready(path):
            if occupied():
                return
            try:
                result = updates.install(release, path, reopen=True)
            except (OSError, CoderError) as exc:
                fail(f"更新未能启动。{exc}")
                return
            if release.name.endswith("-Setup.exe"):
                window.close()
            else:
                window.notice(result)

        jobs.start(
            "update",
            lambda stop, report: updates.download(release, stop, report),
            ready,
            fail,
            progress,
        )

    window.notice("正在检查 GitHub 正式版…", [("取消", cancel)])
    jobs.start("update", lambda stop, _: updates.check(stop), offer, fail)
