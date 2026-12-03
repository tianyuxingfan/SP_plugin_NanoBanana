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


DEFAULT_MODEL = "nano-banana-2.1"


DEFAULT_ASPECT_RATIO = "auto"


DEFAULT_IMAGE_SIZE = "2K"


# ---------------------------------------------------------------------------
# 图片质量（quality）—— 仅 gpt-image 系列支持，按官方文档整理
# https://qmy27nhsd9.apifox.cn/452409160e0
#   可选值: auto / low / medium / high / xhigh / max
#   按模型支持情况：
#     gpt-image-2 / gpt-image-2.6 : auto
#     gpt-image-2-vip             : auto / low / medium / high
#     gpt-image-2.6-flare         : auto / low / medium / high
#     gpt-image-2.6-sunburst      : auto / low / medium / high
#   nano-banana 系列不支持该参数（不在表内即不传）
# ---------------------------------------------------------------------------
DEFAULT_QUALITY = "auto"


ALLOWED_QUALITIES = [
    "auto",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
]


MODEL_QUALITY_OPTIONS = {
    "gpt-image-2": ["auto"],
    "gpt-image-2-vip": ["auto", "low", "medium", "high"],
    "gpt-image-2.6": ["auto"],
    "gpt-image-2.6-flare": ["auto", "low", "medium", "high"],
    "gpt-image-2.6-sunburst": ["auto", "low", "medium", "high"],
}


def normalize_quality_for_model(model, quality):
    """返回该模型可用的质量值；模型完全不支持 quality 时返回 None（调用方不要下发该字段）。

    当前值不在该模型支持列表里时，回落到列表的中间档。
    """
    model_key = str(model or "").strip().lower()
    options = MODEL_QUALITY_OPTIONS.get(model_key)
    if not options:
        return None

    text = str(quality or "").strip().lower()
    if text in options:
        return text

    return options[len(options) // 2]


def quality_options_for_model(model):
    """返回该模型支持的质量列表；不支持则返回空列表。"""
    return list(MODEL_QUALITY_OPTIONS.get(str(model or "").strip().lower(), []))


ALLOWED_MODELS = [
    "nano-banana-2.1",
    "nano-banana-pro",
    "gpt-image-2.6",
    "gpt-image-2.6-flare",
    "gpt-image-2.6-sunburst",
]


# ---------------------------------------------------------------------------
# 模型能力分组（唯一的硬编码来源，clients / panel 都从这里取，避免多处列表不一致）
# ---------------------------------------------------------------------------

# gpt-image 系列：走「像素值」而不是「比例 + imageSize」的参数形态
GPT_IMAGE_MODELS = (
    "gpt-image-2.6",
    "gpt-image-2.6-flare",
    "gpt-image-2.6-sunburst",
)

# 支持 1K / 2K / 4K 像素值、但不接受 "16:9" 这类比例写法
GPT_IMAGE_HIRES_MODELS = (
    "gpt-image-2.6-flare",
    "gpt-image-2.6-sunburst",
)

# 只支持 1K 像素值（可以填比例，由插件换算成 1K 像素值）
GPT_IMAGE_1K_MODELS = (
    "gpt-image-2.6",
)


def _normalize_model_key(model):
    return str(model or "").strip().lower()


def is_gpt_image_model(model):
    return _normalize_model_key(model) in GPT_IMAGE_MODELS


def is_gpt_image_hires_model(model):
    """gpt-image-x-flare / gpt-image-x-sunburst：只接受 1-4K 像素值，不接受比例"""
    return _normalize_model_key(model) in GPT_IMAGE_HIRES_MODELS


def is_gpt_image_1k_model(model):
    """gpt-image-2.6：只支持 1K 像素值（也可直接填比例）"""
    return _normalize_model_key(model) in GPT_IMAGE_1K_MODELS


# 上游下线 / 升级后的迁移映射（老设置、历史记录自动换成新模型名）
MODEL_RENAMES = {
    # gpt-image-2.5 系列整体下线，由 2.6 系列顶替
    "gpt-image-2.5": "gpt-image-2.6",
    "gpt-image-2.5-flare": "gpt-image-2.6-flare",
    "gpt-image-2.5-sunburst": "gpt-image-2.6-sunburst",
    # 更早下线的 gpt-image-2 / gpt-image-2-vip 直接指向最终型号
    "gpt-image-2": "gpt-image-2.6",
    "gpt-image-2-vip": "gpt-image-2.6-flare",
    # 官方升级：nano-banana-2 -> nano-banana-2.1（接口不变），老设置自动迁移
    "nano-banana-2": "nano-banana-2.1",
}


def migrate_model_name(model):
    """按 MODEL_RENAMES 迁移模型名；支持链式映射（A->B->C），最多追 8 跳。"""
    text = str(model or "").strip()
    if not text:
        return text

    for _ in range(8):
        renamed = MODEL_RENAMES.get(text.lower())
        if not renamed or renamed.lower() == text.lower():
            break
        text = renamed

    return text


# ---------------------------------------------------------------------------
# 代理模式
#   system：跟随系统（读取环境变量 / Windows 注册表代理）—— 默认
#   none  ：直连，完全不使用任何代理
#   custom：使用插件设置里填写的代理地址
# 注意：Windows 的「自动检测代理 / PAC 脚本」urllib 读不到，这类用户必须选 custom 手动填
# ---------------------------------------------------------------------------
PROXY_MODE_SYSTEM = "system"
PROXY_MODE_NONE = "none"
PROXY_MODE_CUSTOM = "custom"
PROXY_MODES = (PROXY_MODE_SYSTEM, PROXY_MODE_NONE, PROXY_MODE_CUSTOM)


# ---------------------------------------------------------------------------
# gpt-image 系列 aspectRatio 像素表（按 https://qmy27nhsd9.apifox.cn/452409160e0 整理）
# ---------------------------------------------------------------------------

# gpt-image-2.6：只支持 1K 像素值（对齐文档中 gpt-image-2 的 1K 参考表）
GPT_IMAGE_BASE_1K = {
    "1:1": "1024x1024",
    "16:9": "1672x941",
    "9:16": "941x1672",
    "4:3": "1443x1090",
    "3:4": "1090x1443",
    "3:2": "1536x1024",
    "2:3": "1024x1536",
    "5:4": "1408x1120",
    "4:5": "1120x1408",
    "21:9": "1920x832",
    "9:21": "832x1920",
    "2:1": "1792x896",
    "1:2": "896x1792",
    # 文档 gpt-image-2 参考表未列 1:3 / 3:1，取同时满足像素约束的值兜底
    "1:3": "688x2048",
    "3:1": "2048x688",
}

# gpt-image-2.6-flare / gpt-image-2.6-sunburst：支持 1K / 2K / 4K 像素值，不支持比例
GPT_IMAGE_HIRES_1K = {
    "1:1": "1024x1024",
    "16:9": "1280x720",
    "9:16": "720x1280",
    "4:3": "1152x864",
    "3:4": "864x1152",
    "3:2": "1536x1024",
    "2:3": "1024x1536",
    "5:4": "1120x896",
    "4:5": "896x1120",
    "21:9": "1456x624",
    "9:21": "624x1456",
    "1:3": "688x2048",
    "3:1": "2048x688",
    "2:1": "1536x768",
    "1:2": "768x1536",
}

GPT_IMAGE_HIRES_2K = {
    "1:1": "2048x2048",
    "16:9": "2048x1152",
    "9:16": "1152x2048",
    "4:3": "2304x1728",
    "3:4": "1728x2304",
    "3:2": "2048x1360",
    "2:3": "1360x2048",
    "5:4": "2240x1792",
    "4:5": "1792x2240",
    "21:9": "2912x1248",
    "9:21": "1248x2912",
    # 文档 2K 档未列 1:3 / 3:1，沿用 1K 档
    "1:3": "688x2048",
    "3:1": "2048x688",
    "2:1": "3072x1536",
    "1:2": "1536x3072",
}

GPT_IMAGE_HIRES_4K = {
    "1:1": "2880x2880",
    "16:9": "3840x2160",
    "9:16": "2160x3840",
    "4:3": "3264x2448",
    "3:4": "2448x3264",
    "3:2": "3504x2336",
    "2:3": "2336x3504",
    "5:4": "3200x2560",
    "4:5": "2560x3200",
    "21:9": "3840x1648",
    "9:21": "1648x3840",
    "1:3": "1280x3840",
    "3:1": "3840x1280",
    "2:1": "3840x1920",
    "1:2": "1920x3840",
}

# 自定义像素值约束（文档标注仅限 vip 类模型，但统一兜底校验更安全）
GPT_IMAGE_PIXEL_MAX_SIDE = 3840
GPT_IMAGE_PIXEL_MAX_RATIO = 3.0
GPT_IMAGE_PIXEL_MIN_TOTAL = 655360
GPT_IMAGE_PIXEL_MAX_TOTAL = 8294400
GPT_IMAGE_PIXEL_ALIGN = 16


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


# ---------------------------------------------------------------------------
# 提示词 AI：切换模式 / 参考图数量变化时，用同一供应商的文本模型重写提示词
#   接口走 OpenAI 兼容的 /v1/chat/completions（该接口支持全部文本模型）
#   文档：https://qmy27nhsd9.apifox.cn/452418916e0
#   api_base / api_key 直接复用图片接口的设置，这里只额外提供模型名和路径
# ---------------------------------------------------------------------------
PROMPT_CHAT_PATH = "/v1/chat/completions"


DEFAULT_PROMPT_MODEL = "gpt-6.2-sol"


# 仅用于界面占位提示，用户可随意填写别的模型名（例如 gpt-6.1-terra）
PROMPT_MODEL_SUGGESTIONS = (
    "gpt-6.2-sol",
    "gpt-6.1-terra",
)


DEFAULT_PROMPT_AI_ENABLED = True


DEFAULT_PROMPT_AI_TIMEOUT = 60


# 写提示词时一并传给文本模型的图片上限（当前截图 + 参考图）。
# 太多会拖慢请求，也更容易被上游拒掉；4 张足够看清主体材质。
PROMPT_AI_MAX_IMAGES = 4


# 传给文本模型的图片会先缩到最长边这么多，再按 JPEG 编码上传
PROMPT_AI_IMAGE_MAX_SIDE = 1024


PROMPT_AI_IMAGE_JPEG_QUALITY = 85


# 系统提示词：约束模型只产出可直接投喂给图像模型的提示词正文
PROMPT_AI_SYSTEM_PROMPT = """你是 Substance 3D Painter 贴图工作流里的提示词工程师。

你的产出会被原样交给下游的图像生成模型（nano-banana / gpt-image 系列），和图片一起提交。所以它必须写清楚三件事：输入了哪些图、每张图各是什么角色、以及必须遵守哪些硬性约束。

写的时候遵守这些规则：
1. 只用简体中文纯文本。不要 Markdown 标题、不要代码块、不要「以下是提示词」这类开场白、不要解释你的思路。
2. 结构固定：先用一到两句说明输入图构成与本次任务目标，再用「要求：」引出 3 到 6 条编号约束。
3. 必须明确写出：保持主体结构、轮廓、视角、构图不变，不改变比例，不新增也不删减结构（UV 模式按该模式自己的规则写）。
4. 描述材质和风格要用可执行的词：材质类别、颜色、粗糙度与金属度、磨损与污渍、边缘处理、光照、细节密度。不要写「高质量」「精美」「好看」这种空话。
5. 末尾不要输出「材质指定：」或任何留给用户填写的空字段，那部分由插件自己追加。
6. 正文控制在 120 到 350 字之间。
7. 只输出提示词正文本身。

关于附带的图片（如果消息里带了图）：
- 先看清图里真实的材质、颜色、表面处理和结构，再动笔。材质名称要和图对得上，别写图里明显没有的东西（图里是布料就别写金属反光）。
- 图只用来判断材质与风格，不要把画面里的背景、地面、环境光效写进贴图要求里。
- 如果有参考图，说明「以参考图的材质与风格为准」，让人知道风格来源在哪。"""


DEFAULT_SETTINGS = {
    "provider": PROVIDER_GRSAI,
    "api_base": API_BASE,
    "api_key": "",
    "auth_mode": "bearer",
    "submit_path": SUBMIT_PATH,
    "result_path": RESULT_PATH,
    "default_model": DEFAULT_MODEL,
    "default_image_size": DEFAULT_IMAGE_SIZE,
    "default_quality": DEFAULT_QUALITY,
    "poll_interval": DEFAULT_POLL_INTERVAL,
    "poll_timeout": DEFAULT_POLL_TIMEOUT,
    "max_concurrent_tasks": DEFAULT_MAX_CONCURRENT_TASKS,
    "use_data_url_prefix": False,
    "output_dir": DEFAULT_OUTPUT_DIR,
    # 代理模式：system=跟随系统(默认) / none=直连不使用代理 / custom=使用下面填的地址
    "proxy_mode": PROXY_MODE_SYSTEM,
    "proxy_url": "",

    # 四视角拼图（UV贴图生成的参考图）的裁切方式，见 MULTIVIEW_ATLAS_CROP_MODE
    # （常量定义在文件下方，这里先写字面量，最终值由 merge_plugin_settings 校验归一）
    "atlas_crop_mode": "safe",

    # 提示词 AI（和图片接口共用 api_base / api_key）
    "prompt_ai_enabled": DEFAULT_PROMPT_AI_ENABLED,
    "prompt_model": DEFAULT_PROMPT_MODEL,
    "prompt_chat_path": PROMPT_CHAT_PATH,
    "prompt_ai_timeout": DEFAULT_PROMPT_AI_TIMEOUT,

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


# 多视角映射只用 4 视角（前/后/左/右），面板上不再提供 6 视角切换
MULTIVIEW_SET_4 = [
    ("front", "正视图"),
    ("back", "后视图"),
    ("left", "左视图"),
    ("right", "右视图"),
]


# 6 视角预设（含顶/底）目前界面不暴露，保留备用：把 current_multiview_defs() 改成
# 这里即可恢复。已有的 6 视角历史记录仍然能正常生成，不受影响。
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


# ---------------------------------------------------------------------------
# 多视角拼图（UV贴图生成用的四视角参考图）里，每个视角怎么裁掉主体以外的空白
#   "safe"    = 只裁"确定是背景"的外圈留白，主体保证不被裁（默认，推荐）
#   "subject" = 旧行为：紧贴主体包围盒裁切（深色主体可能被当成背景裁掉一部分）
#   "off"     = 完全不裁，保留整帧视口截图
# 这张拼图只是给 AI 当参考，宁可多留白，也不要裁到主体。
# ---------------------------------------------------------------------------
MULTIVIEW_ATLAS_CROP_MODE = "safe"


# 可选值（设置界面用它做下拉项校验）
MULTIVIEW_ATLAS_CROP_MODES = ("safe", "off", "subject")


# safe 模式下每一边最多允许裁掉的宽度比例（防止误检把主体裁掉大半）
MULTIVIEW_SUBJECT_MAX_TRIM_RATIO = 0.22


# safe 模式下裁切后面积小于原图这个比例，判定为误检，退回整帧不裁
MULTIVIEW_SUBJECT_MIN_KEEP_RATIO = 0.30


# safe 模式下在主体包围盒外额外留的空白（截图像素，会随缩放一起缩小）
MULTIVIEW_SUBJECT_SAFE_PADDING = 28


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
