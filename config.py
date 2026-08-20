# -*- coding: utf-8 -*-
"""路径与参数常量。

所有模块共享的路径常量、采样/匹配参数、阈值、UI/动画时长、注册表键名等。
frozen (PyInstaller) 与源码运行两种场景下 BASE_DIR 均可正确解析。
"""

import os
import sys

# ---------------- 路径 ----------------
if getattr(sys, "frozen", False):
    # PyInstaller 打包后: 资源文件位于 _MEIPASS(单文件模式为临时目录, 文件夹模式为 _internal)
    BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.join(BASE_DIR, "compare")
PLAY_DIR = os.path.join(BASE_DIR, "play_material")
IMAGE_DIR = os.path.join(BASE_DIR, "images")

SUCCESS_WAV = os.path.join(COMPARE_DIR, "success.wav")
FAIL_WAV = os.path.join(COMPARE_DIR, "fail.wav")
HIT_WAV = os.path.join(COMPARE_DIR, "hit.wav")
HIT2_WAV = os.path.join(COMPARE_DIR, "hit2.wav")   # 球命中的第二个模板, 任一命中即触发
SHINY_TRIGGER_WAV = os.path.join(COMPARE_DIR, "battle_clear_sprit.wav")   # 战斗内出异色的触发音效
SHINY_TAG_IMG = os.path.join(COMPARE_DIR, "different_color_tag.png")      # 异色标签模板图
FLASH_WAV = os.path.join(PLAY_DIR, "flash.wav")

AOWU_IMG = os.path.join(IMAGE_DIR, "aowu.png")   # 透明PNG, 显示时合成白底
AOWU_IMG_JPG = os.path.join(IMAGE_DIR, "aowu.jpg")  # 旧格式回退
ICON_PATH = os.path.join(BASE_DIR, "icon.ico")

# ---------------- 采样与匹配参数 ----------------
SAMPLE_RATE = 48000      # 采集采样率
MATCH_RATE = 16000       # 匹配采样率(降采样以加快匹配, 8kHz 带宽足够识别音效)
CHUNK_SEC = 0.1          # 每次采集时长(秒)
BUFFER_SEC = 6.0         # 匹配缓冲区时长(秒), 需大于比对音频长度
THRESHOLD = 0.50         # 匹配阈值(波形/频谱取较高者) 0~1: 越大越严格(误触发少, 但可能漏检)
HIT_THRESHOLD = 0.3      # 球命中专用阈值(实际杂音多, 更宽松以保触发率)
MAX_CORR = 200.0         # 相关度超过该值视为异常, 不做任何操作
DEBOUNCE_SEC = 0.8       # 触发后冷却(秒), 防止同一音效被连续计多次

# ---------------- 图片淡出动画 ----------------
FADE_HOLD_SEC = 0.35     # 图片出现后保持时间(秒)
FADE_DURATION_SEC = 1.5  # 图片淡出时长(秒)
FADE_STEPS = 30          # 淡出步数
INITIAL_ALPHA = 0.7      # 图片出现时的初始不透明度(0~1)

# ---------------- 播放与倍率 ----------------
FLASH_GAIN = 2.0  # flash.wav 播放音量倍数

MIN_RATE = 1     # 默认最低倍率(用户可调, 下限 0.1)
MAX_RATE = 4.0   # 默认最高倍率(用户可调)

# ---------------- 异色检测 ----------------
IMG_MATCH_THRESHOLD = 0.5   # 截图异色标签匹配阈值 0~1
SHINY_PROTECT_SEC = 10.0    # 异色小曲播放后禁止打断的时长(秒)

# ---------------- 监听目标 ----------------
PROCESS_NAME = "NRC-Win64-Shipping.exe"   # 监听的游戏进程(固定)

# ---------------- 设置持久化 ----------------
REG_KEY = r"Software\RockKingdomWolfComing"
