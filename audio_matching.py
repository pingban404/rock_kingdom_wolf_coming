# -*- coding: utf-8 -*-
"""音频/图片匹配算法与比对模板加载。

- normalized_max_corr / spectral_score: 对监听缓冲区与比对音频模板做归一化互相关。
- image_contains: 在截图中匹配异色标签模板图, 用于战斗内出异色判定。
- load_templates: 在监听线程启动时一次性加载 compare/*.wav, 重采样到 MATCH_RATE。
"""

import os

from config import (
    SUCCESS_WAV, FAIL_WAV, HIT_WAV, HIT2_WAV, SHINY_TRIGGER_WAV,
    MATCH_RATE, BUFFER_SEC,
)
from media import read_audio_file


def normalized_max_corr(signal, template):
    """返回 signal 中与 template 的最大归一化互相关系数 (0~1)"""
    import numpy as np
    if len(signal) < len(template):
        return 0.0
    s = signal.astype(np.float64)
    t = template.astype(np.float64)
    # 预加重: 增强中高频瞬态, 减小低频背景音乐对匹配的干扰
    s = s[1:] - 0.95 * s[:-1]
    t = t[1:] - 0.95 * t[:-1]
    from scipy.signal import correlate
    try:
        corr = correlate(s, t, mode="valid", method="fft")
    except TypeError:  # 旧版 scipy 没有 method 参数
        corr = correlate(s, t, mode="valid")
    t_energy = float(np.dot(t, t))
    cs = np.concatenate(([0.0], np.cumsum(s * s)))
    win = cs[len(t):] - cs[:-len(t)]
    denom = np.sqrt(t_energy * win)
    denom[denom < 1e-12] = 1e-12
    return float(np.max(corr / denom))


def spectral_score(signal, template):
    """基于对数频谱的相关度(0~1): 对背景音乐、相位抖动更鲁棒"""
    import numpy as np
    from scipy.signal import stft, fftconvolve
    if len(signal) < len(template):
        return 0.0
    nperseg, noverlap = 512, 256
    _, _, S = stft(signal.astype(np.float64), fs=1.0, nperseg=nperseg, noverlap=noverlap)
    _, _, T = stft(template.astype(np.float64), fs=1.0, nperseg=nperseg, noverlap=noverlap)
    if T.shape[1] < 2 or S.shape[1] < T.shape[1]:
        return 0.0
    S = np.log1p(np.abs(S))
    T = np.log1p(np.abs(T))
    Tn = T - T.mean(axis=1, keepdims=True)   # 每频段去均值: 抑制平稳背景音乐
    L = T.shape[1]
    corr = fftconvolve(S, Tn[:, ::-1], mode="valid", axes=1)  # (频段, 偏移)
    t_energy = (Tn * Tn).sum(axis=1)
    cs = np.concatenate((np.zeros((S.shape[0], 1)), np.cumsum(S * S, axis=1)), axis=1)
    win = cs[:, L:] - cs[:, :-L]
    denom = np.sqrt(np.maximum(win, 1e-12) * np.maximum(t_energy, 1e-12)[:, None])
    per = corr / denom
    w = t_energy / t_energy.max()           # 按模板频段能量加权, 忽略模板无能量的频段
    return float(np.max((per * w[:, None]).sum(axis=0) / w.sum()))


def image_contains(shot, tpl_gray):
    """判断截图中是否出现模板图片, 返回最大归一化相关度(0~1)"""
    import numpy as np
    from scipy.signal import fftconvolve
    scr = np.asarray(shot.convert("L"), dtype=np.float64)
    tpl = np.asarray(tpl_gray, dtype=np.float64)
    if tpl.shape[0] > scr.shape[0] or tpl.shape[1] > scr.shape[1]:
        return 0.0
    t = tpl - tpl.mean()
    s = scr - scr.mean()
    corr = fftconvolve(s, t[::-1, ::-1], mode="valid")
    te = float((t * t).sum())
    ii = np.zeros((scr.shape[0] + 1, scr.shape[1] + 1))
    ii[1:, 1:] = np.cumsum(np.cumsum(s * s, axis=0), axis=1)
    h, w = tpl.shape
    win = ii[h:, w:] - ii[:-h, w:] - ii[h:, :-w] + ii[:-h, :-w]
    denom = np.sqrt(np.maximum(win * te, 1e-12))
    return float((corr / denom).max())


def load_templates(evq):
    """加载比对音频模板(在监听线程内调用, 避免阻塞界面)"""
    try:
        import numpy as np
        from scipy.signal import resample_poly
    except ImportError as e:
        evq.put(("detector_down", f"缺少依赖, 无法加载比对音频: {e}"))
        return {}
    templates = {}
    for name, path in (("success", SUCCESS_WAV), ("fail", FAIL_WAV),
                       ("hit", HIT_WAV), ("hit", HIT2_WAV),
                       ("shiny", SHINY_TRIGGER_WAV)):
        if not os.path.exists(path):
            evq.put(("log", f"警告: 未找到比对音频 {path}"))
            continue
        try:
            data, sr = read_audio_file(path)
        except Exception as e:
            evq.put(("log", f"警告: 无法读取比对音频 {path}: {e}"))
            continue
        mono = data.mean(axis=1)
        if sr != MATCH_RATE:
            mono = resample_poly(mono, MATCH_RATE, sr).astype(np.float32)
        if len(mono) > MATCH_RATE * BUFFER_SEC:
            evq.put(("log", f"警告: {os.path.basename(path)} 时长超过缓冲区, 可能无法匹配"))
        templates.setdefault(name, []).append((mono, True))
        evq.put(("log", f"已加载模板 {name}: {os.path.basename(path)} ({len(mono) / MATCH_RATE:.2f}s)"))
        if name == "hit":
            # 球命中实际音效可能带变速/变调, 生成 ±5% 变体(仅波形匹配, 省 CPU)
            from fractions import Fraction
            for mult in (0.95, 1.05):
                f = Fraction(mult).limit_denominator(40)
                v = resample_poly(mono, f.numerator, f.denominator).astype(np.float32)
                templates[name].append((v, False))
                evq.put(("log", f"已加载模板 {name}: {os.path.basename(path)} @x{mult} ({len(v) / MATCH_RATE:.2f}s)"))
    return templates
