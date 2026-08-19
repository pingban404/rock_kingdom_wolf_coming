# -*- coding: utf-8 -*-
"""音频/图片资源扫描与读取助手。

模块级可变状态(SOUND_FILES/SOUND_ORDER/IMAGE_FILES/IMAGE_ORDER)在本模块统一管理;
其他模块通过 `from media import SOUND_FILES` 等方式拿到同一份 dict 对象,
in-place 修改对所有引用者可见(等同于原 main.py 中模块级全局的语义)。

音频读取:
  - 优先用 soundfile (libsndfile 原生支持 WAV/FLAC/OGG)
  - 失败回退 pydub+ffmpeg (覆盖 MP3/M4A/AAC/AIFF/Opus 等)
  - ffmpeg 二进制由 imageio-ffmpeg 自带, 用户无需额外安装
"""

import os

from config import (
    PLAY_DIR, IMAGE_DIR, FLASH_WAV,
)


# ---------------- 可选播放音效 (play_material 目录) ----------------
# 键=文件名(去后缀), 值=(显示名, 文件路径)
# 启动时由 refresh_sound_files() 扫描 play_material 目录填充; 也可通过界面"刷新音效列表"按钮重扫
SOUND_FILES = {}
SOUND_ORDER = []   # 显示顺序(由扫描结果决定, 按文件名升序)
# 播放音频支持的扩展名: WAV/FLAC/OGG 由 soundfile 原生读取; MP3/M4A/AAC/AIFF 等经 pydub+ffmpeg 回退解码
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".aiff", ".aif", ".wv", ".opus")
DEFAULT_SOUND_KEY = "aowu"   # 扫描结果为空时的兜底键(指向不存在的路径, _preload 会报错但不影响程序运行)


def refresh_sound_files():
    """扫描 play_material 目录下所有音频文件, 刷新 SOUND_FILES / SOUND_ORDER。
    显示名 = 文件名(去后缀); 排序按文件名升序(忽略大小写)。
    闪现音效 flash.* (FLASH_WAV) 跳过, 不混入可选音效列表。
    返回 (新增键数, 总键数)。"""
    old_keys = set(SOUND_FILES.keys())
    SOUND_FILES.clear()
    SOUND_ORDER.clear()
    flash_basename = os.path.splitext(os.path.basename(FLASH_WAV))[0].lower()
    if os.path.isdir(PLAY_DIR):
        seen = set()
        for name in sorted(os.listdir(PLAY_DIR), key=lambda s: s.lower()):
            base, ext = os.path.splitext(name)
            if not base or ext.lower() not in SOUND_EXTS:
                continue
            if base.lower() == flash_basename:   # 跳过闪现音效
                continue
            if base in seen:
                continue
            seen.add(base)
            SOUND_FILES[base] = (base, os.path.join(PLAY_DIR, name))
            SOUND_ORDER.append(base)
    if not SOUND_FILES:
        # 兜底: 至少保证 DEFAULT_SOUND_KEY 存在, 避免 SOUND_FILES["aowu"] KeyError
        SOUND_FILES[DEFAULT_SOUND_KEY] = (DEFAULT_SOUND_KEY, os.path.join(PLAY_DIR, "aowu.wav"))
        SOUND_ORDER.append(DEFAULT_SOUND_KEY)
    new_keys = [k for k in SOUND_FILES.keys() if k not in old_keys]
    return len(new_keys), len(SOUND_FILES)


def resolve_sound(sound):
    """根据 key 解析音效 (显示名, 路径); 键不存在则回退到第一个可用音效"""
    if sound in SOUND_FILES:
        return SOUND_FILES[sound]
    if SOUND_FILES:
        return next(iter(SOUND_FILES.values()))
    return (DEFAULT_SOUND_KEY, os.path.join(PLAY_DIR, "aowu.wav"))


# ---------------- 可选弹图图片 (images 目录) ----------------
# 键=文件名(去后缀), 值=(显示名, 文件路径)
# 启动时由 refresh_image_files() 扫描 IMAGE_DIR 填充; 也可通过"刷新列表"按钮重扫
IMAGE_FILES = {}
IMAGE_ORDER = []   # 显示顺序(由扫描结果决定, 按文件名升序)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
DEFAULT_IMAGE_DISPLAY = "默认"   # 下拉框中表示"使用内置 aowu 图片"的特殊条目


def refresh_image_files():
    """扫描 IMAGE_DIR 目录下所有图片文件, 刷新 IMAGE_FILES / IMAGE_ORDER。
    显示名 = 文件名(去后缀); 排序按文件名升序(忽略大小写)。
    返回 (新增键数, 总键数)。"""
    old_keys = set(IMAGE_FILES.keys())
    IMAGE_FILES.clear()
    IMAGE_ORDER.clear()
    if os.path.isdir(IMAGE_DIR):
        seen = set()
        for name in sorted(os.listdir(IMAGE_DIR), key=lambda s: s.lower()):
            base, ext = os.path.splitext(name)
            if not base or ext.lower() not in IMAGE_EXTS:
                continue
            if base in seen:
                continue
            seen.add(base)
            IMAGE_FILES[base] = (base, os.path.join(IMAGE_DIR, name))
            IMAGE_ORDER.append(base)
    new_keys = [k for k in IMAGE_FILES.keys() if k not in old_keys]
    return len(new_keys), len(IMAGE_FILES)


def copy_to_image_dir(src_path):
    """把外部图片复制到 IMAGE_DIR, 同名时追加 (1)/(2) 后缀避免覆盖; 返回目标完整路径。
    若 src_path 本就在 IMAGE_DIR 内, 返回原路径。"""
    import shutil
    src_norm = os.path.normpath(src_path)
    base = os.path.basename(src_path)
    dst = os.path.join(IMAGE_DIR, base)
    dst_norm = os.path.normpath(dst)
    if dst_norm == src_norm:
        return dst
    if os.path.exists(dst):
        name, ext = os.path.splitext(base)
        i = 1
        while True:
            cand = os.path.join(IMAGE_DIR, f"{name} ({i}){ext}")
            if not os.path.exists(cand):
                dst = cand
                break
            i += 1
    os.makedirs(IMAGE_DIR, exist_ok=True)
    shutil.copy2(src_path, dst)
    return dst


def resolve_user_img_path(display):
    """根据下拉框显示名解析实际图片路径; '默认'/未知键 → ''(交给 ImageFlash 走内置 AOWU_IMG)"""
    if display and display != DEFAULT_IMAGE_DISPLAY and display in IMAGE_FILES:
        return IMAGE_FILES[display][1]
    return ""


# ---------------- 音频文件读取助手 ----------------
_ffmpeg_init_done = False   # 模块级缓存: 避免重复初始化 ffmpeg 路径


def _ensure_ffmpeg(audio_seg_cls):
    """把 imageio-ffmpeg 自带的 ffmpeg 二进制路径注入 pydub, 让 from_file 直接使用它
    (无需用户额外安装 ffmpeg)。失败时静默回退到系统 PATH 中的 ffmpeg。"""
    global _ffmpeg_init_done
    if _ffmpeg_init_done:
        return
    _ffmpeg_init_done = True
    try:
        import imageio_ffmpeg
        audio_seg_cls.converter = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass   # 回退到 pydub 默认 "ffmpeg"(系统 PATH 中查找)


def read_audio_file(path):
    """读取音频文件 → (float32 ndarray [N, channels], sample_rate)。
    优先用 soundfile (WAV/FLAC/OGG 等 libsndfile 原生支持, 无外部依赖、速度快);
    失败则回退 pydub+ffmpeg (支持 MP3/M4A/AAC/AIFF/Opus 等压缩格式)。
    ffmpeg 二进制由 imageio-ffmpeg 自带(随 pip 安装, 用户无需额外安装)。
    统一返回 float32、shape=(N, ch), 供下游 resample/播放直接使用。"""
    # 1) soundfile 优先: 原生解码, 无外部依赖
    try:
        import soundfile as sf
        data, sr = sf.read(path, dtype="float32", always_2d=True)
        return data, sr
    except Exception:
        pass
    # 2) pydub 回退: 覆盖 MP3/M4A/AAC 等压缩格式, ffmpeg 用 imageio-ffmpeg 自带的二进制
    try:
        from pydub import AudioSegment
    except ImportError:
        raise RuntimeError(
            f"无法读取 {os.path.basename(path)}: soundfile 不支持此格式, "
            f"且未安装 pydub (pip install pydub)")
    _ensure_ffmpeg(AudioSegment)
    try:
        import numpy as np
        seg = AudioSegment.from_file(path)
        sr = seg.frame_rate
        ch = max(1, seg.channels)
        seg = seg.set_sample_width(2)   # 统一转 16-bit signed, 简化位深归一化
        raw = np.array(seg.get_array_of_samples(), dtype=np.float32) / 32768.0
        data = raw.reshape(-1, ch) if ch > 1 else raw.reshape(-1, 1)
        return data, sr
    except Exception as e:
        raise RuntimeError(f"读取 {os.path.basename(path)} 失败 (pydub/ffmpeg): {e}")
