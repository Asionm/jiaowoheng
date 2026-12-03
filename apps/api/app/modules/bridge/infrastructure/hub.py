"""进程内扇出：设备下行帧与手机端任务事件的分发。

只负责实时性，不负责可靠性——帧的事实来源是数据库，桌面重连时由服务端按库内状态重新
推导补发（见 application/service.pending_frames）。多实例部署需要换成 platform.outbox 或
LISTEN/NOTIFY，本版本按单实例假设实现，理由见 docs/adr/0003-desktop-bridge.md。
"""

import queue
import threading
from typing import Any


class Hub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._devices: dict[str, list[queue.Queue]] = {}
        self._tasks: dict[str, list[queue.Queue]] = {}

    # ------------------------------------------------------ 设备下行
    def subscribe_device(self, device_id: Any) -> queue.Queue:
        return self._subscribe(self._devices, str(device_id))

    def unsubscribe_device(self, device_id: Any, listener: queue.Queue) -> None:
        self._unsubscribe(self._devices, str(device_id), listener)

    def push_device(self, device_id: Any, frame: dict) -> int:
        """返回投递到的活跃连接数；0 表示设备此刻没有消费者，帧留在库里等补发。"""
        return self._publish(self._devices, str(device_id), frame)

    def wait_device(self, device_id: Any, timeout: float) -> list:
        return self._wait(self._devices, str(device_id), timeout)

    def device_online(self, device_id: Any) -> bool:
        with self._lock:
            return bool(self._devices.get(str(device_id)))

    # ------------------------------------------------------ 手机端任务流
    def subscribe_task(self, task_id: Any) -> queue.Queue:
        return self._subscribe(self._tasks, str(task_id))

    def unsubscribe_task(self, task_id: Any, listener: queue.Queue) -> None:
        self._unsubscribe(self._tasks, str(task_id), listener)

    def publish_task(self, task_id: Any, line: dict) -> int:
        return self._publish(self._tasks, str(task_id), line)

    def wait_task(self, task_id: Any, timeout: float) -> list:
        return self._wait(self._tasks, str(task_id), timeout)

    # ------------------------------------------------------ 公共实现
    def _subscribe(self, store: dict, key: str) -> queue.Queue:
        listener: queue.Queue = queue.Queue()
        with self._lock:
            store.setdefault(key, []).append(listener)
        return listener

    def _unsubscribe(self, store: dict, key: str, listener: queue.Queue) -> None:
        with self._lock:
            listeners = store.get(key, [])
            if listener in listeners:
                listeners.remove(listener)
            if not listeners:
                store.pop(key, None)

    def _publish(self, store: dict, key: str, item: Any) -> int:
        with self._lock:
            listeners = list(store.get(key, []))
        for listener in listeners:
            listener.put(item)
        return len(listeners)

    def _wait(self, store: dict, key: str, timeout: float) -> list:
        with self._lock:
            listeners = list(store.get(key, []))
        drained = []
        for listener in listeners:
            while True:
                try:
                    drained.append(listener.get_nowait())
                except queue.Empty:
                    break
        if drained:
            return drained
        timer = max(0.0, timeout)
        for listener in listeners:
            try:
                drained.append(listener.get(timeout=timer))
                break
            except queue.Empty:
                continue
        for listener in listeners:
            while True:
                try:
                    drained.append(listener.get_nowait())
                except queue.Empty:
                    break
        return drained


# 单进程共享一个注册表；uvicorn 多 worker 时每个进程各自一份，补发逻辑保证不丢帧。
hub = Hub()
