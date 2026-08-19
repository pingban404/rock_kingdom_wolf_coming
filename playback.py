# -*- coding: utf-8 -*-
"""音频播放管理。

单线程播放器, 启动时预加载所有音效; 新命令到来时打断当前播放,
立即按新倍率从头播放。闪现音效 flash.wav 与可选音效共享同一播放队列。
热刷新: 主线程触发 reload_sounds() 后, 工作线程重新扫描 SOUND_FILES 中尚未加载的新音效。
"""

import os
import queue
import threading
import time

from config import FLASH_WAV, FLASH_GAIN
from media import SOUND_FILES, resolve_sound, read_audio_file


class PlaybackManager:
    """单线程播放器: 预加载音频; 新命令打断当前播放, 立即按新倍率从头播放"""

    def __init__(self, evq):
        self.evq = evq
        self.gen = 0
        self._protect_until = 0.0   # 保护窗口结束时间: 期间不允许打断
        self.cmd = queue.Queue(maxsize=1)   # 只保留最新一条命令
        self._audio = {}
        self._speaker = None
        self._nch = 2
        self.sound_gain = 1.0   # 音效播放音量(0~1, 界面可调)
        self._reload_event = threading.Event()   # 热刷新音效列表的信号
        threading.Thread(target=self._worker, daemon=True).start()

    def reload_sounds(self):
        """主线程调用: 触发工作线程重新扫描 SOUND_FILES, 预加载新增音效(已加载的不重复)"""
        self._reload_event.set()

    def play(self, rate, sound="aowu", flash=True, protect_sec=0):
        """请求播放 (可选闪现音效 +) 选定音效(倍率 rate); 若有正在播放的音效则打断。
        protect_sec>0 时, 该次播放开始的 protect_sec 秒内不允许任何打断"""
        self.gen += 1
        if protect_sec > 0:
            self._protect_until = time.monotonic() + protect_sec
        try:
            self.cmd.get_nowait()
        except queue.Empty:
            pass
        try:
            self.cmd.put_nowait((rate, sound, flash, self.gen))
        except queue.Full:
            pass

    def stop(self):
        """打断当前播放(不播放新内容); 保护窗口内不生效, 返回是否执行了打断"""
        if time.monotonic() < self._protect_until:
            return False
        self.gen += 1
        return True

    def _interrupted(self, gen):
        if time.monotonic() < self._protect_until:
            return False
        return self.gen != gen

    # ---------- 工作线程 ----------
    def _worker(self):
        self._preload()
        while True:
            if self._reload_event.is_set():
                self._reload_event.clear()
                self._preload_new()
            try:
                rate, sound, flash, gen = self.cmd.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                self._play_sequence(rate, sound, flash, gen)
            except Exception as e:
                self.evq.put(("error", f"播放异常: {e}"))

    def _preload(self):
        try:
            import soundcard as sc
            from scipy.signal import resample_poly  # noqa: F401  提前导入, 避免首次播放卡顿
        except ImportError as e:
            self.evq.put(("error", f"缺少播放依赖: {e}"))
            return
        try:
            self._speaker = sc.default_speaker()
            nch = getattr(self._speaker, "channels", 2)
            try:
                nch = int(nch)
            except Exception:
                nch = 2
            self._nch = nch if nch >= 1 else 2
        except Exception as e:
            self.evq.put(("error", f"无法打开播放设备: {e}"))
        for path in [FLASH_WAV] + [p for _, p in SOUND_FILES.values()]:
            if not os.path.exists(path):
                self.evq.put(("error", f"找不到播放音频: {path}"))
                continue
            try:
                data, sr = read_audio_file(path)
                self._audio[path] = (data, sr)
                self.evq.put(("log", f"已预加载音频: {os.path.basename(path)} ({len(data) / sr:.1f}s)"))
            except Exception as e:
                self.evq.put(("error", f"读取 {os.path.basename(path)} 失败: {e}"))

    def _preload_new(self):
        """热刷新: 只加载 SOUND_FILES 中尚未预加载的新音效; 已加载的(包括路径未变的)直接跳过"""
        for key, (disp, path) in SOUND_FILES.items():
            if path in self._audio:
                continue
            if not os.path.exists(path):
                self.evq.put(("error", f"找不到播放音频: {path}"))
                continue
            try:
                data, sr = read_audio_file(path)
                self._audio[path] = (data, sr)
                self.evq.put(("log", f"已预加载音频: {os.path.basename(path)} ({len(data) / sr:.1f}s)"))
            except Exception as e:
                self.evq.put(("error", f"读取 {os.path.basename(path)} 失败: {e}"))

    def _play_sequence(self, rate, sound, flash, gen):
        if self._interrupted(gen):
            return
        seq = [(FLASH_WAV, 1.0, FLASH_GAIN)] if flash else []
        seq.append((resolve_sound(sound)[1], rate, self.sound_gain))
        for path, r, gain in seq:
            if self._interrupted(gen):
                break
            self._play_file(path, r, gain, gen)
        if self._interrupted(gen):
            self.evq.put(("log", "播放已打断"))

    def _play_file(self, path, r, gain, gen):
        import numpy as np
        cached = self._audio.get(path)
        if cached is None:
            self.evq.put(("error", f"播放音频未预加载: {os.path.basename(path)}"))
            return
        data, sr = cached
        if r != 1.0:
            from fractions import Fraction
            from scipy.signal import resample_poly
            f = Fraction(r).limit_denominator(200)
            data = resample_poly(data, f.denominator, f.numerator, axis=0).astype(np.float32)
        if gain != 1.0:
            data = np.clip(data * gain, -1.0, 1.0)
        if self._interrupted(gen):
            return
        nch = self._nch
        if data.shape[1] != nch:
            if data.shape[1] == 1:
                data = np.repeat(data, nch, axis=1)
            elif data.shape[1] > nch:
                data = data[:, :nch]
            else:
                data = np.pad(data, ((0, 0), (0, nch - data.shape[1])))
        if self._speaker is None:
            self.evq.put(("error", "无法打开播放设备"))
            return
        block = max(int(sr * 0.08), 1)   # 80ms 一块, 便于快速打断
        try:
            with self._speaker.player(samplerate=sr) as player:
                for i in range(0, len(data), block):
                    if self._interrupted(gen):
                        break
                    player.play(data[i:i + block])
        except Exception as e:
            if not self._interrupted(gen):
                self.evq.put(("error", f"播放 {os.path.basename(path)} 失败: {e}"))
