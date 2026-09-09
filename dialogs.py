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
from ai_view_to_paint.config import API_BASE, DEFAULT_MAX_CONCURRENT_TASKS, DEFAULT_MODEL, DEFAULT_OUTPUT_DIR, MAX_CONCURRENT_TASKS_LIMIT, PREVIEW_MAX_SIDE, PROVIDER_GRSAI, PROVIDER_PRESETS, RESULT_PATH, SUBMIT_PATH
from ai_view_to_paint.utils import merge_plugin_settings, normalize_path_str
from ai_view_to_paint.widgets import QLabelPreviewBox, read_image_scaled

class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, settings_data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(560, 430)

        self.settings_data = merge_plugin_settings(settings_data)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        root.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)

        tip = QtWidgets.QLabel("配置API接口。")
        tip.setStyleSheet("color:#cfcfcf;")
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.form = QtWidgets.QFormLayout()
        self.form.setHorizontalSpacing(8)
        self.form.setVerticalSpacing(8)
        root.addLayout(self.form)

        self.api_base_edit = QtWidgets.QLineEdit(self.settings_data.get("api_base", ""))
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
        self.form.addRow("默认模型", self.model_edit)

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

        btn_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        root.addWidget(btn_box)

        root.addStretch(1)

        # 只保留 GRSAI 一个平台，界面不再提供平台切换；
        # 若历史配置是其它平台，这里统一拉回 GRSAI 预设
        self.apply_grsai_preset()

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
            "output_dir": self.output_dir_edit.text().strip(),
            "max_concurrent_tasks": int(self.max_tasks_spin.value()),
        })


class ReferenceImagesDialog(QtWidgets.QDialog):
    def __init__(self, image_paths=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("参考图管理")
        self.resize(760, 520)

        self.image_paths = list(image_paths or [])

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        top_tip = QtWidgets.QLabel("可添加多张参考图，生成时将按顺序提交。")
        top_tip.setStyleSheet("color:#cfcfcf;")
        top_tip.setWordWrap(True)
        root.addWidget(top_tip)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        root.addLayout(body, 1)

        left_col = QtWidgets.QVBoxLayout()
        left_col.setSpacing(8)
        body.addLayout(left_col, 0)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setMinimumWidth(300)
        self.list_widget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        left_col.addWidget(self.list_widget, 1)

        btn_row1 = QtWidgets.QHBoxLayout()
        btn_row1.setSpacing(6)
        left_col.addLayout(btn_row1)

        self.add_btn = QtWidgets.QPushButton("添加")
        self.remove_btn = QtWidgets.QPushButton("删除")
        btn_row1.addWidget(self.add_btn)
        btn_row1.addWidget(self.remove_btn)

        btn_row2 = QtWidgets.QHBoxLayout()
        btn_row2.setSpacing(6)
        left_col.addLayout(btn_row2)

        self.clear_btn = QtWidgets.QPushButton("清空")
        self.open_btn = QtWidgets.QPushButton("打开文件")
        btn_row2.addWidget(self.clear_btn)
        btn_row2.addWidget(self.open_btn)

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
        self.remove_btn.clicked.connect(self.on_remove_clicked)
        self.clear_btn.clicked.connect(self.on_clear_clicked)
        self.open_btn.clicked.connect(self.on_open_clicked)
        self.list_widget.currentItemChanged.connect(self.on_current_item_changed)
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)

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

    def on_add_clicked(self):
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "选择参考图",
            os.path.expanduser("~/Pictures"),
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not files:
            return

        existing = set(normalize_path_str(p) for p in self.image_paths)

        for f in files:
            nf = normalize_path_str(f)
            if nf not in existing:
                self.image_paths.append(f)
                existing.add(nf)

        self.refresh_list()

    def on_remove_clicked(self):
        item = self.list_widget.currentItem()
        if item is None:
            return

        path = item.data(QtCore.Qt.ItemDataRole.UserRole)
        target = normalize_path_str(path)
        self.image_paths = [p for p in self.image_paths if normalize_path_str(p) != target]
        self.refresh_list()

    def on_clear_clicked(self):
        self.image_paths = []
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
