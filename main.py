# -*- coding: utf-8 -*-
"""洛克王国之狼来了 —— 程序入口。

启动流程: UAC 提权 → DPI 感知 → 创建 Tk root → 实例化 App → 缺失依赖提示 → mainloop。
功能实现分散在以下模块中:
  - config         路径与参数常量
  - persistence     注册表持久化 + 依赖检查 + UAC 提权
  - media           音频/图片资源扫描 + 读取助手
  - audio_matching  匹配算法 + load_templates
  - detector        LoopbackSource / ProcessSource / AudioDetector
  - playback        PlaybackManager
  - image_flash     ImageFlash
  - app             App 主界面

依赖: pip install numpy soundcard scipy SoundFile Pillow proc-tap pycaw pydub imageio-ffmpeg
  (imageio-ffmpeg 自带 ffmpeg 二进制, 支持 MP3/M4A/AAC 等格式, 无需用户额外安装 ffmpeg)
"""

import ctypes
import sys
import tkinter as tk
from tkinter import messagebox

from persistence import ensure_admin, ensure_single_instance, check_missing_deps
from app import App


def main():
    if not ensure_single_instance():
        try:
            ctypes.windll.user32.MessageBoxW(None, "洛克王国之狼来了 已经在运行中\n(请查看系统托盘图标)", "提示", 0x40)
        except Exception:
            pass
        sys.exit(0)
    elevated = ensure_admin()
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # 截图坐标与物理像素一致
    except Exception:
        pass
    root = tk.Tk()
    app = App(root)
    if not elevated:
        app._log("提示: 未获得管理员权限, 若无法捕获游戏声音请以管理员身份重新运行")
    missing = check_missing_deps()
    if missing:
        app._log("缺少依赖: " + ", ".join(missing))
        messagebox.showwarning("缺少依赖",
                               "以下库未安装:\n" + ", ".join(missing) +
                               "\n\n请运行:\npip install " + " ".join(missing))
    root.mainloop()


if __name__ == "__main__":
    main()
