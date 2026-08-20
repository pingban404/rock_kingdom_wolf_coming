# -*- coding: utf-8 -*-
"""音频监听与进程级音频捕获。

- LoopbackSource: 监听整个系统声音(默认输出设备的回环录音), 作为进程捕获失败的回退。
- ProcessSource: 通过 proctap (WASAPI 进程回环) 捕获指定进程的声音, 游戏声音照常从音箱播出。
- AudioDetector: 后台线程, 从音源采集音频与模板比对, 命中则通过 evq 发事件给主线程。
- list_audio_sessions: 枚举当前有音频会话的进程, 用于按名称定位游戏 PID。
"""

import threading
import time

from config import (
    SAMPLE_RATE, MATCH_RATE, CHUNK_SEC, BUFFER_SEC,
    THRESHOLD, HIT_THRESHOLD, DEBOUNCE_SEC,
)
from audio_matching import (
    load_templates, normalized_max_corr, spectral_score,
)


class LoopbackSource:
    """监听整个系统声音: 默认输出设备的回环录音"""

    def __init__(self, evq):
        self.evq = evq
        self._rec = None
        self._speaker_name = "?"

    def describe(self):
        return f"整个系统声音 ({self._speaker_name})"

    def open(self):
        import soundcard as sc
        try:
            speaker = sc.default_speaker()
            self._speaker_name = speaker.name
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
        except Exception as e:
            raise RuntimeError(f"无法打开系统声音监听(需要回环录音设备): {e}")
        self._rec = mic.recorder(samplerate=SAMPLE_RATE).__enter__()

    def read(self):
        return self._rec.record(numframes=int(SAMPLE_RATE * CHUNK_SEC))

    def close(self):
        if self._rec is not None:
            try:
                self._rec.__exit__(None, None, None)
            except Exception:
                pass
            self._rec = None


class AudioDetector(threading.Thread):
    """后台线程: 从音源采集音频, 与模板比对, 命中则发事件"""

    def __init__(self, evq, shared, source, fallback_source=None):
        super().__init__(daemon=True)
        self.evq = evq
        self.shared = shared   # {"success_on": bool, "fail_on": bool}
        self.source = source
        self.fallback_source = fallback_source
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        import numpy as np
        self.templates = load_templates(self.evq)
        if not self.templates:
            self.evq.put(("detector_down", "没有加载到任何比对音频 (请将 success.wav / fail.wav 放入 compare 文件夹)"))
            return
        try:
            self.source.open()
        except Exception as e:
            if self.fallback_source is not None:
                self.evq.put(("log", f"进程音频捕获失败, 退回监听整个系统声音 ({e})"))
                self.source = self.fallback_source
                try:
                    self.source.open()
                except Exception as e2:
                    self.evq.put(("detector_down", f"无法开始监听: {e2}"))
                    return
            else:
                self.evq.put(("detector_down", f"无法开始监听: {e}"))
                return
        self.evq.put(("log", f"开始监听 ({self.source.describe()})"))
        max_len = int(MATCH_RATE * BUFFER_SEC)
        buf = np.zeros(0, dtype=np.float32)
        next_ok = 0.0
        try:
            while not self._stop.is_set():
                try:
                    data = self.source.read()
                except StopIteration:
                    break
                mono = data.mean(axis=1).astype(np.float32)
                buf = np.concatenate((buf, mono[::SAMPLE_RATE // MATCH_RATE]))
                if len(buf) > max_len:
                    buf = buf[-max_len:]
                if time.monotonic() < next_ok:
                    continue
                best = None
                for name, variants in self.templates.items():
                    if not self.shared.get(f"{name}_on", True):
                        continue
                    th = HIT_THRESHOLD if name == "hit" else THRESHOLD
                    for tmpl, with_spec in variants:
                        c = normalized_max_corr(buf, tmpl)
                        if with_spec:
                            s = spectral_score(buf, tmpl)
                            # 双通道组合: 波形和频谱需同时有分量, 防止单通道弱匹配误触发
                            score = 0.6 * max(c, s) + 0.4 * min(c, s)
                        else:
                            s = 0.0
                            score = c
                        if score > th and (best is None or score > best[1]):
                            best = (name, c, s, score)
                if best:
                    self.evq.put(("trigger", best[0], best[1], best[2]))
                    buf = np.zeros(0, dtype=np.float32)
                    next_ok = time.monotonic() + DEBOUNCE_SEC
        except Exception as e:
            if not self._stop.is_set():
                self.evq.put(("detector_down", f"监听异常: {e}"))
        finally:
            try:
                self.source.close()
            except Exception:
                pass
        if self._stop.is_set():
            self.evq.put(("log", "监听已停止"))
        elif getattr(self.source, "_error", None):
            self.evq.put(("detector_down", f"监听中断: {self.source._error}"))


# ---------------- 进程级音频捕获 (proctap: WASAPI 进程回环) ----------------

def list_audio_sessions():
    """枚举当前有音频会话的进程, 返回 [(pid, name)]"""
    try:
        from pycaw.pycaw import AudioUtilities
    except ImportError:
        return []
    out = {}
    try:
        for s in AudioUtilities.GetAllSessions():
            if s.Process:
                out[s.Process.pid] = s.Process.name()
    except Exception:
        pass
    return sorted(out.items(), key=lambda x: x[1].lower())


class ProcessSource:
    """捕获指定进程的声音 (proctap / WASAPI 进程回环); 游戏声音照常从音箱播出"""

    def __init__(self, evq, pid, pname):
        self.evq = evq
        self.pid = pid
        self.pname = pname
        self._tap = None
        self._done = threading.Event()
        self._acc = []
        self._acc_frames = 0
        self._chunk_frames = int(SAMPLE_RATE * CHUNK_SEC)

    def describe(self):
        return f"指定进程 ({self.pname}, PID {self.pid})"

    def open(self):
        try:
            from proctap import ProcessAudioCapture
        except ImportError:
            raise RuntimeError("缺少 proctap 库, 请运行 pip install proc-tap")
        try:
            self._tap = ProcessAudioCapture(self.pid)
            self._tap.start()
        except Exception as e:
            self._tap = None
            raise RuntimeError(f"进程音频捕获启动失败: {e}")

    def read(self):
        import numpy as np
        last_data = time.time()
        while True:
            if self._done.is_set() or self._tap is None:
                raise StopIteration
            try:
                data = self._tap.read(timeout=0.5)
            except Exception as e:
                self.evq.put(("detector_down", f"进程音频捕获异常: {e}"))
                raise StopIteration
            if data:
                last_data = time.time()
                a = np.frombuffer(data, np.float32).reshape(-1, 2)  # 48kHz/2ch/float32
                self._acc.append(a)
                self._acc_frames += len(a)
                if self._acc_frames >= self._chunk_frames:
                    big = np.concatenate(self._acc)
                    chunk, rest = big[:self._chunk_frames], big[self._chunk_frames:]
                    self._acc = [rest] if len(rest) else []
                    self._acc_frames = len(rest)
                    return chunk
            elif time.time() - last_data > 10:
                self.evq.put(("detector_down", f"进程 {self.pname} 长时间无音频数据, 捕获已中断"))
                raise StopIteration

    def close(self):
        self._done.set()
        if self._tap is not None:
            try:
                self._tap.close()
            except Exception:
                pass
