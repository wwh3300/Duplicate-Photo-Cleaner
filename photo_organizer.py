# -*- coding: utf-8 -*-
"""
照片整理器 - Windows 桌面应用
功能：扫描硬盘照片、检测重复（精确 + 相似）、缩略图预览、批量删除
依赖：Pillow, imagehash (可选，用于相似检测)
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import hashlib
import threading
import time
import io
from pathlib import Path
from collections import defaultdict
from datetime import datetime

try:
    from PIL import Image, ImageTk, ExifTags
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import imagehash
    HAS_IMAGEHASH = True
except ImportError:
    HAS_IMAGEHASH = False

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.tif',
                    '.webp', '.heic', '.heif', '.raw', '.cr2', '.nef', '.arw',
                    '.dng', '.orf', '.rw2', '.psd', '.ico'}

THUMB_SIZE = (160, 120)
PREVIEW_SIZE = (480, 360)

C = {
    'bg':        '#0d0d10',
    'surface':   '#16161e',
    'surface2':  '#1e1e28',
    'surface3':  '#252532',
    'border':    '#2a2a38',
    'border2':   '#383848',
    'accent':    '#1D9E75',
    'accent_lt': '#5DCAA5',
    'text':      '#e2e0ee',
    'text2':     '#8e8ca0',
    'text3':     '#5e5c70',
    'danger':    '#e24b4a',
    'warning':   '#ef9f27',
    'info':      '#378add',
    'purple':    '#7f77dd',
}


def fmt_size(b):
    for u in ['B', 'KB', 'MB', 'GB']:
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB"


def fmt_time(ts):
    try:
        return datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return '--'


def get_file_hash(path):
    h = hashlib.md5()
    try:
        with open(path, 'rb') as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def get_exif_date(path):
    if not HAS_PIL:
        return None
    try:
        img = Image.open(path)
        exif = img._getexif()
        if exif:
            for tag_id, val in exif.items():
                tag = ExifTags.TAGS.get(tag_id, '')
                if tag == 'DateTimeOriginal':
                    return str(val)
    except Exception:
        pass
    return None


def get_image_size_str(path):
    if not HAS_PIL:
        return '--'
    try:
        with Image.open(path) as img:
            return f"{img.width}×{img.height}"
    except Exception:
        return '--'


def make_thumbnail(path, size=THUMB_SIZE):
    if not HAS_PIL:
        return None
    try:
        img = Image.open(path)
        img.thumbnail(size, Image.LANCZOS)
        # Pad to exact size
        bg = Image.new('RGB', size, (30, 30, 40))
        offset = ((size[0] - img.width) // 2, (size[1] - img.height) // 2)
        try:
            bg.paste(img, offset)
        except Exception:
            img = img.convert('RGB')
            bg.paste(img, offset)
        return bg
    except Exception:
        return None


def compute_phash(path):
    if not HAS_IMAGEHASH or not HAS_PIL:
        return None
    try:
        with Image.open(path) as img:
            return imagehash.phash(img)
    except Exception:
        return None


class PhotoOrganizer:
    def __init__(self, root):
        self.root = root
        self.root.title("照片整理器")
        self.root.geometry("1340x820")
        self.root.configure(bg=C['bg'])
        self.root.minsize(960, 640)

        self.scan_folder = tk.StringVar()
        self.status_var = tk.StringVar(value="选择文件夹开始扫描")
        self.progress_var = tk.DoubleVar()
        self.sim_threshold = tk.IntVar(value=8)
        self.mode_var = tk.StringVar(value='exact')  # exact / similar

        self.all_files = []
        self.exact_groups = []
        self.similar_groups = []
        self._marked = set()
        self._thumb_cache = {}
        self._is_scanning = False
        self._active_tab = 'exact'
        self._preview_window = None

        self._build_ui()
        self._apply_styles()

    def _apply_styles(self):
        s = ttk.Style()
        s.theme_use('clam')
        s.configure('T.Treeview',
            background=C['surface'], foreground=C['text'],
            fieldbackground=C['surface'], borderwidth=0,
            font=('Segoe UI', 10), rowheight=30)
        s.configure('T.Treeview.Heading',
            background=C['surface2'], foreground=C['text2'],
            borderwidth=0, font=('Segoe UI', 10, 'bold'))
        s.map('T.Treeview',
            background=[('selected', C['accent'])],
            foreground=[('selected', '#fff')])
        s.configure('TProgressbar',
            background=C['accent_lt'], troughcolor=C['surface2'],
            borderwidth=0, thickness=3)

    def _build_ui(self):
        # ── Header ──────────────────────────────────────────
        hdr = tk.Frame(self.root, bg=C['bg'])
        hdr.pack(fill='x', padx=24, pady=(20, 0))

        tk.Label(hdr, text="◈", font=('Segoe UI', 26),
                 bg=C['bg'], fg=C['accent']).pack(side='left', padx=(0, 14))
        t = tk.Frame(hdr, bg=C['bg'])
        t.pack(side='left')
        tk.Label(t, text="照片整理器", font=('Microsoft YaHei UI', 20, 'bold'),
                 bg=C['bg'], fg=C['text']).pack(anchor='w')
        tk.Label(t, text="扫描  ·  发现重复  ·  释放空间", font=('Microsoft YaHei UI', 10),
                 bg=C['bg'], fg=C['text3']).pack(anchor='w')

        # deps badge
        dep_frame = tk.Frame(hdr, bg=C['bg'])
        dep_frame.pack(side='right')
        pil_c = C['accent'] if HAS_PIL else C['danger']
        ih_c = C['accent'] if HAS_IMAGEHASH else C['warning']
        tk.Label(dep_frame, text=f"● Pillow {'✓' if HAS_PIL else '✗'}",
                 font=('Consolas', 9), bg=C['bg'], fg=pil_c).pack(anchor='e')
        tk.Label(dep_frame, text=f"● imagehash {'✓' if HAS_IMAGEHASH else '需安装（相似检测）'}",
                 font=('Consolas', 9), bg=C['bg'], fg=ih_c).pack(anchor='e')

        tk.Frame(self.root, bg=C['border'], height=1).pack(fill='x', padx=24, pady=14)

        # ── Folder selector ─────────────────────────────────
        fs = tk.Frame(self.root, bg=C['surface'],
                      highlightthickness=1, highlightbackground=C['border'])
        fs.pack(fill='x', padx=24)
        fi = tk.Frame(fs, bg=C['surface'], padx=16, pady=12)
        fi.pack(fill='x')
        tk.Label(fi, text="照片文件夹", font=('Microsoft YaHei UI', 9),
                 bg=C['surface'], fg=C['text2']).pack(anchor='w')
        row = tk.Frame(fi, bg=C['surface'])
        row.pack(fill='x', pady=(5, 0))
        tk.Entry(row, textvariable=self.scan_folder, font=('Consolas', 11),
                 bg=C['surface2'], fg=C['text'], insertbackground=C['text'],
                 relief='flat', bd=8).pack(side='left', fill='x', expand=True)
        self._btn(row, "浏览", self._browse, C['surface3'], C['text2']).pack(side='left', padx=(8, 0))
        self.scan_btn = self._btn(row, "  开始扫描  ", self._start_scan, C['accent'], '#fff')
        self.scan_btn.pack(side='left', padx=(8, 0))

        # ── Options row ─────────────────────────────────────
        opt = tk.Frame(self.root, bg=C['bg'])
        opt.pack(fill='x', padx=24, pady=10)

        tk.Label(opt, text="检测模式：", font=('Microsoft YaHei UI', 10),
                 bg=C['bg'], fg=C['text2']).pack(side='left')
        for val, lbl in [('exact', '精确重复（MD5）'), ('similar', '相似图片（感知哈希）')]:
            rb = tk.Radiobutton(opt, text=lbl, variable=self.mode_var, value=val,
                                font=('Microsoft YaHei UI', 10),
                                bg=C['bg'], fg=C['text'], selectcolor=C['bg'],
                                activebackground=C['bg'], activeforeground=C['accent'],
                                cursor='hand2')
            rb.pack(side='left', padx=8)

        tk.Label(opt, text="相似阈值：", font=('Microsoft YaHei UI', 10),
                 bg=C['bg'], fg=C['text2']).pack(side='left', padx=(16, 0))
        self.thresh_lbl = tk.Label(opt, text="8", font=('Consolas', 10, 'bold'),
                                   bg=C['bg'], fg=C['accent_lt'], width=3)
        self.thresh_lbl.pack(side='left')
        tk.Scale(opt, from_=2, to=20, orient='horizontal',
                 variable=self.sim_threshold, length=120,
                 bg=C['bg'], fg=C['text2'], troughcolor=C['surface2'],
                 highlightthickness=0, bd=0, showvalue=False,
                 command=lambda v: self.thresh_lbl.config(text=str(int(float(v))))).pack(side='left')
        tk.Label(opt, text="（值越小越严格）", font=('Microsoft YaHei UI', 9),
                 bg=C['bg'], fg=C['text3']).pack(side='left')

        # ── Stats cards ─────────────────────────────────────
        self.stats_frame = tk.Frame(self.root, bg=C['bg'])
        self.stats_frame.pack(fill='x', padx=24, pady=(0, 10))
        self._build_stats()

        # ── Main split pane ─────────────────────────────────
        pane = tk.PanedWindow(self.root, orient='horizontal',
                               bg=C['border'], sashwidth=4,
                               sashrelief='flat', handlesize=0)
        pane.pack(fill='both', expand=True, padx=24, pady=(0, 0))

        # Left: file list
        left = tk.Frame(pane, bg=C['surface'],
                        highlightthickness=1, highlightbackground=C['border'])
        pane.add(left, width=820)

        # Tabs
        tab_bar = tk.Frame(left, bg=C['surface2'])
        tab_bar.pack(fill='x')
        self.tab_btns = {}
        for tid, lbl in [('exact', '精确重复'), ('similar', '相似照片'), ('marked', '待删除')]:
            b = tk.Button(tab_bar, text=lbl, font=('Microsoft YaHei UI', 10),
                          bg=C['surface2'], fg=C['text2'], relief='flat',
                          bd=0, padx=16, pady=9, cursor='hand2',
                          command=lambda t=tid: self._switch_tab(t))
            b.pack(side='left')
            self.tab_btns[tid] = b
        self._tab_style('exact')

        # Toolbar
        tb = tk.Frame(left, bg=C['surface3'], padx=10, pady=6)
        tb.pack(fill='x')
        self.tb_label = tk.Label(tb, text="", font=('Microsoft YaHei UI', 9),
                                  bg=C['surface3'], fg=C['text2'])
        self.tb_label.pack(side='left')
        self._btn(tb, "删除已标记", self._delete_marked, C['danger'], '#fff').pack(side='right', padx=3)
        self._btn(tb, "一键标记重复（保留最新）", self._auto_mark, C['surface2'], C['warning']).pack(side='right', padx=3)
        self._btn(tb, "取消全部标记", self._clear_marks, C['surface2'], C['text2']).pack(side='right', padx=3)

        # List
        list_frame = tk.Frame(left, bg=C['surface'])
        list_frame.pack(fill='both', expand=True)

        cols = ('mark', 'thumbnail_placeholder', 'name', 'dims', 'size', 'date', 'exif_date')
        self.tree = ttk.Treeview(list_frame, columns=cols, show='tree headings',
                                  style='T.Treeview', selectmode='browse')
        self.tree.heading('#0', text='')
        self.tree.column('#0', width=28, minwidth=28, stretch=False)
        cfg = {
            'mark':               ('', 34, False),
            'thumbnail_placeholder': ('预览', 36, False),
            'name':               ('文件名', 200, True),
            'dims':               ('尺寸', 90, False),
            'size':               ('大小', 72, False),
            'date':               ('修改时间', 120, False),
            'exif_date':          ('拍摄时间', 120, False),
        }
        for col, (h, w, st) in cfg.items():
            self.tree.heading(col, text=h)
            self.tree.column(col, width=w, minwidth=30, stretch=st)

        vsb = tk.Scrollbar(list_frame, orient='vertical', command=self.tree.yview,
                           bg=C['surface2'], relief='flat', width=8)
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)

        self.tree.tag_configure('group_hdr', background=C['surface2'],
                                foreground=C['accent_lt'],
                                font=('Microsoft YaHei UI', 10, 'bold'))
        self.tree.tag_configure('keep', background=C['surface'],
                                foreground=C['text'])
        self.tree.tag_configure('marked', background='#2a1010',
                                foreground='#f09595')
        self.tree.tag_configure('similar_hdr', background=C['surface2'],
                                foreground=C['purple'],
                                font=('Microsoft YaHei UI', 10, 'bold'))

        self.tree.bind('<Button-1>', self._on_click)
        self.tree.bind('<Double-Button-1>', self._on_double_click)

        # Right: preview
        right = tk.Frame(pane, bg=C['surface'],
                         highlightthickness=1, highlightbackground=C['border'])
        pane.add(right, width=460)
        self._build_preview_panel(right)

        # ── Status bar ──────────────────────────────────────
        sb = tk.Frame(self.root, bg=C['surface2'], padx=20, pady=5)
        sb.pack(fill='x', side='bottom')
        self.progress_bar = ttk.Progressbar(sb, variable=self.progress_var,
                                             maximum=100, style='TProgressbar', length=180)
        self.progress_bar.pack(side='left', padx=(0, 12))
        tk.Label(sb, textvariable=self.status_var, font=('Microsoft YaHei UI', 9),
                 bg=C['surface2'], fg=C['text2']).pack(side='left')

        if not HAS_PIL:
            messagebox.showwarning("缺少依赖",
                "未安装 Pillow，无法显示缩略图。\n\n请运行：pip install Pillow imagehash\n然后重启程序。")

    def _build_preview_panel(self, parent):
        tk.Label(parent, text="预览", font=('Microsoft YaHei UI', 10, 'bold'),
                 bg=C['surface'], fg=C['text2'], pady=10).pack()
        tk.Frame(parent, bg=C['border'], height=1).pack(fill='x')

        self.preview_canvas = tk.Canvas(parent, bg=C['surface2'],
                                         highlightthickness=0, width=360, height=280)
        self.preview_canvas.pack(padx=16, pady=16)
        self._preview_img_ref = None

        # Meta
        self.meta_frame = tk.Frame(parent, bg=C['surface'])
        self.meta_frame.pack(fill='x', padx=16)
        self.meta_labels = {}
        for key, label in [('name', '文件名'), ('dims', '尺寸'),
                            ('size', '大小'), ('date', '修改时间'),
                            ('exif', '拍摄时间'), ('path', '路径')]:
            row = tk.Frame(self.meta_frame, bg=C['surface'])
            row.pack(fill='x', pady=2)
            tk.Label(row, text=label, font=('Microsoft YaHei UI', 9),
                     bg=C['surface'], fg=C['text3'], width=7, anchor='e').pack(side='left')
            lbl = tk.Label(row, text='--', font=('Consolas', 9),
                           bg=C['surface'], fg=C['text'], anchor='w',
                           wraplength=280, justify='left')
            lbl.pack(side='left', padx=6)
            self.meta_labels[key] = lbl

        tk.Frame(parent, bg=C['border'], height=1).pack(fill='x', padx=16, pady=12)
        btn_row = tk.Frame(parent, bg=C['surface'])
        btn_row.pack(padx=16)
        self._btn(btn_row, "标记删除", self._mark_current, C['danger'], '#fff').pack(side='left', padx=4)
        self._btn(btn_row, "取消标记", self._unmark_current, C['surface2'], C['text2']).pack(side='left', padx=4)
        self._btn(btn_row, "在资源管理器中显示", self._reveal_file, C['surface2'], C['text2']).pack(side='left', padx=4)

        self._current_preview_path = None

    def _btn(self, parent, text, cmd, bg, fg):
        return tk.Button(parent, text=text, command=cmd,
                         font=('Microsoft YaHei UI', 9),
                         bg=bg, fg=fg, activebackground=C['border'],
                         activeforeground=fg, relief='flat', bd=0,
                         padx=10, pady=5, cursor='hand2')

    def _build_stats(self):
        for w in self.stats_frame.winfo_children():
            w.destroy()
        self.stat_labels = {}
        items = [
            ('total', '照片总数', '0', C['text']),
            ('exact_g', '精确重复组', '0', C['text']),
            ('sim_g', '相似图片组', '0', C['text']),
            ('del_count', '待删文件', '0', C['danger']),
            ('save', '可节省空间', '0 B', C['warning']),
        ]
        for key, label, val, color in items:
            card = tk.Frame(self.stats_frame, bg=C['surface'],
                            highlightthickness=1, highlightbackground=C['border'])
            card.pack(side='left', padx=(0, 8))
            inner = tk.Frame(card, bg=C['surface'], padx=14, pady=9)
            inner.pack()
            tk.Label(inner, text=label, font=('Microsoft YaHei UI', 9),
                     bg=C['surface'], fg=C['text3']).pack(anchor='w')
            lbl = tk.Label(inner, text=val, font=('Microsoft YaHei UI', 15, 'bold'),
                           bg=C['surface'], fg=color)
            lbl.pack(anchor='w')
            self.stat_labels[key] = lbl

    def _update_stats(self):
        total = len(self.all_files)
        eg = len(self.exact_groups)
        sg = len(self.similar_groups)
        del_c = len(self._marked)
        save = sum(f['size'] for f in self.all_files if f['path'] in self._marked)
        self.stat_labels['total'].config(text=str(total))
        self.stat_labels['exact_g'].config(text=str(eg))
        self.stat_labels['sim_g'].config(text=str(sg))
        self.stat_labels['del_count'].config(
            text=str(del_c), fg=C['danger'] if del_c > 0 else C['text'])
        self.stat_labels['save'].config(
            text=fmt_size(save), fg=C['warning'] if save > 0 else C['text'])

    def _tab_style(self, active):
        for tid, btn in self.tab_btns.items():
            if tid == active:
                btn.config(fg=C['accent_lt'], font=('Microsoft YaHei UI', 10, 'bold'),
                           bg=C['surface'])
            else:
                btn.config(fg=C['text2'], font=('Microsoft YaHei UI', 10),
                           bg=C['surface2'])

    def _switch_tab(self, tab):
        self._active_tab = tab
        self._tab_style(tab)
        self._refresh_tree()

    def _browse(self):
        d = filedialog.askdirectory(title="选择照片文件夹")
        if d:
            self.scan_folder.set(d)

    def _start_scan(self):
        if self._is_scanning:
            return
        folder = self.scan_folder.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showwarning("提示", "请先选择有效的文件夹")
            return
        self._is_scanning = True
        self.scan_btn.config(text="扫描中...", state='disabled')
        self.all_files.clear()
        self.exact_groups.clear()
        self.similar_groups.clear()
        self._marked.clear()
        self._thumb_cache.clear()
        self.tree.delete(*self.tree.get_children())
        self.progress_var.set(0)
        mode = self.mode_var.get()
        thresh = self.sim_threshold.get()
        threading.Thread(target=self._scan_worker,
                         args=(folder, mode, thresh), daemon=True).start()

    def _scan_worker(self, folder, mode, thresh):
        try:
            self._set_status("正在收集图片文件...")
            files = []
            for root, dirs, fnames in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                for fn in fnames:
                    if Path(fn).suffix.lower() in IMAGE_EXTENSIONS:
                        files.append(os.path.join(root, fn))

            total = len(files)
            self._set_status(f"发现 {total} 张图片，读取元数据...")

            for i, fp in enumerate(files):
                try:
                    st = os.stat(fp)
                    dims = get_image_size_str(fp)
                    info = {
                        'path': fp,
                        'name': os.path.basename(fp),
                        'size': st.st_size,
                        'mtime': st.st_mtime,
                        'date': fmt_time(st.st_mtime),
                        'exif_date': get_exif_date(fp) or '--',
                        'dims': dims,
                        'hash': None,
                        'phash': None,
                    }
                    self.all_files.append(info)
                except Exception:
                    pass
                if i % 50 == 0:
                    self._set_progress(i / total * 30 if total else 0)
                    self._set_status(f"读取元数据 {i}/{total}...")

            self._set_status("计算 MD5 哈希，查找精确重复...")
            size_groups = defaultdict(list)
            for f in self.all_files:
                size_groups[f['size']].append(f)
            candidates = [g for g in size_groups.values() if len(g) > 1]
            cand_total = sum(len(g) for g in candidates)
            processed = 0
            hash_map = defaultdict(list)
            for grp in candidates:
                for f in grp:
                    h = get_file_hash(f['path'])
                    f['hash'] = h
                    if h:
                        hash_map[h].append(f)
                    processed += 1
                    if processed % 20 == 0:
                        self._set_progress(30 + processed / max(cand_total, 1) * 30)
                        self._set_status(f"计算 MD5 {processed}/{cand_total}...")

            self.exact_groups = [
                sorted(g, key=lambda x: x['mtime'], reverse=True)
                for g in hash_map.values() if len(g) > 1
            ]
            self.exact_groups.sort(key=lambda g: g[0]['size'], reverse=True)

            if mode == 'similar' and HAS_IMAGEHASH:
                self._set_status("计算感知哈希，查找相似图片...")
                all_phashes = []
                for i, f in enumerate(self.all_files):
                    ph = compute_phash(f['path'])
                    f['phash'] = ph
                    if ph is not None:
                        all_phashes.append((f, ph))
                    if i % 30 == 0:
                        self._set_progress(60 + i / len(self.all_files) * 35)
                        self._set_status(f"感知哈希 {i}/{len(self.all_files)}...")

                sim_groups = []
                used = set()
                for i, (fi, phi) in enumerate(all_phashes):
                    if fi['path'] in used:
                        continue
                    group = [fi]
                    for j, (fj, phj) in enumerate(all_phashes):
                        if i == j or fj['path'] in used:
                            continue
                        if phi - phj <= thresh:
                            group.append(fj)
                    if len(group) > 1:
                        for f in group:
                            used.add(f['path'])
                        sim_groups.append(sorted(group, key=lambda x: x['mtime'], reverse=True))
                exact_paths = {p for g in self.exact_groups for f in g for p in [f['path']]}
                self.similar_groups = [
                    g for g in sim_groups
                    if not all(f['path'] in exact_paths for f in g)
                ]

            self._set_progress(100)
            self.root.after(0, self._scan_complete)

        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("扫描错误", str(e)))
            self.root.after(0, self._scan_done)

    def _scan_complete(self):
        self._update_stats()
        self._refresh_tree()
        eg = len(self.exact_groups)
        sg = len(self.similar_groups)
        self._set_status(f"扫描完成 · {len(self.all_files)} 张照片 · {eg} 组精确重复 · {sg} 组相似图片")
        self._scan_done()

    def _scan_done(self):
        self._is_scanning = False
        self.scan_btn.config(text="重新扫描", state='normal')

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        tab = self._active_tab

        if tab == 'exact':
            self.tb_label.config(
                text=f"{len(self.exact_groups)} 组精确重复（MD5 完全相同）")
            for i, grp in enumerate(self.exact_groups, 1):
                save = sum(f['size'] for f in grp[1:])
                hdr = self.tree.insert('', 'end', text='▼',
                    values=('', f'第 {i} 组',
                             f'{len(grp)} 张完全相同  ·  可节省 {fmt_size(save)}',
                             '', '', '', ''),
                    tags=('group_hdr',), open=True)
                for j, f in enumerate(grp):
                    mark = '✕' if f['path'] in self._marked else ('★' if j == 0 else '')
                    tags = ('marked',) if f['path'] in self._marked else ('keep',)
                    self.tree.insert(hdr, 'end',
                        values=(mark, '', f['name'], f['dims'],
                                fmt_size(f['size']), f['date'], f['exif_date']),
                        tags=tags)

        elif tab == 'similar':
            if not HAS_IMAGEHASH:
                self.tb_label.config(text="需要安装 imagehash：pip install imagehash")
                self.tree.insert('', 'end', values=('', '',
                    '未安装 imagehash，无法进行相似检测', '', '', '', ''))
                return
            self.tb_label.config(
                text=f"{len(self.similar_groups)} 组相似图片（感知哈希）")
            for i, grp in enumerate(self.similar_groups, 1):
                hdr = self.tree.insert('', 'end', text='▼',
                    values=('', f'第 {i} 组',
                             f'{len(grp)} 张相似', '', '', '', ''),
                    tags=('similar_hdr',), open=True)
                for j, f in enumerate(grp):
                    mark = '✕' if f['path'] in self._marked else ('★' if j == 0 else '')
                    tags = ('marked',) if f['path'] in self._marked else ('keep',)
                    self.tree.insert(hdr, 'end',
                        values=(mark, '', f['name'], f['dims'],
                                fmt_size(f['size']), f['date'], f['exif_date']),
                        tags=tags)

        elif tab == 'marked':
            marked_files = [f for f in self.all_files if f['path'] in self._marked]
            total_size = sum(f['size'] for f in marked_files)
            self.tb_label.config(
                text=f"待删除 {len(marked_files)} 张  ·  共 {fmt_size(total_size)}")
            for f in marked_files:
                self.tree.insert('', 'end',
                    values=('✕', '', f['name'], f['dims'],
                            fmt_size(f['size']), f['date'], f['exif_date']),
                    tags=('marked',))

    def _get_file_for_item(self, item):
        vals = self.tree.item(item, 'values')
        tags = self.tree.item(item, 'tags')
        if not vals or 'group_hdr' in tags or 'similar_hdr' in tags:
            return None
        name = vals[2] if len(vals) > 2 else ''
        for f in self.all_files:
            if f['name'] == name:
                return f
        return None

    def _on_click(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        f = self._get_file_for_item(item)
        if f:
            self._show_preview(f)

    def _on_double_click(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        f = self._get_file_for_item(item)
        if f:
            if f['path'] in self._marked:
                self._marked.discard(f['path'])
            else:
                self._marked.add(f['path'])
            self._update_stats()
            self._refresh_tree()

    def _show_preview(self, f):
        self._current_preview_path = f['path']
        # meta
        self.meta_labels['name'].config(text=f['name'])
        self.meta_labels['dims'].config(text=f['dims'])
        self.meta_labels['size'].config(text=fmt_size(f['size']))
        self.meta_labels['date'].config(text=f['date'])
        self.meta_labels['exif'].config(text=f['exif_date'])
        short = f['path']
        if len(short) > 55:
            short = '...' + short[-52:]
        self.meta_labels['path'].config(text=short)

        # thumbnail
        if not HAS_PIL:
            return
        path = f['path']
        if path not in self._thumb_cache:
            try:
                img = Image.open(path)
                img.thumbnail(PREVIEW_SIZE, Image.LANCZOS)
                photo = ImageTk.PhotoImage(img)
                self._thumb_cache[path] = photo
            except Exception:
                self._thumb_cache[path] = None

        photo = self._thumb_cache.get(path)
        self.preview_canvas.delete('all')
        if photo:
            cw = self.preview_canvas.winfo_width() or 360
            ch = self.preview_canvas.winfo_height() or 280
            self.preview_canvas.config(width=max(photo.width(), 200),
                                        height=max(photo.height(), 150))
            self.preview_canvas.create_image(
                photo.width() // 2, photo.height() // 2,
                anchor='center', image=photo)
            self._preview_img_ref = photo
        else:
            self.preview_canvas.create_text(180, 140, text="无法预览",
                                             fill=C['text3'], font=('Microsoft YaHei UI', 12))

    def _mark_current(self):
        if self._current_preview_path:
            self._marked.add(self._current_preview_path)
            self._update_stats()
            self._refresh_tree()

    def _unmark_current(self):
        if self._current_preview_path:
            self._marked.discard(self._current_preview_path)
            self._update_stats()
            self._refresh_tree()

    def _reveal_file(self):
        if self._current_preview_path and os.path.exists(self._current_preview_path):
            os.system(f'explorer /select,"{self._current_preview_path}"')

    def _auto_mark(self):
        self._marked.clear()
        groups = self.exact_groups if self._active_tab == 'exact' else self.similar_groups
        if not groups:
            groups = self.exact_groups + self.similar_groups
        for grp in groups:
            for f in grp[1:]:
                self._marked.add(f['path'])
        self._update_stats()
        self._refresh_tree()
        messagebox.showinfo("已标记",
            f"已标记 {len(self._marked)} 张图片\n每组保留最新拍摄的照片")

    def _clear_marks(self):
        self._marked.clear()
        self._update_stats()
        self._refresh_tree()

    def _delete_marked(self):
        if not self._marked:
            messagebox.showinfo("提示", "没有标记任何文件")
            return
        n = len(self._marked)
        sz = sum(f['size'] for f in self.all_files if f['path'] in self._marked)
        if not messagebox.askyesno("确认删除",
            f"即将永久删除 {n} 张照片（{fmt_size(sz)}）\n\n此操作不可撤销！确定继续吗？",
            icon='warning'):
            return
        failed = []
        deleted = set()
        for p in list(self._marked):
            try:
                os.remove(p)
                deleted.add(p)
            except Exception as e:
                failed.append(f"{p}: {e}")
        self._marked -= deleted
        self.all_files = [f for f in self.all_files if f['path'] not in deleted]
        self.exact_groups = [
            [f for f in g if f['path'] not in deleted]
            for g in self.exact_groups
        ]
        self.exact_groups = [g for g in self.exact_groups if len(g) > 1]
        self.similar_groups = [
            [f for f in g if f['path'] not in deleted]
            for g in self.similar_groups
        ]
        self.similar_groups = [g for g in self.similar_groups if len(g) > 1]
        for p in deleted:
            self._thumb_cache.pop(p, None)
        self._update_stats()
        self._refresh_tree()
        if failed:
            messagebox.showwarning("部分失败", "\n".join(failed[:5]))
        else:
            messagebox.showinfo("删除完成", f"已删除 {len(deleted)} 张照片，节省 {fmt_size(sz)}")

    def _set_status(self, msg):
        self.root.after(0, self.status_var.set, msg)

    def _set_progress(self, val):
        self.root.after(0, self.progress_var.set, val)


def main():
    root = tk.Tk()
    try:
        root.iconbitmap(default='')
    except Exception:
        pass
    PhotoOrganizer(root)
    root.mainloop()


if __name__ == '__main__':
    main()
