# -*- coding: utf-8 -*-
"""主界面与业务逻辑。

Tk 主窗口: 统计/音效设置/倍率/播放/显示/测试等区域, 加上系统托盘。
通过 evq 接收监听线程的 trigger/log/error/detector_down 事件并分发到对应处理方法。
"""

import os
import queue
import time
import tkinter as tk
from tkinter import ttk

from config import (
    ICON_PATH, IMAGE_DIR, SHINY_TAG_IMG,
    MIN_RATE, MAX_RATE, MAX_CORR, IMG_MATCH_THRESHOLD, SHINY_PROTECT_SEC,
    PROCESS_NAME,
)
from persistence import load_settings, save_setting
from media import (
    SOUND_FILES, SOUND_ORDER, DEFAULT_SOUND_KEY,
    IMAGE_FILES, IMAGE_ORDER, DEFAULT_IMAGE_DISPLAY,
    refresh_sound_files, refresh_image_files, copy_to_image_dir,
    resolve_sound, resolve_user_img_path,
)
from audio_matching import image_contains
from detector import (
    LoopbackSource, ProcessSource, AudioDetector, list_audio_sessions,
)
from playback import PlaybackManager
from image_flash import ImageFlash


class App:
    def __init__(self, root):
        self.root = root
        root.title("洛克王国之狼来了")
        try:
            root.iconbitmap(ICON_PATH)
        except Exception:
            pass
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.count = 0          # 总触发次数(真实累计, 不自动清零)
        self.success_count = 0  # 捕捉成功次数
        self.fail_count = 0     # 捕捉失败次数
        self.hit_count = 0      # 球命中次数
        self.rate_count = 0     # 倍率进度(超过上限时归零, 驱动倍率)

        settings = load_settings()
        try:
            mn = float(settings.get("min_rate", MIN_RATE))
            mx = float(settings.get("max_rate", MAX_RATE))
            if mn < 0.1 or mx <= mn:
                raise ValueError
        except (TypeError, ValueError):
            mn, mx = MIN_RATE, MAX_RATE
        self.min_rate, self.max_rate = mn, mx
        try:
            rl = float(settings.get("rate_lock_val", 1.0))
            if rl <= 0:
                raise ValueError
        except (TypeError, ValueError):
            rl = 1.0
        self.rate_lock_val = rl
        # 扫描 IMAGE_DIR 填充图片下拉列表; 迁移旧版外部图片路径到图片文件夹
        refresh_image_files()
        saved_img_path = str(settings.get("user_img", "") or "")
        if saved_img_path:
            norm_dir = os.path.normpath(os.path.dirname(saved_img_path))
            if norm_dir != os.path.normpath(IMAGE_DIR) and os.path.exists(saved_img_path):
                try:
                    copy_to_image_dir(saved_img_path)
                    refresh_image_files()
                except Exception:
                    pass   # 迁移失败: 回退到默认, 用户可重新上传

        def _img_var(settings_key):
            """读取该触发类型的图片选择; 显示名不在 IMAGE_FILES 时回退到默认"""
            v = str(settings.get(settings_key, "") or "")
            if v != DEFAULT_IMAGE_DISPLAY and v not in IMAGE_FILES:
                v = DEFAULT_IMAGE_DISPLAY
            return tk.StringVar(value=v)

        self.img_success_var = _img_var("img_success")
        self.img_fail_var = _img_var("img_fail")
        self.img_hit_var = _img_var("img_hit")
        self.img_shiny_var = _img_var("img_shiny")

        # 向后兼容: 旧版只有单一 user_img 字段, 迁移为 4 个新字段的初始值
        # (只填充显示为 DEFAULT_IMAGE_DISPLAY 即未自定义的)
        if saved_img_path:
            norm_dir = os.path.normpath(os.path.dirname(saved_img_path))
            if norm_dir == os.path.normpath(IMAGE_DIR):
                base = os.path.splitext(os.path.basename(saved_img_path))[0]
                if base in IMAGE_FILES:
                    for v in (self.img_success_var, self.img_fail_var,
                              self.img_hit_var, self.img_shiny_var):
                        if v.get() == DEFAULT_IMAGE_DISPLAY:
                            v.set(base)
        self._vol_init = float(settings.get("aowu_volume", 70)) / 100.0

        # 扫描 play_material 目录填充 SOUND_FILES / SOUND_ORDER (在创建 PlaybackManager 之前)
        refresh_sound_files()
        default_sfx = SOUND_ORDER[0] if SOUND_ORDER else DEFAULT_SOUND_KEY

        def _sfx_var(settings_key):
            v = str(settings.get(settings_key, ""))
            if v not in SOUND_FILES:   # 保存的音效文件已不存在, 回退到第一个
                v = default_sfx
            return tk.StringVar(value=v)

        self.enable_var = tk.BooleanVar(value=False)
        self.success_var = tk.BooleanVar(value=bool(settings.get("success_on", 1)))
        self.fail_var = tk.BooleanVar(value=bool(settings.get("fail_on", 1)))
        self.hit_var = tk.BooleanVar(value=bool(settings.get("hit_on", 0)))
        self.image_var = tk.BooleanVar(value=bool(settings.get("image_on", 1)))
        self.black_bg_var = tk.BooleanVar(value=bool(settings.get("black_bg", 0)))
        self.sfx_success_var = _sfx_var("sfx_success")
        self.sfx_fail_var = _sfx_var("sfx_fail")
        self.sfx_hit_var = _sfx_var("sfx_hit")
        self.flash_var = tk.BooleanVar(value=bool(settings.get("flash_on", 1)))
        self.rate_lock_var = tk.BooleanVar(value=bool(settings.get("rate_lock", 0)))
        self.shiny_var = tk.BooleanVar(value=bool(settings.get("shiny_on", 1)))
        self.sfx_shiny_var = _sfx_var("sfx_shiny")
        self.random_success_var = tk.BooleanVar(value=bool(settings.get("random_success", 0)))
        self.random_fail_var = tk.BooleanVar(value=bool(settings.get("random_fail", 0)))
        self.random_hit_var = tk.BooleanVar(value=bool(settings.get("random_hit", 0)))
        self.random_shiny_var = tk.BooleanVar(value=bool(settings.get("random_shiny", 0)))

        self.shared = {"success_on": self.success_var.get(),
                       "fail_on": self.fail_var.get(),
                       "hit_on": self.hit_var.get(),
                       "shiny_on": self.shiny_var.get()}

        def _bind(var, key, in_shared):
            def cb(*_):
                if in_shared:
                    self.shared[key] = var.get()
                save_setting(key, var.get())
            var.trace_add("write", cb)

        _bind(self.success_var, "success_on", True)
        _bind(self.fail_var, "fail_on", True)
        _bind(self.hit_var, "hit_on", True)
        _bind(self.image_var, "image_on", False)
        _bind(self.black_bg_var, "black_bg", False)
        _bind(self.sfx_success_var, "sfx_success", False)
        _bind(self.sfx_fail_var, "sfx_fail", False)
        _bind(self.sfx_hit_var, "sfx_hit", False)
        _bind(self.flash_var, "flash_on", False)
        _bind(self.rate_lock_var, "rate_lock", False)
        _bind(self.shiny_var, "shiny_on", True)
        _bind(self.sfx_shiny_var, "sfx_shiny", False)
        _bind(self.random_success_var, "random_success", False)
        _bind(self.random_fail_var, "random_fail", False)
        _bind(self.random_hit_var, "random_hit", False)
        _bind(self.random_shiny_var, "random_shiny", False)
        _bind(self.img_success_var, "img_success", False)
        _bind(self.img_fail_var, "img_fail", False)
        _bind(self.img_hit_var, "img_hit", False)
        _bind(self.img_shiny_var, "img_shiny", False)


        self.evq = queue.Queue()
        self.detector = None
        self.flash = ImageFlash(root, self.evq)
        self.player = PlaybackManager(self.evq)
        self.player.sound_gain = self._vol_init   # 默认音量以播放设置保存的音量为准

        self._build_ui()
        self._tray = None
        self._setup_tray()
        self._log("就绪。勾选「启动监听功能」后开始监听 (优先捕获指定进程声音, 失败自动退回系统声音)")
        self.root.after(100, self._poll_events)

    # ---------- 界面 ----------
    def _build_ui(self):
        frm = ttk.Frame(self.root, padding=14)
        frm.pack(fill="both", expand=True)

        row = 0
        ttk.Checkbutton(frm, text="启动监听功能", variable=self.enable_var,
                        command=self._on_enable).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 8))

        row += 1
        stat = ttk.LabelFrame(frm, text="统计", padding=8)
        stat.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.hit_lbl = ttk.Label(stat, text="球命中次数: 0")
        self.hit_lbl.grid(row=0, column=0, sticky="w")
        self.success_rate_lbl = ttk.Label(stat, text="成功率: --")
        self.success_rate_lbl.grid(row=0, column=1, sticky="w", padx=(24, 0))
        self.success_lbl = ttk.Label(stat, text="捕捉成功次数: 0")
        self.success_lbl.grid(row=1, column=0, sticky="w")
        self.fail_rate_lbl = ttk.Label(stat, text="失败率: --")
        self.fail_rate_lbl.grid(row=1, column=1, sticky="w", padx=(24, 0))
        self.fail_lbl = ttk.Label(stat, text="捕捉失败次数: 0")
        self.fail_lbl.grid(row=2, column=0, sticky="w")
        self.rate_lbl = ttk.Label(stat, text=f"当前倍率: x{self.min_rate:.2f}", font=("", 10, "bold"))
        self.rate_lbl.grid(row=2, column=1, sticky="w", padx=(24, 0))

        row += 1
        cond = ttk.LabelFrame(frm, text="音效设置", padding=8)
        cond.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(8, 4))

        self._sfx_combos = []   # 保存所有音效下拉框引用, 刷新音效列表时同步更新

        def combo_row(r, text, chk_var, sfx_var, rnd_var):
            ttk.Checkbutton(cond, text=text, variable=chk_var).grid(
                row=r, column=0, sticky="w", padx=(0, 8))
            cb = ttk.Combobox(cond, textvariable=sfx_var, values=list(SOUND_ORDER),
                              state="readonly", width=16)
            cb.grid(row=r, column=1, sticky="w", padx=(0, 4))
            self._sfx_combos.append(cb)
            ttk.Button(cond, text="试听", width=5,
                       command=lambda: self._preview_sfx(sfx_var.get())).grid(
                row=r, column=2, sticky="w", padx=(4, 0))
            ttk.Button(cond, text="中断", width=5,
                       command=self._on_interrupt).grid(
                row=r, column=3, sticky="w", padx=(4, 0))
            rnd_cb = ttk.Checkbutton(cond, text="随机", variable=rnd_var)
            rnd_cb.grid(row=r, column=4, sticky="w", padx=(6, 0))

            def sync(*_):
                if not chk_var.get():
                    cb.state(["disabled"])
                    rnd_cb.state(["disabled"])
                elif rnd_var.get():
                    cb.state(["disabled"])   # 随机开启时下拉框失效
                    rnd_cb.state(["!disabled"])
                else:
                    cb.state(["!disabled"])
                    rnd_cb.state(["!disabled"])
            chk_var.trace_add("write", sync)
            rnd_var.trace_add("write", sync)
            sync()

        combo_row(0, "捕捉成功", self.success_var, self.sfx_success_var, self.random_success_var)
        combo_row(1, "捕捉失败", self.fail_var, self.sfx_fail_var, self.random_fail_var)
        combo_row(2, "球命中", self.hit_var, self.sfx_hit_var, self.random_hit_var)
        combo_row(3, "战斗内出异色", self.shiny_var, self.sfx_shiny_var, self.random_shiny_var)

        ttk.Button(cond, text="刷新音效列表", width=14,
                   command=self._on_refresh_sounds).grid(
            row=4, column=0, columnspan=5, sticky="w", pady=(6, 0))

        row += 1
        rate_frm = ttk.LabelFrame(frm, text="倍率设置", padding=8)
        rate_frm.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Label(rate_frm, text="最低倍率:").grid(row=0, column=0, sticky="w")
        self.min_entry = ttk.Entry(rate_frm, width=6)
        self.min_entry.insert(0, f"{self.min_rate:g}")
        self.min_entry.grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(rate_frm, text="最高倍率:").grid(row=0, column=2, sticky="w")
        self.max_entry = ttk.Entry(rate_frm, width=6)
        self.max_entry.insert(0, f"{self.max_rate:g}")
        self.max_entry.grid(row=0, column=3, sticky="w", padx=4)
        ttk.Checkbutton(rate_frm, text="固定倍率:", variable=self.rate_lock_var).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.rate_lock_entry = ttk.Entry(rate_frm, width=6)
        self.rate_lock_entry.insert(0, f"{self.rate_lock_val:g}")
        self.rate_lock_entry.grid(row=1, column=1, sticky="w", padx=4, pady=(4, 0))
        ttk.Button(rate_frm, text="应用", width=6, command=self._on_apply_rates).grid(row=0, column=4, rowspan=2, padx=(6, 0))

        row += 1
        vol = ttk.LabelFrame(frm, text="播放设置", padding=8)
        vol.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Label(vol, text="音乐音量:").grid(row=0, column=0, sticky="w")
        self.vol_var = tk.DoubleVar(value=self._vol_init)
        self.vol_scale = ttk.Scale(vol, from_=0.0, to=1.0, variable=self.vol_var,
                                   length=120, command=self._on_volume)
        self.vol_scale.grid(row=0, column=1, sticky="w", padx=6)
        self.vol_scale.bind("<ButtonPress-1>", self._scale_press)
        self.vol_lbl = ttk.Label(vol, text=f"{int(self._vol_init * 100)}%", width=4, anchor="e")
        self.vol_lbl.grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Button(vol, text="-", width=3, command=lambda: self._step_volume(-0.1)).grid(row=0, column=3)
        ttk.Button(vol, text="+", width=3, command=lambda: self._step_volume(0.1)).grid(row=0, column=4, padx=(4, 0))
        ttk.Checkbutton(vol, text="闪现音效", variable=self.flash_var).grid(row=1, column=0, sticky="w", pady=(4, 0))

        row += 1
        disp = ttk.LabelFrame(frm, text="显示设置", padding=8)
        disp.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Checkbutton(disp, text="显示图片", variable=self.image_var).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(disp, text="黑色背景", variable=self.black_bg_var).grid(row=0, column=1, sticky="w", padx=(16, 0))
        ttk.Button(disp, text="上传图片", width=10, command=self._on_upload_image).grid(row=0, column=2, sticky="e", padx=(10, 0))
        ttk.Button(disp, text="刷新列表", width=10, command=self._on_refresh_images).grid(row=0, column=3, sticky="w", padx=(6, 0))

        # 每类触发独立选图片, 与音效设置对称
        self._img_combos = []
        img_vars = (("捕捉成功", self.img_success_var),
                    ("捕捉失败", self.img_fail_var),
                    ("球命中", self.img_hit_var),
                    ("战斗内出异色", self.img_shiny_var))
        for i, (label, var) in enumerate(img_vars, start=1):
            ttk.Label(disp, text=label + ":").grid(row=i, column=0, sticky="w", pady=(2, 0))
            cb = ttk.Combobox(disp, textvariable=var,
                              values=[DEFAULT_IMAGE_DISPLAY] + list(IMAGE_ORDER),
                              state="readonly", width=22)
            cb.grid(row=i, column=1, columnspan=3, sticky="w", padx=(6, 0), pady=(2, 0))
            self._img_combos.append(cb)

        row += 1
        test = ttk.LabelFrame(frm, text="测试", padding=8)
        test.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Button(test, text="捕捉成功", width=10, command=lambda: self._on_test_type("success")).grid(row=0, column=0, sticky="w")
        ttk.Button(test, text="捕捉失败", width=10, command=lambda: self._on_test_type("fail")).grid(row=0, column=1, sticky="w", padx=(6, 0))
        ttk.Button(test, text="球命中", width=10, command=lambda: self._on_test_type("hit")).grid(row=0, column=2, sticky="w", padx=(6, 0))
        ttk.Button(test, text="出异色", width=8, command=self._on_test_shiny).grid(row=0, column=3, sticky="w", padx=(6, 0))
        ttk.Button(test, text="+1", width=5, command=self._on_plus_one).grid(row=0, column=4, sticky="w", padx=(10, 0))
        ttk.Button(test, text="打断", width=5, command=self._on_interrupt).grid(row=0, column=5, sticky="w", padx=(6, 0))

        row += 1
        self.log_text = tk.Text(frm, height=12, width=66, state="disabled", wrap="word",
                                bg="#1e1e1e", fg="#d4d4d4", insertbackground="white")
        self.log_text.grid(row=row, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
        sb = ttk.Scrollbar(frm, command=self.log_text.yview)
        sb.grid(row=row, column=2, sticky="ns", pady=(8, 0))
        self.log_text.config(yscrollcommand=sb.set)
        frm.rowconfigure(row, weight=1)

    # ---------- 倍率 ----------
    def _current_rate(self):
        if self.rate_lock_var.get():
            return self.rate_lock_val
        return self.min_rate + 0.1 * self.rate_count

    def _update_count_label(self):
        self.hit_lbl.config(text=f"球命中次数: {self.hit_count}")
        self.success_lbl.config(text=f"捕捉成功次数: {self.success_count}")
        self.fail_lbl.config(text=f"捕捉失败次数: {self.fail_count}")
        total = self.success_count + self.fail_count
        if total > 0:
            sr = f"{self.success_count / total * 100:.1f}%"
            fr = f"{self.fail_count / total * 100:.1f}%"
        else:
            sr = fr = "--"
        self.success_rate_lbl.config(text=f"成功率: {sr}")
        self.fail_rate_lbl.config(text=f"失败率: {fr}")
        self.rate_lbl.config(text=f"当前倍率: x{self._current_rate():.2f}")

    def _check_shiny(self):
        self._shiny_pending = False
        try:
            shot = self._capture_game()
        except Exception as e:
            self._log(f"截图失败: {e}")
            return
        try:
            from PIL import Image
            tpl = Image.open(SHINY_TAG_IMG).convert("L")
        except Exception:
            self._log(f"找不到异色标签图片: {SHINY_TAG_IMG}")
            return
        try:
            score = image_contains(shot, tpl)
        except Exception as e:
            self._log(f"图片匹配失败: {e}")
            return
        if score > IMG_MATCH_THRESHOLD:
            sound, is_rnd = self._pick_sfx("shiny")
            disp = sound + (" (随机)" if is_rnd else "")
            self._log(f"检测到异色! (图片匹配度 {score:.2f}), 播放 {disp} ({SHINY_PROTECT_SEC:g}秒内禁止打断)")
            self.player.play(self._current_rate(), sound, self.flash_var.get(),
                             protect_sec=SHINY_PROTECT_SEC)
        else:
            self._log(f"截图检测完成, 未发现异色 (匹配度 {score:.2f})")

    def _pick_sfx(self, name):
        """按触发类型选音效: 随机开关开启时从 SOUND_ORDER 随机选一个; 返回(显示名, 是否随机)"""
        rnd_var = {"success": self.random_success_var, "fail": self.random_fail_var,
                   "hit": self.random_hit_var, "shiny": self.random_shiny_var}.get(name)
        if rnd_var is not None and rnd_var.get() and SOUND_ORDER:
            import random
            return random.choice(SOUND_ORDER), True
        sel = {"success": self.sfx_success_var.get(), "fail": self.sfx_fail_var.get(),
               "hit": self.sfx_hit_var.get(), "shiny": self.sfx_shiny_var.get()}.get(
               name, SOUND_ORDER[0] if SOUND_ORDER else DEFAULT_SOUND_KEY)
        return sel, False

    def _preview_sfx(self, disp):
        self._log(f"试听: {disp}")
        self.player.play(1.0, disp, False)   # 原速试听, 不带闪现音效

    def _capture_game(self):
        from PIL import ImageGrab
        hwnd = self._find_game_hwnd()
        if hwnd:
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
        return ImageGrab.grab()

    def _find_game_hwnd(self):
        pid = getattr(self, "_game_pid", None)
        if not pid:
            return None
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        found = []

        def enum(hwnd, lparam):
            p = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value == pid and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        user32.EnumWindows(cb(enum), 0)
        return found[0] if found else None

    def _on_test_shiny(self):
        if getattr(self, "_shiny_pending", False):
            self._log("异色检测已在进行中")
            return
        self._shiny_pending = True
        self._log("测试「战斗内出异色」: 1秒后截图检测异色")
        self.root.after(1000, self._check_shiny)

    def _on_interrupt(self):
        if self.player.stop():
            self._log("已打断当前播放")
        else:
            self._log(f"保护中(战斗内出异色), {SHINY_PROTECT_SEC:g}秒内不可打断")

    def _resolve_img(self, name):
        """根据触发类型解析对应图片下拉框的显示名 → 实际路径; 默认/未知 → ''(走内置 AOWU_IMG)"""
        var = {"success": self.img_success_var, "fail": self.img_fail_var,
               "hit": self.img_hit_var, "shiny": self.img_shiny_var}.get(name, self.img_success_var)
        return resolve_user_img_path(var.get())

    def _on_upload_image(self):
        """上传图片到 IMAGE_DIR: 校验可读后复制入图片文件夹, 刷新下拉框并自动选中新条目"""
        from tkinter import filedialog
        src = filedialog.askopenfilename(
            title="上传图片到图片文件夹",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"),
                       ("所有文件", "*.*")])
        if not src:
            return
        try:
            from PIL import Image
            Image.open(src).convert("RGBA")
        except Exception as e:
            self._log(f"图片无法读取: {e}")
            return
        try:
            dst = copy_to_image_dir(src)
        except Exception as e:
            self._log(f"上传失败: {e}")
            return
        new_cnt, total = refresh_image_files()
        new_values = [DEFAULT_IMAGE_DISPLAY] + list(IMAGE_ORDER)
        for cb in self._img_combos:
            cb["values"] = new_values
        new_key = os.path.splitext(os.path.basename(dst))[0]
        if new_key in IMAGE_FILES:
            self._log(f"已上传图片: {os.path.basename(dst)} (共 {total} 张, 新增 {new_cnt} 张, 请在下方下拉框选用)")
        else:
            self._log(f"上传完成但未在列表中找到: {dst}")

    def _on_refresh_images(self):
        """重扫 IMAGE_DIR, 同步下拉框; 若当前选中条目已不存在则回退到默认"""
        new_cnt, total = refresh_image_files()
        new_values = [DEFAULT_IMAGE_DISPLAY] + list(IMAGE_ORDER)
        for cb in self._img_combos:
            cb["values"] = new_values
        # 校验每个触发类型选中的条目是否还在列表中, 不在则回退到默认
        for var in (self.img_success_var, self.img_fail_var,
                    self.img_hit_var, self.img_shiny_var):
            cur = var.get()
            if cur != DEFAULT_IMAGE_DISPLAY and cur not in IMAGE_FILES:
                var.set(DEFAULT_IMAGE_DISPLAY)   # 触发 trace 回退并持久化
        self._log(f"图片列表已刷新: 共 {total} 张图片, 新增 {new_cnt} 张")

    def _on_apply_rates(self):
        try:
            mn = float(self.min_entry.get())
            mx = float(self.max_entry.get())
        except ValueError:
            self._log("倍率必须是数字")
            return
        if mn < 0.1:
            self._log("最低倍率不能低于 0.1")
            return
        if mx <= mn:
            self._log("最高倍率必须大于最低倍率")
            return
        if self.rate_lock_var.get():
            try:
                rl = float(self.rate_lock_entry.get())
            except ValueError:
                self._log("固定倍率必须是数字")
                return
            if rl <= 0:
                self._log("固定倍率必须大于 0")
                return
            self.rate_lock_val = rl
            save_setting("rate_lock_val", f"{rl:g}")
        self.min_rate, self.max_rate = mn, mx
        save_setting("min_rate", f"{mn:g}")
        save_setting("max_rate", f"{mx:g}")
        self._update_count_label()
        if self.rate_lock_var.get():
            self._log(f"倍率已更新: {mn:g} ~ {mx:g}, 固定倍率 x{self.rate_lock_val:g}")
        else:
            self._log(f"倍率已更新: {mn:g} ~ {mx:g}")

    def _on_volume(self, v):
        try:
            val = float(v)
        except ValueError:
            return
        val = max(0.0, min(1.0, val))
        self.player.sound_gain = val
        self.vol_lbl.config(text=f"{int(val * 100)}%")
        save_setting("aowu_volume", int(val * 100))

    def _step_volume(self, delta):
        v = max(0.0, min(1.0, self.vol_var.get() + delta))
        self.vol_var.set(v)
        self._on_volume(v)

    def _scale_press(self, event):
        """点击滑槽任意位置: 直接跳到对应百分比; 点在滑块上则交给默认拖动"""
        w = self.vol_scale.winfo_width()
        if w <= 24:
            return
        pad = 10
        cur = self.vol_var.get()
        knob_x = pad + cur * (w - 2 * pad)
        if abs(event.x - knob_x) <= 12:
            return
        v = max(0.0, min(1.0, (event.x - pad) / (w - 2 * pad)))
        self.vol_var.set(v)
        self._on_volume(v)
        return "break"

    # ---------- 开关与触发 ----------
    def _on_enable(self):
        if self.enable_var.get():
            pname = PROCESS_NAME
            pid, found = None, None
            if pname:
                for p, n in list_audio_sessions():
                    if n.lower() == pname.lower():
                        pid, found = p, n
                        break
            if pid is None:
                self._log(f"未找到监听进程 {pname or '(未配置)'}, 退回监听整个系统声音")
                source = LoopbackSource(self.evq)
                fallback = None
            else:
                source = ProcessSource(self.evq, pid, found)
                fallback = LoopbackSource(self.evq)
            self._game_pid = pid
            self.detector = AudioDetector(self.evq, self.shared, source, fallback)
            self.detector.start()
        else:
            if self.detector:
                self.detector.stop()
                self.detector = None

    def _increment_count(self, name):
        """分类统计 +1(永不自动清零); 倍率进度 +1, 超过上限时归零; 返回是否重置了倍率"""
        self.count += 1
        if name == "success":
            self.success_count += 1
        elif name == "fail":
            self.fail_count += 1
        elif name == "hit":
            self.hit_count += 1
        self.rate_count += 1
        if not self.rate_lock_var.get() and self._current_rate() > self.max_rate:
            self.rate_count = 0
            return True
        return False

    def _on_trigger(self, name, corr, spec=0.0):
        label = {"success": "捕捉成功", "fail": "捕捉失败", "hit": "球命中",
                 "shiny": "战斗内出异色"}.get(name, name)
        if corr > MAX_CORR:
            self._log(f"检测到「{label}」音效, 相关度 {corr:.2f} 超过 {MAX_CORR:g}, 已忽略不做操作")
            return
        if name == "shiny":
            if getattr(self, "_shiny_pending", False):
                return
            self._shiny_pending = True
            self._log(f"检测到「{label}」触发音效 (波形 {corr:.2f} / 频谱 {spec:.2f}), 1秒后截图检测异色")
            self.root.after(1000, self._check_shiny)
            return
        if self._increment_count(name):
            self._log(f"倍率超过上限 {self.max_rate:g}, 倍率回到 {self.min_rate:g} (统计保持 {self.count})")
        rate = self._current_rate()
        self._log(f"检测到「{label}」音效 (波形 {corr:.2f} / 频谱 {spec:.2f}) → 统计 {self.count}, 播放倍率 x{rate:.2f}")
        sound, is_rnd = self._play_and_flash(rate, name)
        self._log(f"播放音效: {sound}{' (随机)' if is_rnd else ''}")

    def _on_plus_one(self):
        if self._increment_count("success"):
            self._log(f"倍率超过上限 {self.max_rate:g}, 倍率回到 {self.min_rate:g} (统计保持 {self.count})")
        rate = self._current_rate()
        self._log(f"+1 → 统计 {self.count}, 播放倍率 x{rate:.2f}")
        self._play_and_flash(rate, "success")

    def _play_and_flash(self, rate, name):
        self._update_count_label()
        sound, is_rnd = self._pick_sfx(name)
        self.player.play(rate, sound, self.flash_var.get())
        if self.image_var.get():
            self.flash.show(self.black_bg_var.get(), self._resolve_img(name))
        return sound, is_rnd

    def _on_test_type(self, name):
        rate = self._current_rate()
        label = {"success": "捕捉成功", "fail": "捕捉失败", "hit": "球命中"}.get(name, name)
        sound, is_rnd = self._pick_sfx(name)
        disp = sound + (" (随机)" if is_rnd else "")
        img_on = self.image_var.get()
        self._log(f"测试「{label}」: 闪现音效{'开' if self.flash_var.get() else '关'} + {disp} (倍速 x{rate:.2f})"
                  + (" 并显示图片" if img_on else " (显示图片已关闭)"))
        self.player.play(rate, sound, self.flash_var.get())
        if img_on:
            self.flash.show(self.black_bg_var.get(), self._resolve_img(name))

    def _on_refresh_sounds(self):
        """点击「刷新音效列表」: 重扫 play_material 目录, 同步下拉框, 触发 PlaybackManager 预加载新音效"""
        new_cnt, total = refresh_sound_files()
        # 校验当前选中的音效是否还在列表中, 不在则回退到第一个
        fallback = SOUND_ORDER[0] if SOUND_ORDER else DEFAULT_SOUND_KEY
        for var in (self.sfx_success_var, self.sfx_fail_var,
                    self.sfx_hit_var, self.sfx_shiny_var):
            if var.get() not in SOUND_FILES:
                var.set(fallback)
        # 同步所有下拉框的 values
        for cb in self._sfx_combos:
            cb["values"] = list(SOUND_ORDER)
        # 通知工作线程预加载新增音效
        self.player.reload_sounds()
        self._log(f"音效列表已刷新: 共 {total} 个音效, 新增 {new_cnt} 个 ({', '.join(SOUND_ORDER)})")

    # ---------- 日志与事件 ----------
    def _log(self, text):
        ts = time.strftime("%H:%M:%S")
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"[{ts}] {text}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _poll_events(self):
        try:
            while True:
                ev = self.evq.get_nowait()
                k = ev[0]
                if k == "trigger":
                    self._on_trigger(ev[1], ev[2], ev[3] if len(ev) > 3 else 0.0)
                elif k == "log":
                    self._log(ev[1])
                elif k == "error":
                    self._log("错误: " + ev[1])
                elif k == "detector_down":
                    self._log("错误: " + ev[1])
                    self.enable_var.set(False)
                    self.detector = None
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _show_main_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _setup_tray(self):
        """系统托盘图标: 显示主界面 / 退出"""
        try:
            import pystray
            from PIL import Image
        except ImportError:
            self._tray = None
            return
        try:
            img = Image.open(ICON_PATH)
            if img.width > 64:
                img = img.resize((64, 64))
        except Exception:
            img = Image.new("RGB", (64, 64), (60, 60, 60))
        menu = pystray.Menu(
            pystray.MenuItem("显示主界面", lambda icon, item: self.root.after(0, self._show_main_window), default=True),
            pystray.MenuItem("退出", lambda icon, item: self.root.after(0, self._on_close)),
        )
        self._tray = pystray.Icon("洛克王国之狼来了", img, "洛克王国之狼来了", menu)
        self._tray.run_detached()

    def _on_close(self):
        if self.detector:
            self.detector.stop()
        if getattr(self, "_tray", None) is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
        self.root.destroy()
