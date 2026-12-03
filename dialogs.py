# -*- coding: utf-8 -*-
"""dialogs module - split from AI_View_To_Paint.py (auto-generated)."""
import os
import time
import json
import base64
import traceback
import ssl
import urllib.request
import urllib.error
import glob
import shutil
import struct
import zlib
import threading
import queue as py_queue
from collections import deque
from itertools import combinations
import math
import hashlib
import tempfile

import substance_painter.ui
import substance_painter.project

try:
    import substance_painter.display as sp_display
except Exception:
    sp_display = None

try:
    import substance_painter.resource as sp_resource
except Exception:
    sp_resource = None

try:
    import substance_painter.textureset as sp_textureset
except Exception:
    sp_textureset = None

try:
    import substance_painter.layerstack as sp_layerstack
except Exception:
    sp_layerstack = None

try:
    import substance_painter.export as sp_export
except Exception:
    sp_export = None

from PySide6 import QtWidgets, QtCore, QtGui
from ai_view_to_paint.config import ALLOWED_MODELS, API_BASE, DEFAULT_IMAGE_SIZE, DEFAULT_MAX_CONCURRENT_TASKS, DEFAULT_MODEL, DEFAULT_OUTPUT_DIR, DEFAULT_PROMPT_AI_ENABLED, DEFAULT_PROMPT_AI_TIMEOUT, DEFAULT_PROMPT_MODEL, DEFAULT_QUALITY, MAX_CONCURRENT_TASKS_LIMIT, MULTIVIEW_ATLAS_CROP_MODE, PREVIEW_MAX_SIDE, PROMPT_CHAT_PATH, PROMPT_MODEL_SUGGESTIONS, PROVIDER_GRSAI, PROVIDER_PRESETS, PROXY_MODE_CUSTOM, PROXY_MODE_NONE, PROXY_MODE_SYSTEM, RESULT_PATH, SUBMIT_PATH
from ai_view_to_paint.utils import merge_plugin_settings, normalize_path_str
from ai_view_to_paint.widgets import QLabelPreviewBox, read_image_scaled

class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, settings_data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(500, 320)

        self.settings_data = merge_plugin_settings(settings_data)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        root.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)

        self.form = QtWidgets.QFormLayout()
        self.form.setHorizontalSpacing(8)
        self.form.setVerticalSpacing(6)
        root.addLayout(self.form)

        self.api_base_edit = QtWidgets.QLineEdit(self.settings_data.get("api_base", ""))
        self.api_base_edit.setPlaceholderText("国内节点 https://grsai.dakka.com.cn / 全球节点 https://grsaiapi.com")
        self.form.addRow("API Base", self.api_base_edit)

        self.api_key_edit = QtWidgets.QLineEdit(self.settings_data.get("api_key", ""))
        self.api_key_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.form.addRow("API Key", self.api_key_edit)

        self.auth_mode_combo = QtWidgets.QComboBox()
        self.auth_mode_combo.addItem("Bearer", "bearer")
        self.auth_mode_combo.addItem("Raw Key", "raw")
        idx = self.auth_mode_combo.findData(self.settings_data.get("auth_mode", "bearer"))
        if idx >= 0:
            self.auth_mode_combo.setCurrentIndex(idx)
        self.form.addRow("鉴权方式", self.auth_mode_combo)

        self.model_edit = QtWidgets.QLineEdit(self.settings_data.get("default_model", DEFAULT_MODEL))
        self.model_edit.setPlaceholderText(" / ".join(ALLOWED_MODELS))
        self.model_edit.setToolTip("可选模型：\n" + "\n".join(ALLOWED_MODELS))
        self.form.addRow("默认模型", self.model_edit)

        # ---- 提示词 AI：和图片接口共用 api_base / api_key，只是换成文本模型 ----
        self.prompt_ai_check = QtWidgets.QCheckBox("启用面板上的「AI提示词」按钮")
        self.prompt_ai_check.setChecked(
            bool(self.settings_data.get("prompt_ai_enabled", DEFAULT_PROMPT_AI_ENABLED))
        )
        self.prompt_ai_check.setToolTip(
            "开启后，点面板上的「AI提示词」按钮会用下面的文本模型重写提示词正文。\n"
            "不会自动请求，点一次才花一次 token。关闭后按钮点了会提示已关闭。"
        )
        self.form.addRow("提示词 AI", self.prompt_ai_check)

        self.prompt_model_edit = QtWidgets.QLineEdit(
            self.settings_data.get("prompt_model", DEFAULT_PROMPT_MODEL)
        )
        self.prompt_model_edit.setPlaceholderText(" / ".join(PROMPT_MODEL_SUGGESTIONS))
        self.prompt_model_edit.setToolTip(
            "写提示词用的文本模型，和图片接口同一供应商、同一个 API Key。\n"
            "可填任意该平台支持的模型名，例如 {}。".format(" / ".join(PROMPT_MODEL_SUGGESTIONS))
        )
        self.form.addRow("提示词模型", self.prompt_model_edit)

        self.prompt_chat_path_edit = QtWidgets.QLineEdit(
            self.settings_data.get("prompt_chat_path", PROMPT_CHAT_PATH)
        )
        self.prompt_chat_path_edit.setPlaceholderText(PROMPT_CHAT_PATH)
        self.prompt_chat_path_edit.setToolTip(
            "文本模型接口路径，默认 {}（OpenAI 兼容格式）。\n"
            "一般不用改，换供应商时才需要。".format(PROMPT_CHAT_PATH)
        )
        self.form.addRow("提示词接口", self.prompt_chat_path_edit)

        self.prompt_timeout_spin = QtWidgets.QSpinBox()
        self.prompt_timeout_spin.setRange(10, 300)
        self.prompt_timeout_spin.setFixedWidth(90)
        self.prompt_timeout_spin.setSuffix(" 秒")
        self.prompt_timeout_spin.setToolTip("单次提示词生成的最长等待时间")
        try:
            self.prompt_timeout_spin.setValue(
                int(self.settings_data.get("prompt_ai_timeout", DEFAULT_PROMPT_AI_TIMEOUT))
            )
        except Exception:
            self.prompt_timeout_spin.setValue(DEFAULT_PROMPT_AI_TIMEOUT)
        self.form.addRow("提示词超时", self.prompt_timeout_spin)

        self.proxy_mode_combo = QtWidgets.QComboBox()
        self.proxy_mode_combo.addItem("跟随系统", PROXY_MODE_SYSTEM)
        self.proxy_mode_combo.addItem("直连(不用代理)", PROXY_MODE_NONE)
        self.proxy_mode_combo.addItem("自定义", PROXY_MODE_CUSTOM)
        self.proxy_mode_combo.setFixedWidth(112)
        self.proxy_mode_combo.setToolTip(
            "跟随系统：读取环境变量 / Windows 系统代理设置\n"
            "直连：完全不走任何代理（系统代理也会被忽略）\n"
            "自定义：使用右侧填写的代理地址\n"
            "注意：Windows 的「自动检测代理 / PAC 脚本」读不到，这类情况请选自定义手动填"
        )

        self.proxy_edit = QtWidgets.QLineEdit(self.settings_data.get("proxy_url", ""))
        self.proxy_edit.setPlaceholderText("例：http://127.0.0.1:7890")
        self.proxy_edit.setToolTip("代理地址，形如 http://127.0.0.1:7890 或 http://user:pass@host:port")

        proxy_row = QtWidgets.QWidget()
        proxy_layout = QtWidgets.QHBoxLayout(proxy_row)
        proxy_layout.setContentsMargins(0, 0, 0, 0)
        proxy_layout.setSpacing(6)
        proxy_layout.addWidget(self.proxy_mode_combo, 0)
        proxy_layout.addWidget(self.proxy_edit, 1)
        self.form.addRow("HTTP 代理", proxy_row)

        saved_mode = str(self.settings_data.get("proxy_mode", PROXY_MODE_SYSTEM) or PROXY_MODE_SYSTEM).strip().lower()
        mode_idx = self.proxy_mode_combo.findData(saved_mode)
        self.proxy_mode_combo.setCurrentIndex(mode_idx if mode_idx >= 0 else 0)
        self.proxy_mode_combo.currentIndexChanged.connect(self._sync_proxy_edit_state)
        self._sync_proxy_edit_state()

        self.output_dir_edit = QtWidgets.QLineEdit(self.settings_data.get("output_dir", DEFAULT_OUTPUT_DIR))
        self.output_dir_btn = QtWidgets.QPushButton("选择目录")
        self.output_dir_btn.setFixedWidth(90)
        self.output_dir_btn.clicked.connect(self.on_pick_output_dir)

        output_row = QtWidgets.QWidget()
        output_layout = QtWidgets.QHBoxLayout(output_row)
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.setSpacing(6)
        output_layout.addWidget(self.output_dir_edit, 1)
        output_layout.addWidget(self.output_dir_btn, 0)
        self.form.addRow("输出目录", output_row)

        self.max_tasks_spin = QtWidgets.QSpinBox()
        self.max_tasks_spin.setRange(1, MAX_CONCURRENT_TASKS_LIMIT)
        self.max_tasks_spin.setFixedWidth(90)
        self.max_tasks_spin.setToolTip("允许同时进行的最大生成任务数量（接口为异步提交，可多任务并行）")
        try:
            self.max_tasks_spin.setValue(
                int(self.settings_data.get("max_concurrent_tasks", DEFAULT_MAX_CONCURRENT_TASKS))
            )
        except Exception:
            self.max_tasks_spin.setValue(DEFAULT_MAX_CONCURRENT_TASKS)
        self.form.addRow("最大并发任务", self.max_tasks_spin)

        self.submit_path_edit = QtWidgets.QLineEdit(self.settings_data.get("submit_path", SUBMIT_PATH))
        self.result_path_edit = QtWidgets.QLineEdit(self.settings_data.get("result_path", RESULT_PATH))
        self.form.addRow("提交路径", self.submit_path_edit)
        self.form.addRow("结果路径", self.result_path_edit)

        # 四视角拼图（UV贴图生成的参考图）怎么裁掉空白
        self.atlas_crop_combo = QtWidgets.QComboBox()
        self.atlas_crop_combo.addItem("只裁空白，主体完整保留（推荐）", "safe")
        self.atlas_crop_combo.addItem("保留整帧截图，完全不裁", "off")
        self.atlas_crop_combo.addItem("紧贴主体裁切（可能切到主体）", "subject")
        self.atlas_crop_combo.setToolTip(
            "生成 UV贴图 模式时那张四视角拼图的裁切方式。\n"
            "只裁空白：只裁掉和背景色完全一致的外圈留白，主体不会被裁掉。\n"
            "保留整帧：完全不裁，四张截图原样拼接。\n"
            "紧贴主体：按主体包围盒裁到最紧（深色主体可能被当成背景裁掉一部分）。"
        )
        crop_idx = self.atlas_crop_combo.findData(
            str(self.settings_data.get("atlas_crop_mode", MULTIVIEW_ATLAS_CROP_MODE) or MULTIVIEW_ATLAS_CROP_MODE)
        )
        self.atlas_crop_combo.setCurrentIndex(crop_idx if crop_idx >= 0 else 0)
        self.form.addRow("四视角拼图裁切", self.atlas_crop_combo)

        btn_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        root.addWidget(btn_box)

        # 只保留 GRSAI 一个平台，界面不再提供平台切换；
        # 若历史配置是其它平台，这里统一拉回 GRSAI 预设
        self.apply_grsai_preset()

        # 按实际内容贴合窗口大小，避免留出大片空白（不同系统字体下高度会自动适配）
        self.adjustSize()

    def apply_grsai_preset(self):
        preset = PROVIDER_PRESETS.get(PROVIDER_GRSAI, {})

        if not self.api_base_edit.text().strip():
            self.api_base_edit.setText(preset.get("api_base", API_BASE))

        self.submit_path_edit.setText(preset.get("submit_path", SUBMIT_PATH))
        self.result_path_edit.setText(preset.get("result_path", RESULT_PATH))

        idx = self.auth_mode_combo.findData(preset.get("auth_mode", "bearer"))
        if idx >= 0:
            self.auth_mode_combo.setCurrentIndex(idx)

        provider_api_keys = self.settings_data.get("provider_api_keys", {}) or {}
        saved_key = provider_api_keys.get(PROVIDER_GRSAI, "")
        self.api_key_edit.setText(saved_key or self.settings_data.get("api_key", ""))

    def _sync_proxy_edit_state(self):
        """只有「自定义」模式才需要填代理地址"""
        is_custom = self.proxy_mode_combo.currentData() == PROXY_MODE_CUSTOM
        self.proxy_edit.setEnabled(is_custom)
        if not is_custom:
            self.proxy_edit.setPlaceholderText("仅「自定义」模式需要填写")
        else:
            self.proxy_edit.setPlaceholderText("例：http://127.0.0.1:7890")

    def on_pick_output_dir(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "选择输出目录",
            self.output_dir_edit.text().strip() or DEFAULT_OUTPUT_DIR
        )
        if path:
            self.output_dir_edit.setText(path)

    def get_settings(self):
        preset = PROVIDER_PRESETS.get(PROVIDER_GRSAI, {})

        api_key = self.api_key_edit.text().strip()
        provider_api_keys = dict(self.settings_data.get("provider_api_keys", {}) or {})
        provider_api_keys[PROVIDER_GRSAI] = api_key

        return merge_plugin_settings({
            "provider": PROVIDER_GRSAI,
            "api_base": self.api_base_edit.text().strip() or preset.get("api_base", API_BASE),
            "api_key": api_key,
            "provider_api_keys": provider_api_keys,
            "auth_mode": self.auth_mode_combo.currentData(),
            "submit_path": self.submit_path_edit.text().strip() or preset.get("submit_path", SUBMIT_PATH),
            "result_path": self.result_path_edit.text().strip() or preset.get("result_path", RESULT_PATH),
            "default_model": self.model_edit.text().strip(),
            # 设置界面不提供这两项，保留面板上的当前选择，避免保存设置后被重置
            "default_image_size": self.settings_data.get("default_image_size", DEFAULT_IMAGE_SIZE),
            "default_quality": self.settings_data.get("default_quality", DEFAULT_QUALITY),
            "output_dir": self.output_dir_edit.text().strip(),
            "proxy_mode": self.proxy_mode_combo.currentData(),
            "proxy_url": self.proxy_edit.text().strip(),
            "max_concurrent_tasks": int(self.max_tasks_spin.value()),
            "atlas_crop_mode": self.atlas_crop_combo.currentData(),
            "prompt_ai_enabled": bool(self.prompt_ai_check.isChecked()),
            "prompt_model": self.prompt_model_edit.text().strip() or DEFAULT_PROMPT_MODEL,
            "prompt_chat_path": self.prompt_chat_path_edit.text().strip() or PROMPT_CHAT_PATH,
            "prompt_ai_timeout": int(self.prompt_timeout_spin.value()),
        })


PASTE_TEMP_SUBDIR = "ai_view_to_paint_refs"
PASTE_FILE_MAX_AGE_DAYS = 30
SUPPORTED_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
IMAGE_FILE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.webp)"


def is_supported_image_path(path):
    if not path or not isinstance(path, str):
        return False
    if os.path.splitext(path)[1].lower() not in SUPPORTED_IMAGE_EXTS:
        return False
    return os.path.isfile(path)


def get_paste_temp_dir():
    path = os.path.join(tempfile.gettempdir(), PASTE_TEMP_SUBDIR)
    try:
        os.makedirs(path, exist_ok=True)
    except Exception:
        return None
    return path


def purge_paste_temp_files(keep_paths=None):
    """清理过期的剪贴板临时图，keep_paths 中仍在使用的文件一律保留。"""
    temp_dir = get_paste_temp_dir()
    if not temp_dir:
        return

    keep = set(normalize_path_str(p) for p in (keep_paths or []))
    deadline = time.time() - PASTE_FILE_MAX_AGE_DAYS * 86400

    try:
        names = os.listdir(temp_dir)
    except Exception:
        return

    for name in names:
        if not name.startswith("paste_"):
            continue
        full = os.path.join(temp_dir, name)
        if normalize_path_str(full) in keep:
            continue
        try:
            if os.path.getmtime(full) < deadline:
                os.remove(full)
        except Exception:
            pass


def save_clipboard_image(image):
    """把剪贴板位图落成 png，文件名用内容 hash，重复粘贴天然去重。"""
    if image is None or image.isNull():
        return None

    temp_dir = get_paste_temp_dir()
    if not temp_dir:
        return None

    tmp_path = os.path.join(temp_dir, "paste_tmp_{}.png".format(int(time.time() * 1000)))

    try:
        if not image.save(tmp_path, "PNG"):
            return None

        with open(tmp_path, "rb") as f:
            raw = f.read()

        digest = hashlib.sha1(raw).hexdigest()[:16]
        final_path = os.path.join(temp_dir, "paste_{}.png".format(digest))

        if os.path.exists(final_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        else:
            os.replace(tmp_path, final_path)

        return final_path
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        return None


def remove_paste_files(paths):
    """删除本插件生成的剪贴板临时图，别碰用户自己的文件。"""
    temp_dir = get_paste_temp_dir()
    if not temp_dir:
        return

    root = normalize_path_str(temp_dir)
    for path in paths or []:
        full = normalize_path_str(path)
        if not full.startswith(root):
            continue
        if not os.path.basename(full).startswith("paste_"):
            continue
        try:
            if os.path.isfile(full):
                os.remove(full)
        except Exception:
            pass


def clipboard_image_paths():
    """从系统剪贴板取参考图：优先本地图片文件，其次位图转存。"""
    out = []

    app = QtWidgets.QApplication.instance()
    if app is None:
        return out

    try:
        clipboard = app.clipboard()
    except Exception:
        return out

    if clipboard is None:
        return out

    try:
        mime = clipboard.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                if not url.isLocalFile():
                    continue
                path = url.toLocalFile()
                if is_supported_image_path(path):
                    out.append(os.path.normpath(path))
    except Exception:
        pass

    if out:
        return out

    try:
        saved = save_clipboard_image(clipboard.image())
    except Exception:
        saved = None

    if saved:
        out.append(saved)

    return out


class ReferenceListWidget(QtWidgets.QListWidget):
    """参考图列表，额外支持从资源管理器拖入图片。"""

    imageFilesDropped = QtCore.Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DropOnly)

    @staticmethod
    def _dropped_paths(event):
        mime = event.mimeData()
        paths = []
        if mime is None or not mime.hasUrls():
            return paths
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if is_supported_image_path(path):
                paths.append(os.path.normpath(path))
        return paths

    def dragEnterEvent(self, event):
        if self._dropped_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._dropped_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self._dropped_paths(event)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.imageFilesDropped.emit(paths)


class ReferenceImagesDialog(QtWidgets.QDialog):
    def __init__(self, image_paths=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("参考图管理")
        self.resize(760, 520)

        self.image_paths = list(image_paths or [])

        # 顺手清理过期的剪贴板临时图，正在用的不动
        purge_paste_temp_files(self.image_paths)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        top_tip = QtWidgets.QLabel("可添加多张参考图，生成时将按顺序提交。支持 Ctrl+V 粘贴剪贴板图片，也可直接把图片文件拖进左侧列表。")
        top_tip.setStyleSheet("color:#cfcfcf;")
        top_tip.setWordWrap(True)
        root.addWidget(top_tip)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        root.addLayout(body, 1)

        left_col = QtWidgets.QVBoxLayout()
        left_col.setSpacing(8)
        body.addLayout(left_col, 0)

        self.list_widget = ReferenceListWidget()
        self.list_widget.setMinimumWidth(300)
        self.list_widget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        left_col.addWidget(self.list_widget, 1)

        btn_row1 = QtWidgets.QHBoxLayout()
        btn_row1.setSpacing(6)
        left_col.addLayout(btn_row1)

        self.add_btn = QtWidgets.QPushButton("添加")
        self.paste_btn = QtWidgets.QPushButton("粘贴")
        self.paste_btn.setToolTip("从剪贴板粘贴图片（Ctrl+V）")
        btn_row1.addWidget(self.add_btn)
        btn_row1.addWidget(self.paste_btn)

        btn_row2 = QtWidgets.QHBoxLayout()
        btn_row2.setSpacing(6)
        left_col.addLayout(btn_row2)

        self.remove_btn = QtWidgets.QPushButton("删除")
        self.clear_btn = QtWidgets.QPushButton("清空")
        btn_row2.addWidget(self.remove_btn)
        btn_row2.addWidget(self.clear_btn)

        self.open_btn = QtWidgets.QPushButton("打开文件")
        left_col.addWidget(self.open_btn)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setStyleSheet("color:#8fb98f;")
        self.status_label.setWordWrap(True)
        left_col.addWidget(self.status_label)

        self._status_timer = QtCore.QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.status_label.setText(""))

        right_col = QtWidgets.QVBoxLayout()
        right_col.setSpacing(8)
        body.addLayout(right_col, 1)

        self.info_label = QtWidgets.QLabel("未选择参考图")
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("color:#cfcfcf;")
        right_col.addWidget(self.info_label, 0)

        self.preview_label = QLabelPreviewBox()
        right_col.addWidget(self.preview_label, 1)

        btn_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        root.addWidget(btn_box)

        self.add_btn.clicked.connect(self.on_add_clicked)
        self.paste_btn.clicked.connect(self.on_paste_clicked)
        self.remove_btn.clicked.connect(self.on_remove_clicked)
        self.clear_btn.clicked.connect(self.on_clear_clicked)
        self.open_btn.clicked.connect(self.on_open_clicked)
        self.list_widget.currentItemChanged.connect(self.on_current_item_changed)
        self.list_widget.imageFilesDropped.connect(self.on_files_dropped)
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)

        # Ctrl+V 走标准 Paste 快捷键，作用域限在本对话框内
        self._paste_shortcut = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Paste, self)
        self._paste_shortcut.setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
        self._paste_shortcut.activated.connect(self.on_paste_clicked)

        self.refresh_list()

    def refresh_list(self):
        self.list_widget.clear()

        for i, path in enumerate(self.image_paths):
            label = "参考图{}".format(i + 1)
            text = "{}  |  {}".format(label, os.path.basename(path))
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            self.list_widget.addItem(item)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        else:
            self.preview_label.clear_preview()
            self.info_label.setText("未选择参考图")

    def _flash_status(self, text):
        self.status_label.setText(text)
        self._status_timer.start(4000)

    def _add_image_paths(self, paths):
        existing = set(normalize_path_str(p) for p in self.image_paths)
        added = 0

        for path in paths or []:
            if not is_supported_image_path(path):
                continue
            norm = normalize_path_str(path)
            if norm in existing:
                continue
            self.image_paths.append(path)
            existing.add(norm)
            added += 1

        if added:
            self.refresh_list()
            self.list_widget.setCurrentRow(self.list_widget.count() - 1)

        return added

    def on_add_clicked(self):
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "选择参考图",
            os.path.expanduser("~/Pictures"),
            IMAGE_FILE_FILTER
        )
        if not files:
            return

        added = self._add_image_paths(files)
        if added == 0:
            self._flash_status("选中的图片已在列表中")

    def on_paste_clicked(self):
        paths = clipboard_image_paths()
        if not paths:
            self._flash_status("剪贴板里没有找到图片")
            return

        added = self._add_image_paths(paths)
        if added:
            self._flash_status("已粘贴 {} 张参考图".format(added))
        else:
            self._flash_status("剪贴板里的图片已在列表中")

    def on_files_dropped(self, paths):
        added = self._add_image_paths(paths)
        if added:
            self._flash_status("已拖入 {} 张参考图".format(added))
        else:
            self._flash_status("拖入的图片已在列表中")

    def on_remove_clicked(self):
        item = self.list_widget.currentItem()
        if item is None:
            return

        path = item.data(QtCore.Qt.ItemDataRole.UserRole)
        target = normalize_path_str(path)
        self.image_paths = [p for p in self.image_paths if normalize_path_str(p) != target]
        remove_paste_files([path])
        self.refresh_list()

    def on_clear_clicked(self):
        removed = list(self.image_paths)
        self.image_paths = []
        remove_paste_files(removed)
        self.refresh_list()

    def on_open_clicked(self):
        item = self.list_widget.currentItem()
        if item is None:
            return

        path = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if path and os.path.exists(path):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))

    def on_current_item_changed(self, current, previous):
        if current is None:
            self.preview_label.clear_preview()
            self.info_label.setText("未选择参考图")
            return

        path = current.data(QtCore.Qt.ItemDataRole.UserRole)
        self.info_label.setText("路径: {}".format(path))

        # 解码时就降到预览需要的尺寸，不把 4K 原图整张解进内存
        image, orig = read_image_scaled(path, max_side=PREVIEW_MAX_SIDE)
        if image.isNull():
            self.preview_label.clear_preview()
            self.info_label.setText("图片无法加载: {}".format(path))
            return

        if orig is not None and orig.isValid():
            self.info_label.setText("路径: {}\n分辨率: {} × {}".format(path, orig.width(), orig.height()))

        self.preview_label.set_pixmap(QtGui.QPixmap.fromImage(image))

    def get_image_paths(self):
        return list(self.image_paths)
