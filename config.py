# -*- coding: utf-8 -*-
"""config module - split from AI_View_To_Paint.py (auto-generated)."""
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

API_BASE = "https://grsai.dakka.com.cn"


SUBMIT_PATH = "/v1/api/generate"


RESULT_PATH = "/v1/api/result"


DEFAULT_MODEL = "nano-banana-2"


DEFAULT_ASPECT_RATIO = "auto"


DEFAULT_IMAGE_SIZE = "2K"


ALLOWED_MODELS = [
    "nano-banana-2",
    "nano-banana-pro",
    "gpt-image-2",
    "gpt-image-2-vip",
]


DEFAULT_POLL_INTERVAL = 1.5


DEFAULT_POLL_TIMEOUT = 300


# 同时进行的最大生成任务数（接口支持异步提交 + 轮询，可多任务并发）
# 并发越高越容易触发上游限流/中断，默认取较稳的 3，可在设置界面上调
DEFAULT_MAX_CONCURRENT_TASKS = 3


# 两次"提交请求"之间的最小间隔（秒），用于多任务并发时错峰，避免上游中断
DEFAULT_SUBMIT_MIN_INTERVAL = 0.8


# 多视角模式单个视角最多尝试多少次（首次提交 + 自动重提），用于上游中断/超时等可重试错误
# 3 = 首次 1 次 + 失败后最多重提 2 次
MAX_GENERATE_ATTEMPTS = 3


MAX_CONCURRENT_TASKS_LIMIT = 20


DEFAULT_OUTPUT_DIR = os.path.expanduser("~/Pictures/sp_ai_outputs")


PROVIDER_GRSAI = "grsai"


PROVIDER_PRESETS = {
    PROVIDER_GRSAI: {
        "label": "GRSAI",
        "api_base": "https://grsai.dakka.com.cn",
        "submit_path": "/v1/api/generate",
        "result_path": "/v1/api/result",
        "auth_mode": "bearer",
    },
}


DEFAULT_SETTINGS = {
    "provider": PROVIDER_GRSAI,
    "api_base": API_BASE,
    "api_key": "",
    "auth_mode": "bearer",
    "submit_path": SUBMIT_PATH,
    "result_path": RESULT_PATH,
    "default_model": DEFAULT_MODEL,
    "default_image_size": DEFAULT_IMAGE_SIZE,
    "poll_interval": DEFAULT_POLL_INTERVAL,
    "poll_timeout": DEFAULT_POLL_TIMEOUT,
    "max_concurrent_tasks": DEFAULT_MAX_CONCURRENT_TASKS,
    "use_data_url_prefix": False,
    "output_dir": DEFAULT_OUTPUT_DIR,

    "provider_api_keys": {},
}


PLUGIN_TITLE = "AI View To Paint"


PANEL_OBJECT_NAME = "ai_view_to_paint_panel_v40"


# 面板初始尺寸（Painter 会记住手动拖动后的布局，这里只影响重置布局后的默认值）
PANEL_DEFAULT_W = 400


PANEL_DEFAULT_H = 860


PANEL_MIN_W = 320


PANEL_MIN_H = 320


THUMB_SIZE = 132


THUMB_GRID_W = 150


THUMB_GRID_H = 150


# 缩略图画廊是否按面板实际宽度自适应铺满（消除右侧多出来的空条）
THUMB_FIT_TO_WIDTH = True


# 单个格子的最大宽度 = 缩略图的「舒适上限」：格子涨到这个值还剩下空间，就再加一列
THUMB_GRID_MAX_W = 176


# 单个格子的最小宽度：列宽的地板，加列后低于这个值就不加（缩略图约 100 起）
THUMB_GRID_MIN_W = 120


# 格子边长与缩略图边长的差值（格子 150 -> 图 132）
THUMB_CELL_PAD = 18


# 强制固定列数，0 表示自动（推荐）。填 2 就是「永远两列」
THUMB_FIXED_COLUMNS = 0


# ---------------------------------------------------------------------------
# 图片加载 / 缓存性能参数
# ---------------------------------------------------------------------------

# 后台解码图片的线程数（解码时直接降采样，不加载 4K 原图）
IMAGE_LOAD_MAX_THREADS = 3


# 缩略图异步加载：单批最多处理多少个，避免一次性打满线程池拖慢 UI
THUMB_LOAD_BATCH = 8


# 缩略图尺寸变化小于这个像素值就不重建图标（拖动面板宽度时的防抖阈值）
THUMB_REFIT_MIN_DELTA = 8


# 缩略图图标缓存上限（条），LRU 淘汰
THUMB_ICON_CACHE_MAX = 800


# 缩略图分辨率文本缓存上限（条）
THUMB_RESOLUTION_CACHE_MAX = 800


# 预览大图解码目标边长上限：超过就降采样，避免 4K 原图常驻内存
PREVIEW_MAX_SIDE = 1600


# 预览大图解码边长的量化步长（避免 label 尺寸每次微调都重新解码）
PREVIEW_SIDE_STEP = 256


# 预览大图缓存张数上限（LRU）
PREVIEW_CACHE_MAX = 8


# 预览大图缩放防抖（毫秒）：拖动面板时先快速显示，停手后再精修
PREVIEW_RESIZE_DEBOUNCE_MS = 160


MODE_SINGLE = "单视角生成"


MODE_MULTI = "多视角映射"


MODE_UV_GUIDE = "UV贴图生成"


MODE_PROMPT_ONLY = "提示词生成"


DEFAULT_SINGLE_PROMPT = """重绘这张模型视角图的贴图效果。

要求：
1. 保持结构、轮廓、视角与构图不变
2. 不改变主体比例，不新增或删减结构

材质指定："""


DEFAULT_SINGLE_REF_PROMPT = """参考参考图的材质与风格，重绘第一张模型视角图。

输入说明：第一张是模型视角图（需要重绘的主体），其余为参考图。

要求：
1. 保持第一张图的结构、轮廓、视角与构图不变
2. 参考后续参考图的材质、配色与风格
3. 不改变主体比例，不新增或删减结构

材质指定："""


DEFAULT_MULTI_PROMPT = """重绘这张模型视角图的贴图效果（本图是模型的多个视角之一）。

要求：
1. 保持结构、轮廓、视角与构图不变
2. 不改变主体比例，不新增或删减结构
3. 材质与配色需与其他视角保持一致

材质指定："""


DEFAULT_MULTI_REF_PROMPT = """参考参考图的材质与风格，重绘第一张模型视角图。

输入说明：第一张是模型视角图（需要重绘的主体），其余为参考图。

要求：
1. 保持第一张图的结构、轮廓、视角与构图不变
2. 参考后续参考图的材质、配色与风格
3. 不改变主体比例，不新增或删减结构
4. 材质与配色需与其他视角保持一致

材质指定："""


DEFAULT_UV_GUIDE_PROMPT = """根据输入图生成最终UV贴图。

输入说明：
1. 第一张图是UV布局图
2. 第二张图是模型四视角参考图，用于判断部位与UV区域的对应关系

要求：
1. 严格保持UV区域、边界、布局与留白不变
2. 根据四视角参考图，将正确的颜色、材质和结构放到对应UV区域
3. 保证前后左右映射关系准确，不要错位、颠倒或混乱
4. 输入图中的颜色仅用于定位，不代表最终颜色

材质指定："""


DEFAULT_UV_GUIDE_REF_PROMPT = """根据输入图生成最终UV贴图，并参考附加参考图的材质、风格与细节表现。

输入说明：
1. 第一张图是UV布局图，决定最终输出的区域、边界与排布
2. 第二张图是模型四视角参考图，用于判断各部位与UV区域的对应关系
3. 其余参考图用于提供材质、配色、风格与细节参考

要求：
1. 严格保持UV区域、边界、布局与留白不变
2. 根据四视角参考图，将正确的颜色、材质和结构放到对应UV区域
3. 在不破坏UV布局和映射关系的前提下，参考附加参考图的材质、配色与风格
4. 输入图中的颜色仅用于定位，不代表最终颜色

材质指定："""


DEFAULT_NORMAL_PROMPT = """根据输入贴图生成一张细节法线贴图（normal），只提取表面细节，不要重建主体大结构。

要求：
1. 保持原图的布局、图案位置和边界位置不变
2. 只保留适合作为表面浮雕、刻线和纹理起伏的高频细节
3. 不新增不存在的结构，不改变原有图案设计
4. 输出适合游戏材质使用的切线空间法线贴图
"""


DEFAULT_PROMPT_ONLY_PROMPT = ""


DEFAULT_PROMPT_ONLY_REF_PROMPT = """请综合输入中的参考图，生成材质、风格与细节一致的效果。"""


MULTIVIEW_SET_4 = [
    ("front", "正视图"),
    ("back", "后视图"),
    ("left", "左视图"),
    ("right", "右视图"),
]


MULTIVIEW_SET_6 = [
    ("front", "正视图"),
    ("back", "后视图"),
    ("left", "左视图"),
    ("right", "右视图"),
    ("top", "顶视图"),
    ("bottom", "底视图"),
]


DEFAULT_MULTI_TILE_SIZE = 1024


DEFAULT_UV_GUIDE_TILE_SIZE = 1024


DEFAULT_ATLAS_BG = "#242424"


MULTIVIEW_SUBJECT_BG_TOLERANCE = 18


MULTIVIEW_SUBJECT_PADDING = 12


MULTIVIEW_SUBJECT_SAMPLE_STEP = 2


MULTIVIEW_PACK_GAP = 18


MULTIVIEW_PACK_OUTER_PADDING = 20


MULTIVIEW_MAX_UPSCALE = 1.0


MULTIVIEW_PACK_SIDE_4 = 2048


MULTIVIEW_PACK_SIDE_6 = 2560


MULTIVIEW_VIEWPORT_TRIM_LEFT = 6


MULTIVIEW_VIEWPORT_TRIM_TOP = 24


MULTIVIEW_VIEWPORT_TRIM_RIGHT = 6


MULTIVIEW_VIEWPORT_TRIM_BOTTOM = 16


MULTIVIEW_ROT_PRESETS = {
    "front": [0.0, 0.0, 0.0],
    "back": [0.0, 180.0, 0.0],
    "left": [0.0, 90.0, 0.0],
    "right": [0.0, -90.0, 0.0],
    "top": [-90.0, 0.0, 0.0],
    "bottom": [90.0, 0.0, 0.0],
}


PROJECTOR_ROTATION_EULER_OFFSET = [0.0, 0.0, 0.0]


PROJECTOR_GLOBAL_SCALE_MULTIPLIER = 0.5


PROJECTOR_VIEW_FIT_SCALE = 2.2


PROJECTOR_DEPTH_SCALE = 3.0


# 欧拉角 -> 旋转矩阵的内在旋转顺序。
# 多视角 6 个预设都是单轴旋转，任意顺序结果一致，此值只影响"任意机位单视角"。
# 若单视角出现镜像/歪斜，改成 "ZYX" 再试。
PROJECTOR_EULER_ORDER = "XYZ"


# 按视角槽位微调 gizmo 欧拉角（度）。用于吸收 Painter 版本差异。
# 例：{"top": [0.0, 180.0, 0.0]}
MULTIVIEW_SLOT_ROT_CALIB = {}


# 按视角槽位微调贴图在平面内的 2D 旋转（度，走 UVTransformationParams.rotation）。
# 如果某个视角贴图上下颠倒，把该槽位设成 180 即可，不用动 3D 旋转。
MULTIVIEW_SLOT_UV_ROT = {}


# 是否补偿"截图裁边不对称 / 裁主体"造成的图像中心偏移。
# 量通常只有几个像素，默认关闭；若整体有系统性偏移可打开。
PROJECTOR_APPLY_CENTER_OFFSET = False


# 上面那个偏移写进 Projection3DParams.offset 时用的坐标系：
#   "local" = gizmo 局部空间（先平移后旋转）
#   "world" = 世界空间
# Painter 的 gizmo offset 含义不明确，默认 local；对不上就改 world。
PROJECTOR_OFFSET_SPACE = "local"


UV_EXPORT_PRESET_NAME = "2D View"


LOG_DEBUG = 10


LOG_INFO = 20


LOG_WARN = 30


LOG_ERROR = 40


DEFAULT_LOG_LEVEL = LOG_INFO


ENABLE_HTTP_DEBUG_BODY = False
