# -*- coding: utf-8 -*-
"""widgets module - split from AI_View_To_Paint.py (auto-generated)."""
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
from ai_view_to_paint.config import (
    PREVIEW_RESIZE_DEBOUNCE_MS,
    THUMB_CELL_PAD,
    THUMB_FIT_TO_WIDTH,
    THUMB_FIXED_COLUMNS,
    THUMB_GRID_H,
    THUMB_GRID_MAX_W,
    THUMB_GRID_MIN_W,
    THUMB_GRID_W,
)


# 缩略图角标使用的自定义 data role（UserRole 存 record，+1 类型，+2 分辨率）
THUMB_KIND_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1
THUMB_RESOLUTION_ROLE = QtCore.Qt.ItemDataRole.UserRole + 2
# 该 item 是否已排入/正在执行缩略图异步加载（防止重复入队）
THUMB_PENDING_ROLE = QtCore.Qt.ItemDataRole.UserRole + 3


# ---------------------------------------------------------------------------
# 图片解码：统一走 QImageReader，并尽量在解码阶段就降采样
# ---------------------------------------------------------------------------

def fit_size_keep_aspect(orig, target):
    """把 orig 等比缩放，使其完整落入 target（不裁剪，允许放大）。"""
    if orig is None or target is None:
        return QtCore.QSize()
    if orig.width() <= 0 or orig.height() <= 0:
        return QtCore.QSize()
    if target.width() <= 0 or target.height() <= 0:
        return QtCore.QSize(orig)

    scale = min(
        float(target.width()) / float(orig.width()),
        float(target.height()) / float(orig.height())
    )
    return QtCore.QSize(
        max(1, int(round(orig.width() * scale))),
        max(1, int(round(orig.height() * scale)))
    )


def fit_size_max_side(orig, max_side):
    """把 orig 等比缩放，使最长边不超过 max_side（不放大）。"""
    if orig is None or max_side is None or max_side <= 0:
        return QtCore.QSize(orig) if orig is not None else QtCore.QSize()
    if orig.width() <= 0 or orig.height() <= 0:
        return QtCore.QSize()

    longest = max(orig.width(), orig.height())
    if longest <= max_side:
        return QtCore.QSize(orig)

    return fit_size_keep_aspect(orig, QtCore.QSize(max_side, max_side))


def read_image_scaled(path, target=None, max_side=None):
    """解码图片并按需要降采样，返回 (QImage, 原始尺寸)。

    关键点：尽量用 QImageReader.setScaledSize 让解码器直接输出小图，
    而不是先解出 4096×4096 再缩到 132——后者是画廊卡顿的主要来源。
    本函数不接触任何 GUI 对象，可在后台线程调用。
    """
    empty_size = QtCore.QSize()
    try:
        reader = QtGui.QImageReader(path)
        reader.setAutoTransform(True)

        orig = reader.size()
        orig_valid = orig is not None and orig.isValid() and orig.width() > 0 and orig.height() > 0

        want = QtCore.QSize()
        if target is not None and target.isValid() and target.width() > 0:
            if orig_valid:
                want = fit_size_keep_aspect(orig, QtCore.QSize(target))
            else:
                want = QtCore.QSize(target)
        elif max_side and orig_valid:
            want = fit_size_max_side(orig, int(max_side))
        elif max_side:
            want = QtCore.QSize(int(max_side), int(max_side))

        if want.isValid() and want.width() > 0 and orig_valid and want != orig:
            reader.setScaledSize(want)
            image = reader.read()
            if not image.isNull():
                # 极少数格式不认 scaledSize，这里兜底再缩一次，避免把 4K 原图丢给主线程
                if (image.width() > want.width() * 1.02) or (image.height() > want.height() * 1.02):
                    image = image.scaled(
                        want,
                        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                        QtCore.Qt.TransformationMode.SmoothTransformation
                    )
                return image, QtCore.QSize(orig)

        # 上面没走通（格式不支持降采样 / 拿不到原始尺寸），退回普通解码
        reader2 = QtGui.QImageReader(path)
        reader2.setAutoTransform(True)
        image = reader2.read()
        if image.isNull():
            return QtGui.QImage(), empty_size

        real_orig = QtCore.QSize(image.size())

        if want.isValid() and want.width() > 0 and image.size() != want:
            image = image.scaled(
                want,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation
            )
        return image, real_orig
    except Exception:
        return QtGui.QImage(), empty_size


class ImageLoadSignals(QtCore.QObject):
    """后台解码任务的结果信号：job_id, path, image, 原始尺寸。"""
    finished = QtCore.Signal(int, str, QtGui.QImage, QtCore.QSize)


class ImageLoadTask(QtCore.QRunnable):
    """后台解码一张图片（解码阶段降采样），完成后通过信号回传 QImage。"""

    def __init__(self, job_id, path, signals, target=None, max_side=None):
        super().__init__()
        self.setAutoDelete(True)
        self.job_id = int(job_id)
        self.path = str(path or "")
        self.signals = signals
        self.target = QtCore.QSize(target) if target is not None else None
        self.max_side = int(max_side) if max_side else 0

    def run(self):
        image, orig = read_image_scaled(
            self.path,
            target=self.target,
            max_side=self.max_side or None
        )
        try:
            self.signals.finished.emit(
                self.job_id,
                self.path,
                image if image is not None else QtGui.QImage(),
                orig if orig is not None else QtCore.QSize()
            )
        except Exception:
            pass


def draw_corner_badge(painter, x, y, w, h, text, fill_hex, radius=4, alpha=215,
                      text_color="#ffffff", outline_alpha=45):
    """在指定矩形位置绘制一个半透明圆角角标（图片叠加信息用）。"""
    color = QtGui.QColor(fill_hex)
    color.setAlpha(alpha)

    path = QtGui.QPainterPath()
    path.addRoundedRect(QtCore.QRectF(x, y, w, h), radius, radius)

    painter.fillPath(path, color)
    painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, outline_alpha)))
    painter.drawPath(path)

    painter.setPen(QtGui.QColor(text_color))
    painter.drawText(
        QtCore.QRectF(x, y, w, h),
        QtCore.Qt.AlignmentFlag.AlignCenter,
        text
    )

    return w


class PreviewImageLabel(QtWidgets.QLabel):
    """预览图控件，支持在图片左上角 / 右上角叠加信息角标。

    左上角一般放图片类型（UV贴图 / 多视角 / 单视角 ...），
    右上角一般放分辨率（2048 × 2048）。
    """

    BADGE_MARGIN = 8
    BADGE_PAD_X = 7
    BADGE_PAD_Y = 4
    BADGE_RADIUS = 4
    BADGE_MIN_IMAGE_W = 96
    BADGE_MIN_IMAGE_H = 64

    BADGE_LEFT_FILL = "#3d5a80"
    BADGE_RIGHT_FILL = "#141414"
    BADGE_FILL_ALPHA = 215
    BADGE_TEXT_COLOR = "#ffffff"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Ignored
        )
        self.setMinimumSize(100, 100)
        self._source_pixmap = None
        self._display_rect = QtCore.QRect()
        self._badge_left = ""
        self._badge_right = ""

        # 缩放结果缓存：拖动面板时会连续触发 resize，每次都 SmoothTransformation
        # 重算 4K 图非常慢，所以缓存「上一次的尺寸 + 结果」，尺寸没变就直接用
        self._scaled_cache = None
        self._scaled_cache_key = None

        # 拖动过程中先用快速缩放顶上，停手后再做一次平滑缩放
        self._refine_timer = QtCore.QTimer(self)
        self._refine_timer.setSingleShot(True)
        self._refine_timer.setInterval(PREVIEW_RESIZE_DEBOUNCE_MS)
        self._refine_timer.timeout.connect(self._refine_scaled)

    def _refine_scaled(self):
        self.refresh(smooth=True)

    def set_overlay_badges(self, left_text="", right_text=""):
        """设置叠加角标文字，传空字符串表示不显示。"""
        self._badge_left = str(left_text or "").strip()
        self._badge_right = str(right_text or "").strip()
        self.update()

    def clear_overlay_badges(self):
        self._badge_left = ""
        self._badge_right = ""
        self.update()

    def set_source_pixmap(self, pixmap):
        self._source_pixmap = pixmap
        self._scaled_cache = None
        self._scaled_cache_key = None
        self.refresh()

    def clear_source_pixmap(self):
        self._source_pixmap = None
        self._display_rect = QtCore.QRect()
        self._scaled_cache = None
        self._scaled_cache_key = None
        self.clear_overlay_badges()
        self.clear()

    def refresh(self, smooth=True):
        if self._source_pixmap is None or self._source_pixmap.isNull():
            self._display_rect = QtCore.QRect()
            self.clear()
            return

        target_size = self.size()
        if target_size.width() < 10 or target_size.height() < 10:
            return

        src_size = self._source_pixmap.size()
        cache_key = (src_size.width(), src_size.height(),
                     target_size.width(), target_size.height(), smooth)

        scaled = self._scaled_cache if self._scaled_cache_key == cache_key else None

        if scaled is None or scaled.isNull():
            scaled = self._source_pixmap.scaled(
                target_size,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation if smooth
                else QtCore.Qt.TransformationMode.FastTransformation
            )
            # 平滑结果是最终画面，值得缓存；快速结果不缓存，避免污染缓存
            if smooth:
                self._scaled_cache = scaled
                self._scaled_cache_key = cache_key

        self.setPixmap(scaled)
        self._display_rect = self._compute_display_rect(scaled.size())

    def _compute_display_rect(self, size):
        rect = self.contentsRect()
        w = min(size.width(), rect.width())
        h = min(size.height(), rect.height())
        x = rect.x() + int((rect.width() - w) / 2)
        y = rect.y() + int((rect.height() - h) / 2)
        return QtCore.QRect(x, y, w, h)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._source_pixmap is None or self._source_pixmap.isNull():
            return
        # 先出画面（快速缩放），停手后再补一次平滑缩放
        self.refresh(smooth=False)
        self._refine_timer.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        self._paint_badges()

    def _paint_badges(self):
        if not self._badge_left and not self._badge_right:
            return
        if self._source_pixmap is None or self._source_pixmap.isNull():
            return

        rect = self._display_rect
        if rect.isEmpty():
            return
        if rect.width() < self.BADGE_MIN_IMAGE_W or rect.height() < self.BADGE_MIN_IMAGE_H:
            return

        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

            font = painter.font()
            point_size = font.pointSize()
            if point_size <= 0:
                point_size = 9
            font.setPointSize(point_size)
            font.setBold(True)
            painter.setFont(font)

            fm = QtGui.QFontMetrics(font)
            margin = self.BADGE_MARGIN
            pad_x = self.BADGE_PAD_X
            badge_h = fm.height() + self.BADGE_PAD_Y * 2

            left_w = fm.horizontalAdvance(self._badge_left) + pad_x * 2 if self._badge_left else 0
            right_w = fm.horizontalAdvance(self._badge_right) + pad_x * 2 if self._badge_right else 0

            if badge_h + margin * 2 > rect.height():
                return

            show_right = bool(right_w) and (left_w + right_w + margin * 3 <= rect.width())

            top = rect.top() + margin

            if left_w:
                self._draw_badge(
                    painter,
                    rect.left() + margin,
                    top,
                    left_w,
                    badge_h,
                    self._badge_left,
                    self.BADGE_LEFT_FILL
                )

            if show_right:
                self._draw_badge(
                    painter,
                    rect.right() - margin - right_w,
                    top,
                    right_w,
                    badge_h,
                    self._badge_right,
                    self.BADGE_RIGHT_FILL
                )
        finally:
            painter.end()

    def _draw_badge(self, painter, x, y, w, h, text, fill_hex):
        draw_corner_badge(
            painter,
            x, y, w, h,
            text,
            fill_hex,
            radius=self.BADGE_RADIUS,
            alpha=self.BADGE_FILL_ALPHA,
            text_color=self.BADGE_TEXT_COLOR
        )

    def sizeHint(self):
        return QtCore.QSize(800, 600)

    def minimumSizeHint(self):
        return QtCore.QSize(200, 160)


class ThumbIconOnlyDelegate(QtWidgets.QStyledItemDelegate):
    """只画缩略图的 delegate，并在缩略图左上角画类型、右上角画分辨率。"""

    BADGE_MARGIN = 4
    BADGE_PAD_X = 4
    BADGE_PAD_Y = 2
    BADGE_RADIUS = 3
    BADGE_FONT_SIZE = 8
    BADGE_MIN_W = 56
    BADGE_MIN_H = 40

    BADGE_KIND_FILL = "#3d5a80"
    BADGE_RESOLUTION_FILL = "#141414"
    BADGE_FILL_ALPHA = 215

    def __init__(self, thumb_size, parent=None):
        super().__init__(parent)
        self.thumb_size = thumb_size
        self.grid_size = QtCore.QSize(THUMB_GRID_W, THUMB_GRID_H)

    def set_thumb_size(self, thumb_size):
        if isinstance(thumb_size, QtCore.QSize):
            self.thumb_size = QtCore.QSize(thumb_size)

    def set_grid_size(self, grid_size):
        if isinstance(grid_size, QtCore.QSize):
            self.grid_size = QtCore.QSize(grid_size)

    def _draw_badges(self, painter, rect, index):
        kind = str(index.data(THUMB_KIND_ROLE) or "").strip()
        resolution = str(index.data(THUMB_RESOLUTION_ROLE) or "").strip()

        if not kind and not resolution:
            return
        if rect.width() < self.BADGE_MIN_W or rect.height() < self.BADGE_MIN_H:
            return

        font = QtGui.QFont(painter.font())
        font.setPointSize(self.BADGE_FONT_SIZE)
        font.setBold(True)
        painter.setFont(font)

        fm = QtGui.QFontMetrics(font)
        margin = self.BADGE_MARGIN
        pad_x = self.BADGE_PAD_X
        badge_h = fm.height() + self.BADGE_PAD_Y * 2

        if badge_h + margin * 2 > rect.height():
            return

        kind_w = fm.horizontalAdvance(kind) + pad_x * 2 if kind else 0
        res_w = fm.horizontalAdvance(resolution) + pad_x * 2 if resolution else 0

        top = rect.top() + margin

        if kind_w:
            draw_corner_badge(
                painter,
                rect.left() + margin,
                top,
                kind_w,
                badge_h,
                kind,
                self.BADGE_KIND_FILL,
                radius=self.BADGE_RADIUS,
                alpha=self.BADGE_FILL_ALPHA
            )

        if res_w and (kind_w + res_w + margin * 3 <= rect.width()):
            draw_corner_badge(
                painter,
                rect.right() - margin - res_w,
                top,
                res_w,
                badge_h,
                resolution,
                self.BADGE_RESOLUTION_FILL,
                radius=self.BADGE_RADIUS,
                alpha=self.BADGE_FILL_ALPHA
            )

    def paint(self, painter, option, index):
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)

        painter.save()
        try:
            opt.state = opt.state & ~QtWidgets.QStyle.StateFlag.State_HasFocus

            item_rect = opt.rect

            icon_w = min(self.thumb_size.width(), item_rect.width())
            icon_h = min(self.thumb_size.height(), item_rect.height())
            icon_x = item_rect.x() + int((item_rect.width() - icon_w) / 2)
            icon_y = item_rect.y() + 4
            icon_rect = QtCore.QRect(icon_x, icon_y, icon_w, icon_h)

            if opt.state & QtWidgets.QStyle.StateFlag.State_Selected:
                sel_rect = icon_rect.adjusted(-4, -4, 4, 4)
                painter.fillRect(sel_rect, QtGui.QColor("#3d5a80"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#6fa8dc")))
                painter.drawRect(sel_rect.adjusted(0, 0, -1, -1))

            icon = index.data(QtCore.Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QtGui.QIcon) and not icon.isNull():
                pixmap = icon.pixmap(self.thumb_size)
                if not pixmap.isNull():
                    # 图标实际尺寸可能与当前格子不一致（尺寸刚变、缩略图还没重建），居中绘制
                    px = icon_x + int((icon_w - pixmap.width()) / 2)
                    py = icon_y + int((icon_h - pixmap.height()) / 2)
                    painter.drawPixmap(px, py, pixmap)

            self._draw_badges(painter, icon_rect, index)

        finally:
            painter.restore()

    def sizeHint(self, option, index):
        return QtCore.QSize(self.grid_size)


class ThumbListWidget(QtWidgets.QListWidget):
    """图标模式缩略图列表，支持按可用宽度自适应格子尺寸（铺满、不留空条）。"""

    thumb_metrics_changed = QtCore.Signal(QtCore.QSize)

    FIT_SAFE_MARGIN = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enable_file_drag = False
        self.drag_use_result_path = True

        self.fit_to_width = THUMB_FIT_TO_WIDTH
        self.grid_min_w = THUMB_GRID_MIN_W
        self.grid_max_w = THUMB_GRID_MAX_W
        self.cell_pad = THUMB_CELL_PAD
        self.fixed_columns = THUMB_FIXED_COLUMNS
        self._fit_recalibrate_left = 0

        # 垂直滚动条常驻：viewport 宽度因此稳定，列数不会因滚动条出现/消失来回跳
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

        # 监听 viewport 自身的宽度变化（滚动条、样式变化不经过本控件的 resizeEvent）
        self.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() == QtCore.QEvent.Type.Resize:
            QtCore.QTimer.singleShot(0, self.apply_fit_layout)
        return super().eventFilter(obj, event)

    def apply_fit_layout(self):
        """按当前可用宽度重算格子与缩略图尺寸，返回 (grid_size, icon_size)。"""
        if not self.fit_to_width:
            return self.gridSize(), self.iconSize()

        viewport = self.viewport()
        avail = (viewport.width() if viewport is not None else 0) - self.FIT_SAFE_MARGIN
        if avail < self.grid_min_w:
            return self.gridSize(), self.iconSize()

        spacing = max(0, self.spacing())

        if self.fixed_columns and self.fixed_columns > 0:
            cols = max(1, int(self.fixed_columns))
        else:
            # 以「格子涨到上限还放得下」为准则加列，而不是无限把格子拉大
            step = max(1, self.grid_max_w + spacing)
            cols = max(1, int(math.ceil(float(avail) / float(step))))

        while True:
            cell = int((avail - spacing * (cols - 1)) // cols)
            cell = max(self.grid_min_w, min(self.grid_max_w, cell))
            if cols == 1 or cols * cell + spacing * (cols - 1) <= avail:
                break
            cols -= 1

        grid = QtCore.QSize(cell, cell)
        side = max(32, cell - self.cell_pad)
        icon = QtCore.QSize(side, side)

        changed = False
        if grid != self.gridSize():
            self.setGridSize(grid)
            changed = True
        if icon != self.iconSize():
            self.setIconSize(icon)
            changed = True

        delegate = self.itemDelegate()
        setter = getattr(delegate, "set_thumb_size", None)
        if callable(setter):
            setter(icon)
        grid_setter = getattr(delegate, "set_grid_size", None)
        if callable(grid_setter):
            grid_setter(grid)

        recalibrate_left = getattr(self, "_fit_recalibrate_left", 0)

        if changed:
            self.scheduleDelayedItemsLayout()
            self.thumb_metrics_changed.emit(icon)

            # 滚动条出现/消失会再改变可用宽度，下一轮事件循环补算一次（最多两轮，避免来回震荡）
            if recalibrate_left > 0:
                self._fit_recalibrate_left = recalibrate_left - 1
                QtCore.QTimer.singleShot(0, self.apply_fit_layout)
        else:
            self._fit_recalibrate_left = 0

        return grid, icon

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_recalibrate_left = 2
        self.apply_fit_layout()

    def _icon_hit_rect(self, item):
        rect = self.visualItemRect(item)
        icon_size = self.iconSize()

        icon_w = min(icon_size.width(), rect.width())
        icon_h = min(icon_size.height(), rect.height())

        x = rect.x() + int((rect.width() - icon_w) / 2)
        y = rect.y() + 4

        return QtCore.QRect(x, y, icon_w, icon_h)

    def item_at_icon_pos(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return None

        rect = self._icon_hit_rect(item)
        # 几何信息还没算出来时（布局未完成）不要误判为「点空」，否则点击会失效
        if rect.isValid() and not rect.isEmpty() and not rect.contains(pos):
            return None
        return item

    def mousePressEvent(self, event):
        item = self.item_at_icon_pos(event.pos())
        if item is None:
            self.clearSelection()
            self.setCurrentItem(None)
            return
        super().mousePressEvent(event)

    def _drag_exec(self, drag):
        return drag.exec(QtCore.Qt.DropAction.CopyAction)

    def startDrag(self, supportedActions):
        if not self.enable_file_drag:
            return

        item = self.currentItem()
        if item is None:
            return

        record = item.data(QtCore.Qt.ItemDataRole.UserRole) or {}

        if self.drag_use_result_path:
            path = record.get("result_path") or record.get("capture_path")
        else:
            path = record.get("capture_path") or record.get("result_path")

        if not path or not os.path.exists(path):
            return

        resource_url = None
        if sp_resource is not None:
            try:
                usage = None
                usage_members = getattr(sp_resource.Usage, "__members__", {})
                for name in ["Texture", "Textures", "Bitmap", "Image"]:
                    if name in usage_members:
                        usage = getattr(sp_resource.Usage, name)
                        break
                if usage is None:
                    for name in usage_members.keys():
                        low = name.lower()
                        if "texture" in low or "bitmap" in low or "image" in low:
                            usage = getattr(sp_resource.Usage, name)
                            break

                if usage is not None:
                    res = sp_resource.import_project_resource(
                        file_path=path,
                        resource_usage=usage,
                        name=os.path.splitext(os.path.basename(path))[0],
                        group="AIViewToPaint"
                    )
                    rid = res.identifier()
                    resource_url = str(rid.url())

            except Exception as e:
                print("[ThumbListWidget] import resource failed: {}".format(e))

        mime = QtCore.QMimeData()

        if resource_url:
            mime.setUrls([QtCore.QUrl(resource_url)])
            mime.setText(resource_url)
            mime.setData(
                "application/x-substance-resource-url",
                resource_url.encode("utf-8")
            )
        else:
            mime.setUrls([QtCore.QUrl.fromLocalFile(path)])
            mime.setText(path)

        drag = QtGui.QDrag(self)
        drag.setMimeData(mime)

        icon = item.icon()
        if isinstance(icon, QtGui.QIcon) and not icon.isNull():
            drag.setPixmap(icon.pixmap(self.iconSize()))

        self._drag_exec(drag)


class QLabelPreviewBox(QtWidgets.QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 320)
        self.setStyleSheet("background:#1f1f1f; border:1px solid #555;")
        self._pixmap = None
        self._scaled_cache = None
        self._scaled_cache_key = None
        self.setText("预览")

    def set_pixmap(self, pixmap):
        self._pixmap = pixmap
        self._scaled_cache = None
        self._scaled_cache_key = None
        self.refresh()

    def clear_preview(self):
        self._pixmap = None
        self._scaled_cache = None
        self._scaled_cache_key = None
        self.setPixmap(QtGui.QPixmap())
        self.setText("预览")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh()

    def refresh(self):
        if self._pixmap is None or self._pixmap.isNull():
            return

        target = self.size()
        if target.width() < 10 or target.height() < 10:
            return

        key = (self._pixmap.width(), self._pixmap.height(), target.width(), target.height())
        scaled = self._scaled_cache if self._scaled_cache_key == key else None

        if scaled is None or scaled.isNull():
            scaled = self._pixmap.scaled(
                target,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation
            )
            self._scaled_cache = scaled
            self._scaled_cache_key = key

        self.setPixmap(scaled)
        self.setText("")
