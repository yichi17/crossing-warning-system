"""啟動順序：pygame 初始化、建立視窗、載入字型會長時間佔住 GIL，
必須在 link.start()（開始連線並每 50 ms 送 TOF）之前完成，否則送 TOF 的執行緒會停住，
間隔超過 500 ms 時 Pico 判定 ToF 逾時並進入 FAILSAFE（12/19 情境 2 實測 0.78 s）。"""
import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

import main as sim


def test_link_starts_after_window_and_font(monkeypatch, tmp_path):
    calls = []
    real_set_mode, real_sysfont = pygame.display.set_mode, pygame.font.SysFont
    real_start = sim.ProcessLink.start

    def set_mode(*a, **k):
        calls.append("set_mode")
        return real_set_mode(*a, **k)

    def sysfont(*a, **k):
        calls.append("font")
        return real_sysfont(*a, **k)

    def start(self):
        calls.append("link.start")
        return real_start(self)

    def run_scenarios(self, keys):
        calls.append("run_scenarios")

    monkeypatch.setattr(pygame.display, "set_mode", set_mode)
    monkeypatch.setattr(pygame.font, "SysFont", sysfont)
    monkeypatch.setattr(sim.ProcessLink, "start", start)
    monkeypatch.setattr(sim.App, "run_scenarios", run_scenarios)
    monkeypatch.setattr(pygame.event, "get", lambda: [pygame.event.Event(pygame.QUIT)])
    monkeypatch.setattr(sys, "argv", ["main.py", "--fake", "--run", "1"])
    monkeypatch.setattr(sim.config, "LOG_DIR", str(tmp_path))   # 紀錄檔寫到暫存目錄
    sim.main()
    # 畫面有多種字級，字型載入不只一次；全部都要在 link.start 之前
    start = calls.index("link.start")
    assert calls[0] == "set_mode", calls
    assert "font" in calls[:start] and "font" not in calls[start:], calls
    assert calls[start:] == ["link.start", "run_scenarios"], calls


class _StubQueue:
    def empty(self):
        return True


class _StubLink:
    def __init__(self):
        self.rx_queue, self.tof_source, self.published, self.sent = _StubQueue(), None, 0, []

    def publish_tof(self):
        self.published += 1

    def send(self, text):
        self.sent.append(text)


def test_app_step_publishes_tof_every_frame():
    lk = _StubLink()
    app = sim.App(lk, logger=None)
    for _ in range(3):
        app.step(1 / 60)
    assert lk.published == 3
    assert lk.tof_source is app.tof


def test_make_link_chooses_process_or_threaded(tmp_path):
    lk = sim.make_link(fake=True, port=None, log_path=tmp_path / "a.csv", threaded=False)
    assert isinstance(lk, sim.ProcessLink)
    lk2 = sim.make_link(fake=True, port=None, log_path=tmp_path / "b.csv", threaded=True)
    assert isinstance(lk2, sim.Link)
    lk2.stop()
