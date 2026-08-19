# -*- coding: utf-8 -*-
"""全屏图片叠加层。

常驻 Toplevel 窗口, 启动时一次性创建并应用分层/穿透/不抢焦点样式;
触发时不再新建窗口, 只通过透明度控制显隐。Windows 上用 SetLayeredWindowAttributes,
其他平台回退到 tk 的 -alpha。
"""

import os
import sys
import tkinter as tk

from config import (
    AOWU_IMG, AOWU_IMG_JPG,
    FADE_HOLD_SEC, FADE_DURATION_SEC, FADE_STEPS, INITIAL_ALPHA,
)


class ImageFlash:
    """全屏图片叠加层: 常驻窗口, 启动时应用样式, 之后只用透明度控制显隐, 不抢焦点、点击穿透"""

    def __init__(self, root, evq):
        self.root = root
        self.evq = evq
        self._win = None
        self._label = None
        self._photo = None
        self._hwnd = None
        self._jobs = []
        self._prepare_window()

    def _prepare_window(self):
        """启动时创建一次全屏窗口并应用样式; 触发时不再新建窗口, 避免抢焦点"""
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.geometry(f"{sw}x{sh}+-32000+-32000")  # 在屏幕外完成首次映射
        self._label = tk.Label(win)
        self._label.place(x=0, y=0, relwidth=1, relheight=1)
        win.update()
        self._hwnd = self._make_click_through(win)
        self._set_alpha(self._hwnd, 0)   # 全透明待命
        win.geometry(f"{sw}x{sh}+0+0")
        self._win = win

    def show(self, black_bg=False, user_img=None):
        try:
            from PIL import Image, ImageTk
        except ImportError:
            self.evq.put(("error", "缺少 Pillow, 图片功能不可用"))
            return
        paths = []
        if user_img and os.path.exists(user_img):
            paths.append(user_img)
        paths.append(AOWU_IMG if os.path.exists(AOWU_IMG) else AOWU_IMG_JPG)
        try:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            img = None
            for p in paths:
                try:
                    img = Image.open(p).convert("RGBA")
                    break
                except Exception:
                    continue
            if img is None:
                self.evq.put(("error", "找不到可用图片"))
                return
            iw, ih = img.size
            ratio = sh / ih          # 上下铺满屏幕
            img = img.resize((max(1, int(iw * ratio)), sh), Image.LANCZOS)
            bg = (0, 0, 0) if black_bg else (255, 255, 255)
            canvas = Image.new("RGB", (sw, sh), bg)
            if img.width >= sw:      # 太宽则左右居中裁切
                left = (img.width - sw) // 2
                img = img.crop((left, 0, left + sw, sh))
                canvas.paste(img, (0, 0), img)
            else:                    # 不够宽则居中, 两侧留白
                canvas.paste(img, ((sw - img.width) // 2, 0), img)
            self._photo = ImageTk.PhotoImage(canvas)
            self._label.config(image=self._photo)
            self._set_alpha(self._hwnd, int(255 * INITIAL_ALPHA))
            self._start_fade()
        except Exception as e:
            self.evq.put(("error", f"图片显示失败: {e}"))

    def _start_fade(self):
        for job in self._jobs:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._jobs = [self.root.after(int(FADE_HOLD_SEC * 1000), self._fade, 1)]

    def _fade(self, i):
        if i > FADE_STEPS:
            self._set_alpha(self._hwnd, 0)
            self._jobs = []
            return
        a = int(255 * INITIAL_ALPHA * (1 - i / FADE_STEPS))
        self._set_alpha(self._hwnd, a)
        self._jobs.append(self.root.after(int(FADE_DURATION_SEC * 1000 / FADE_STEPS), self._fade, i + 1))

    def _make_click_through(self, win):
        """Windows: 设置分层+鼠标穿透+禁止激活, 返回顶层窗口句柄(失败返回 None)"""
        if sys.platform != "win32":
            return None
        import ctypes
        try:
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020
            user32 = ctypes.windll.user32
            hwnd = win.winfo_id()
            for _ in range(5):  # 向上找到真正的顶层窗口(TkTopLevel)
                parent = user32.GetParent(hwnd)
                if not parent:
                    break
                hwnd = parent
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                                 ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
            return hwnd
        except Exception:
            return None

    def _set_alpha(self, hwnd, alpha):
        if hwnd is None:
            if self._win is not None:  # 非 Windows 回退到 tk 的 alpha
                try:
                    self._win.attributes("-alpha", max(0.0, min(1.0, alpha / 255.0)))
                except tk.TclError:
                    pass
            return
        import ctypes
        LWA_ALPHA = 0x2
        ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, int(alpha), LWA_ALPHA)
