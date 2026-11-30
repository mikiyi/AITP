"""评测僵尸跑批回收调度：定期把心跳超时的 running run 置 failed。

worker 进程崩溃后，run 会永久停在 running（resume 拒绝、cancel 无人消费）。
这里用一条旁路线程按固定周期调用 eval_runner.reap_stale_runs 兜底收尾。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..db.connection import get_standalone_conn

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_schedulers: dict[str, tuple[threading.Thread, threading.Event]] = {}
#: 回收周期；远小于 STALE_TIMEOUT_SECONDS(300s)，保证超时后最多一个周期内被收掉
_INTERVAL_SECONDS = 60.0


def _reap_once(db_path: Path) -> None:
    # 延迟导入，避免与 services 包内其它模块形成导入环
    from . import eval_runner

    conn = get_standalone_conn(db_path)
    try:
        eval_runner.reap_stale_runs(conn)
    finally:
        conn.close()


def _loop(db_path: Path, stop: threading.Event) -> None:
    while True:
        try:
            _reap_once(db_path)
        except Exception:  # noqa: BLE001 - 回收线程不能因单次失败退出
            logger.warning("评测 reaper 回收失败", exc_info=True)
        if stop.wait(_INTERVAL_SECONDS):
            return


def start_scheduler(db_path: Path) -> None:
    key = str(db_path)
    with _lock:
        existing = _schedulers.get(key)
        if existing is not None and existing[0].is_alive():
            return
        stop = threading.Event()
        thread = threading.Thread(
            target=_loop, args=(db_path, stop), name="aitp-eval-reaper", daemon=True
        )
        _schedulers[key] = (thread, stop)
        thread.start()


def stop_scheduler(db_path: Path | None = None) -> None:
    with _lock:
        keys = [str(db_path)] if db_path is not None else list(_schedulers)
        for key in keys:
            item = _schedulers.pop(key, None)
            if item is not None:
                item[1].set()
