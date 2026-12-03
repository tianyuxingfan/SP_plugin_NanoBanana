# -*- coding: utf-8 -*-
"""utils module - split from AI_View_To_Paint.py (auto-generated)."""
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
    ALLOWED_MODELS, ALLOWED_QUALITIES, DEFAULT_IMAGE_SIZE, DEFAULT_MAX_CONCURRENT_TASKS, DEFAULT_MODEL, DEFAULT_OUTPUT_DIR, DEFAULT_POLL_INTERVAL, DEFAULT_POLL_TIMEOUT, DEFAULT_QUALITY, DEFAULT_SETTINGS, MAX_CONCURRENT_TASKS_LIMIT, migrate_model_name,
    PROVIDER_GRSAI, PROVIDER_PRESETS, RESULT_PATH, SUBMIT_PATH,
    PROXY_MODE_CUSTOM, PROXY_MODES, PROXY_MODE_SYSTEM,
    MULTIVIEW_ATLAS_CROP_MODE, MULTIVIEW_ATLAS_CROP_MODES,
    DEFAULT_PROMPT_AI_ENABLED, DEFAULT_PROMPT_AI_TIMEOUT, DEFAULT_PROMPT_MODEL, PROMPT_CHAT_PATH,
)

def parse_sse_data_json_lines(text):
    events = []

    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue

        if not line.startswith("data:"):
            continue

        raw = line[len("data:"):].strip()
        if not raw or raw == "[DONE]":
            continue

        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                events.append(obj)
        except Exception:
            pass

    return events


def mask_secret(text, keep_left=6, keep_right=4):
    s = str(text or "")
    if not s:
        return ""
    if len(s) <= keep_left + keep_right:
        return "*" * len(s)
    return s[:keep_left] + "*" * (len(s) - keep_left - keep_right) + s[-keep_right:]


def sanitize_headers(headers):
    out = dict(headers or {})
    auth = out.get("Authorization")
    if auth:
        out["Authorization"] = mask_secret(auth, keep_left=10, keep_right=6)
    return out


def basename_list(paths, max_count=4):
    arr = []
    src = list(paths or [])
    for p in src[:max_count]:
        arr.append(os.path.basename(str(p or "")))
    extra = max(0, len(src) - len(arr))
    if extra > 0:
        arr.append("+{} more".format(extra))
    return ", ".join(arr)


def ui_path_text(path):
    path = str(path or "").strip()
    if not path:
        return ""
    return os.path.basename(path)


def ui_join_paths(paths):
    arr = []
    for p in list(paths or []):
        t = ui_path_text(p)
        if t:
            arr.append(t)
    return " | ".join(arr)


def image_paths_summary(paths):
    items = []
    for p in list(paths or []):
        w, h = get_image_size_safe(p)
        items.append("{}({}x{})".format(os.path.basename(str(p or "")), w, h))
    return ", ".join(items)


def ensure_dir(path):
    if not path:
        raise RuntimeError("输出目录不能为空")
    if not os.path.exists(path):
        os.makedirs(path)
    return path


def normalize_path_str(path):
    if not path:
        return ""
    return os.path.normcase(os.path.normpath(path))


def read_binary(path):
    with open(path, "rb") as f:
        return f.read()


def write_binary(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def normalize_api_path(path, default=""):
    text = str(path or default or "").strip()
    if not text:
        return ""
    if not text.startswith("/"):
        text = "/" + text
    return text


def _as_bool(value, default=False):
    """配置里的开关值归一。JSON 里存的是真布尔，但历史/手改配置可能是字符串。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, (int, float)):
        return bool(value)

    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y"):
        return True
    if text in ("0", "false", "no", "off", "n", ""):
        return False
    return bool(default)


def get_image_size_safe(image_path):
    try:
        if image_path and os.path.exists(image_path):
            img = QtGui.QImage(image_path)
            if not img.isNull():
                return img.width(), img.height()
    except Exception:
        pass
    return 0, 0


SETTINGS_FILENAME = "settings.json"


def plugin_settings_dir():
    # Settings file lives inside the ai_view_to_paint package folder.
    return os.path.dirname(os.path.abspath(__file__))


def plugin_settings_path():
    return os.path.join(plugin_settings_dir(), SETTINGS_FILENAME)


def legacy_plugin_settings_paths():
    # 历史版本的配置文件位置（按新旧顺序排列），仅用于自动迁移：
    # 1) 包目录内、旧命名 AI_View_To_Paint.json
    # 2) 更早版本：插件入口同级目录（包目录的上一级）
    return [
        os.path.join(plugin_settings_dir(), "AI_View_To_Paint.json"),
        os.path.join(os.path.dirname(plugin_settings_dir()), "AI_View_To_Paint.json"),
    ]


def merge_plugin_settings(data=None):
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(data, dict):
        settings.update(data)

    # RunningHub 平台已移除，旧配置里残留的键直接丢弃（下次保存时自动写回干净配置）
    for key in list(settings.keys()):
        if str(key).startswith("runninghub"):
            settings.pop(key, None)

    provider = str(settings.get("provider", PROVIDER_GRSAI) or PROVIDER_GRSAI).strip()
    if provider not in PROVIDER_PRESETS:
        provider = PROVIDER_GRSAI
    settings["provider"] = provider

    preset = PROVIDER_PRESETS.get(provider, {})

    settings["api_base"] = str(settings.get("api_base", preset.get("api_base", "")) or "").strip().rstrip("/")
    settings["api_key"] = str(settings.get("api_key", "") or "").strip()
    settings["auth_mode"] = str(settings.get("auth_mode", preset.get("auth_mode", "bearer")) or "bearer").strip().lower()

    if provider == PROVIDER_GRSAI:
        # GRSAI 的接口路径固定，强制写回，避免历史配置里残留其它平台的路径
        settings["submit_path"] = SUBMIT_PATH
        settings["result_path"] = RESULT_PATH
        settings["use_data_url_prefix"] = False
    else:
        settings["submit_path"] = normalize_api_path(
            settings.get("submit_path"),
            preset.get("submit_path", SUBMIT_PATH)
        )
        settings["result_path"] = normalize_api_path(
            settings.get("result_path"),
            preset.get("result_path", RESULT_PATH)
        )
        settings["use_data_url_prefix"] = bool(settings.get("use_data_url_prefix", False))

    default_model = migrate_model_name(settings.get("default_model", DEFAULT_MODEL) or DEFAULT_MODEL)
    default_model = str(default_model).strip()
    if default_model not in ALLOWED_MODELS:
        default_model = DEFAULT_MODEL
    settings["default_model"] = default_model

    settings["default_image_size"] = str(
        settings.get("default_image_size", DEFAULT_IMAGE_SIZE) or DEFAULT_IMAGE_SIZE
    ).strip()

    default_quality = str(
        settings.get("default_quality", DEFAULT_QUALITY) or DEFAULT_QUALITY
    ).strip().lower()
    if default_quality not in ALLOWED_QUALITIES:
        default_quality = DEFAULT_QUALITY
    settings["default_quality"] = default_quality

    settings["output_dir"] = str(
        settings.get("output_dir", DEFAULT_OUTPUT_DIR) or DEFAULT_OUTPUT_DIR
    ).strip()

    settings["proxy_url"] = str(settings.get("proxy_url", "") or "").strip()

    # 四视角拼图裁切方式：safe(只裁空白) / off(整帧不裁) / subject(紧贴主体)
    atlas_crop_mode = str(
        settings.get("atlas_crop_mode", MULTIVIEW_ATLAS_CROP_MODE) or MULTIVIEW_ATLAS_CROP_MODE
    ).strip().lower()
    if atlas_crop_mode not in MULTIVIEW_ATLAS_CROP_MODES:
        atlas_crop_mode = MULTIVIEW_ATLAS_CROP_MODE
    settings["atlas_crop_mode"] = atlas_crop_mode

    proxy_mode = str(settings.get("proxy_mode", PROXY_MODE_SYSTEM) or PROXY_MODE_SYSTEM).strip().lower()
    if proxy_mode not in PROXY_MODES:
        proxy_mode = PROXY_MODE_SYSTEM
    # 自定义模式却没填地址 -> 退回跟随系统
    if proxy_mode == PROXY_MODE_CUSTOM and not settings["proxy_url"]:
        proxy_mode = PROXY_MODE_SYSTEM
    settings["proxy_mode"] = proxy_mode

    # ---- 提示词 AI ----
    settings["prompt_ai_enabled"] = _as_bool(
        settings.get("prompt_ai_enabled", DEFAULT_PROMPT_AI_ENABLED),
        DEFAULT_PROMPT_AI_ENABLED
    )

    prompt_model = str(settings.get("prompt_model", DEFAULT_PROMPT_MODEL) or "").strip()
    settings["prompt_model"] = prompt_model or DEFAULT_PROMPT_MODEL

    settings["prompt_chat_path"] = normalize_api_path(
        settings.get("prompt_chat_path"),
        PROMPT_CHAT_PATH
    ) or PROMPT_CHAT_PATH

    try:
        prompt_timeout = int(float(settings.get("prompt_ai_timeout", DEFAULT_PROMPT_AI_TIMEOUT)))
    except Exception:
        prompt_timeout = DEFAULT_PROMPT_AI_TIMEOUT
    settings["prompt_ai_timeout"] = min(max(10, prompt_timeout), 300)

    try:
        settings["poll_interval"] = max(0.2, float(settings.get("poll_interval", DEFAULT_POLL_INTERVAL)))
    except Exception:
        settings["poll_interval"] = DEFAULT_POLL_INTERVAL

    try:
        settings["poll_timeout"] = max(10, int(float(settings.get("poll_timeout", DEFAULT_POLL_TIMEOUT))))
    except Exception:
        settings["poll_timeout"] = DEFAULT_POLL_TIMEOUT

    try:
        max_tasks = int(float(settings.get("max_concurrent_tasks", DEFAULT_MAX_CONCURRENT_TASKS)))
    except Exception:
        max_tasks = DEFAULT_MAX_CONCURRENT_TASKS
    settings["max_concurrent_tasks"] = min(max(1, max_tasks), MAX_CONCURRENT_TASKS_LIMIT)

    provider_api_keys = settings.get("provider_api_keys", {})
    if not isinstance(provider_api_keys, dict):
        provider_api_keys = {}

    normalized_provider_api_keys = {}
    for k, v in provider_api_keys.items():
        key_name = str(k or "").strip()
        if not key_name:
            continue
        normalized_provider_api_keys[key_name] = str(v or "").strip()

    settings["provider_api_keys"] = normalized_provider_api_keys

    current_provider = settings.get("provider", PROVIDER_GRSAI)
    current_api_key = str(settings.get("api_key", "") or "").strip()

    if current_api_key:
        settings["provider_api_keys"][current_provider] = current_api_key
    else:
        settings["api_key"] = settings["provider_api_keys"].get(current_provider, "")

    return settings


def load_plugin_settings():
    settings_path = plugin_settings_path()

    raw = read_json(settings_path, default=None)

    migrated_path = None
    if raw is None:
        # 当前配置不存在时，从历史位置按新旧顺序迁移
        for legacy_path in legacy_plugin_settings_paths():
            if os.path.exists(legacy_path):
                raw = read_json(legacy_path, default=None)
                if raw is not None:
                    migrated_path = legacy_path
                    break

    settings = merge_plugin_settings(raw or {})

    try:
        write_json(settings_path, settings)
        if migrated_path:
            # 迁移成功后移除旧文件，避免出现两份配置
            safe_remove(migrated_path)
    except Exception:
        pass

    return settings


def save_plugin_settings(data):
    settings = merge_plugin_settings(data)
    write_json(plugin_settings_path(), settings)
    return settings


def safe_remove(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
            return True
    except Exception:
        pass
    return False


def ssl_context():
    return ssl.create_default_context()


def unique_stamp():
    import uuid
    return "{}_{}".format(time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6])


def strip_empty_prompt_tail(text, field_label="材质指定"):
    """删除提示词末尾没有填写内容的字段行（如结尾孤立的"材质指定："）。"""
    lines = str(text or "").splitlines()

    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if last in (field_label, field_label + "：", field_label + ":"):
            lines.pop()
            continue
        break

    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# 提示词拆装
#   模板末尾的「材质指定：」之后是用户自己填的内容。
#   AI 重写提示词时只重写正文，这段用户数据必须原样保留，所以需要拆开再拼回。
# ---------------------------------------------------------------------------
PROMPT_MATERIAL_MARKER = "材质指定"


def _is_material_marker_line(line, marker=PROMPT_MATERIAL_MARKER):
    text = str(line or "").strip()
    if text in (marker, marker + "：", marker + ":"):
        return True
    return text.startswith(marker + "：") or text.startswith(marker + ":")


def split_prompt_material_tail(text, marker=PROMPT_MATERIAL_MARKER):
    """把提示词拆成 (正文, 材质说明)。

    材质说明 = 最后一个「材质指定：」之后用户填的内容；没有这一行时返回 ("", "")。
    「材质指定：xxx」写在同一行也能识别。
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")

    last_index = -1
    for i, line in enumerate(lines):
        if _is_material_marker_line(line, marker):
            last_index = i

    if last_index < 0:
        return raw.strip(), ""

    body = "\n".join(lines[:last_index]).strip()

    tail_line = lines[last_index].strip()
    if tail_line == marker or tail_line in (marker + "：", marker + ":"):
        note = "\n".join(lines[last_index + 1:]).strip()
    else:
        # 「材质指定：xxx」同一行的写法，行内剩余内容也算用户填的
        head = "\n".join(lines[:last_index]).strip()
        inline = tail_line[len(marker):].lstrip("：:").strip()
        rest = "\n".join(lines[last_index + 1:]).strip()
        body = head
        note = "\n".join([p for p in (inline, rest) if p]).strip()

    return body, note


def compose_prompt_with_material(body, material_note="", marker=PROMPT_MATERIAL_MARKER):
    """把正文和用户填的材质说明拼回完整提示词（和模板格式保持一致）。"""
    body = str(body or "").strip()
    note = str(material_note or "").strip()

    if not body:
        return "{}：{}".format(marker, note) if note else "{}：".format(marker)

    return "{}\n\n{}：{}".format(body, marker, note)


def now_str_readable():
    return time.strftime("%Y-%m-%d %H:%M:%S")
