# -*- coding: utf-8 -*-
"""设置持久化与运行环境。

- 界面开关/音量/倍率/选中音效/选中图片等保存在 Windows 注册表, 重启自动恢复。
- 启动时检查依赖是否齐全, 缺失则提示用户 pip install。
- 非管理员时通过 UAC 提权重启自身(便于 WASAPI 进程音频捕获)。
"""

import os
import sys

from config import REG_KEY


def load_settings():
    """读取界面开关设置; 读取失败时返回 {}"""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY)
        out = {}
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
                out[name] = value
                i += 1
            except OSError:
                break
        winreg.CloseKey(key)
        return out
    except Exception:
        return {}


def save_setting(name, value):
    try:
        import winreg
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, REG_KEY)
        if isinstance(value, str):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        else:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1 if value else 0)
        winreg.CloseKey(key)
    except Exception:
        pass


def check_missing_deps():
    import importlib.util
    missing = []
    for mod, pip_name in (("numpy", "numpy"), ("soundcard", "soundcard"),
                          ("scipy", "scipy"), ("soundfile", "SoundFile"),
                          ("PIL", "Pillow"), ("proctap", "proc-tap"),
                          ("pycaw", "pycaw"), ("pydub", "pydub"),
                          ("imageio_ffmpeg", "imageio-ffmpeg")):
        if importlib.util.find_spec(mod) is None:
            missing.append(pip_name)
    return missing


def ensure_single_instance():
    """防止多开: 已有实例运行时返回 False (旧实例会抢触发、干扰开关表现)"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, "RockKingdomWolfComing_SingleInstance")
        if not handle:
            return True
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return False
        return True
    except Exception:
        return True


def ensure_admin():
    """非管理员时通过 UAC 提权重启自身; 返回是否已具备管理员权限"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            return True
        script = os.path.abspath(sys.argv[0])
        params = " ".join(f'"{a}"' for a in sys.argv[1:])
        if getattr(sys, "frozen", False):
            cmd, args = script, params
        else:
            cmd, args = sys.executable, f'"{script}" {params}'
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", cmd, args, None, 1)
        if r > 32:  # UAC 提权成功, 新进程已启动, 退出当前进程
            sys.exit(0)
        return False  # 用户取消了 UAC 提权
    except Exception:
        return True
