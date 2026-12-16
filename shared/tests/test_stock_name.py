"""shared/stock_name 懒加载线程安全回归测试。"""

import threading
import time
from pathlib import Path
from unittest.mock import patch

from shared import stock_name


def test_concurrent_resolve_waits_for_initial_load():
    """首个线程加载慢时，并发调用不得看到空名称（旧实现先置 _LOADED=True 会漏名）。"""
    stock_name._LOADED = False
    stock_name._NAME_CACHE.clear()

    started = threading.Event()
    release = threading.Event()
    original_read_text = Path.read_text

    def slow_read_text(path, *args, **kwargs):
        if path.name == "astock_code_name.json":
            started.set()
            release.wait(timeout=2)
        return original_read_text(path, *args, **kwargs)

    results: dict[str, str] = {}

    def first_worker():
        results["first"] = stock_name.resolve_name("600519.SH")

    def second_worker():
        results["second"] = stock_name.resolve_name("000001.SZ")

    with patch.object(Path, "read_text", slow_read_text):
        first = threading.Thread(target=first_worker)
        first.start()
        assert started.wait(timeout=2), "首个线程未进入快照读取"

        second = threading.Thread(target=second_worker)
        second.start()
        time.sleep(0.05)
        release.set()
        first.join(timeout=3)
        second.join(timeout=3)

    assert not first.is_alive() and not second.is_alive()
    assert results["first"], "首个线程应解析到名称"
    assert results["second"], "并发第二个线程不得在加载途中返回空名称"
