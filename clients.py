# -*- coding: utf-8 -*-
"""clients module - split from AI_View_To_Paint.py (auto-generated)."""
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
    DEFAULT_IMAGE_SIZE, DEFAULT_POLL_INTERVAL, DEFAULT_POLL_TIMEOUT, PROVIDER_GRSAI, RESULT_PATH, SUBMIT_PATH,
    MODEL_QUALITY_OPTIONS, normalize_quality_for_model,
    GPT_IMAGE_MODELS, GPT_IMAGE_HIRES_MODELS,
    is_gpt_image_model as cfg_is_gpt_image_model,
    is_gpt_image_hires_model as cfg_is_gpt_image_hires_model,
    GPT_IMAGE_BASE_1K, GPT_IMAGE_HIRES_1K, GPT_IMAGE_HIRES_2K, GPT_IMAGE_HIRES_4K,
    GPT_IMAGE_PIXEL_ALIGN, GPT_IMAGE_PIXEL_MAX_RATIO, GPT_IMAGE_PIXEL_MAX_SIDE,
    GPT_IMAGE_PIXEL_MAX_TOTAL, GPT_IMAGE_PIXEL_MIN_TOTAL,
)
from ai_view_to_paint.http_utils import http_get_bytes, http_get_json, http_post_json, http_post_multipart
from ai_view_to_paint.log_utils import log_debug, log_info, short_json, short_text
from ai_view_to_paint.utils import merge_plugin_settings, parse_sse_data_json_lines, read_binary

class NanoBananaClient(object):
    def __init__(
        self,
        api_base,
        api_key,
        submit_path=SUBMIT_PATH,
        result_path=RESULT_PATH,
        poll_interval=DEFAULT_POLL_INTERVAL,
        poll_timeout=DEFAULT_POLL_TIMEOUT,
        use_data_url_prefix=False,
        auth_mode="bearer",
    ):
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.submit_path = submit_path
        self.result_path = result_path
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.use_data_url_prefix = use_data_url_prefix
        self.auth_mode = auth_mode
        self._stream_result_cache = {}

    def _headers(self):
        headers = {
            "Content-Type": "application/json"
        }

        api_key = (self.api_key or "").strip()
        if api_key:
            auth_mode = (self.auth_mode or "bearer").strip().lower()
            if auth_mode == "raw":
                headers["Authorization"] = api_key
            else:
                headers["Authorization"] = "Bearer {}".format(api_key)

        return headers

    # 当前支持的 gpt-image 系列模型（gpt-image-2 / gpt-image-2-vip 已被上游下线）
    # 分组定义在 config，这里只做引用，避免同一份模型清单在多处各写一遍
    GPT_IMAGE_MODELS = GPT_IMAGE_MODELS

    # 支持 1K/2K/4K 像素值、不支持 "16:9" 这类比例的模型
    GPT_IMAGE_HIRES_MODELS = GPT_IMAGE_HIRES_MODELS

    def is_gpt_image_model(self, model):
        return cfg_is_gpt_image_model(model)

    def is_gpt_image_hires_model(self, model):
        """gpt-image-x-flare / gpt-image-x-sunburst：只接受 1-4K 像素值，不接受比例"""
        return cfg_is_gpt_image_hires_model(model)

    # 按官方文档的质量白名单（nano-banana 系列不在表内 -> 不支持）
    MODEL_QUALITY_OPTIONS = MODEL_QUALITY_OPTIONS

    def resolve_quality(self, quality, model):
        """把质量值校正到当前模型支持的范围；模型不支持时返回 None（不下发该字段）。"""
        return normalize_quality_for_model(model, quality)

    def get_submit_path_by_model(self, model):
        return self.submit_path

    def clamp_gpt_image_pixels(self, value):
        """按文档约束兜底校正像素值：
        最大边 <= 3840px、两条边均为 16 的倍数、长短边比 <= 3:1、总像素 655360 ~ 8294400。
        只用于支持 1-4K 像素值的模型（gpt-image-x-flare / gpt-image-x-sunburst）。
        """
        text = str(value or "").strip().lower().replace("*", "x").replace("\u00d7", "x")
        if "x" not in text:
            return "1024x1024"

        w_text, h_text = text.split("x", 1)
        try:
            w = int(float(w_text.strip()))
            h = int(float(h_text.strip()))
        except Exception:
            return "1024x1024"

        if w <= 0 or h <= 0:
            return "1024x1024"

        # 最大边长 <= 3840
        overflow = max(w, h) / float(GPT_IMAGE_PIXEL_MAX_SIDE)
        if overflow > 1.0:
            w = int(w / overflow)
            h = int(h / overflow)

        # 长短边比 <= 3:1
        long_side = max(w, h)
        short_side = min(w, h)
        if short_side > 0 and long_side / float(short_side) > GPT_IMAGE_PIXEL_MAX_RATIO:
            capped = int(short_side * GPT_IMAGE_PIXEL_MAX_RATIO)
            if long_side == w:
                w = capped
            else:
                h = capped

        # 总像素下限 655360（等比放大）
        total = w * h
        if total < GPT_IMAGE_PIXEL_MIN_TOTAL:
            scale = (GPT_IMAGE_PIXEL_MIN_TOTAL / float(total)) ** 0.5
            w = int(w * scale)
            h = int(h * scale)

        # 总像素上限 8294400（等比缩小）
        total = w * h
        if total > GPT_IMAGE_PIXEL_MAX_TOTAL:
            scale = (GPT_IMAGE_PIXEL_MAX_TOTAL / float(total)) ** 0.5
            w = int(w * scale)
            h = int(h * scale)

        # 两条边对齐到 16 的倍数
        w = max(GPT_IMAGE_PIXEL_ALIGN, int(round(w / float(GPT_IMAGE_PIXEL_ALIGN))) * GPT_IMAGE_PIXEL_ALIGN)
        h = max(GPT_IMAGE_PIXEL_ALIGN, int(round(h / float(GPT_IMAGE_PIXEL_ALIGN))) * GPT_IMAGE_PIXEL_ALIGN)

        # 对齐后仍越界（缩放到上限附近时四舍五入导致）就逐档回落
        for _ in range(512):
            if max(w, h) <= GPT_IMAGE_PIXEL_MAX_SIDE and w * h <= GPT_IMAGE_PIXEL_MAX_TOTAL:
                break
            if w >= h:
                w = max(GPT_IMAGE_PIXEL_ALIGN, w - GPT_IMAGE_PIXEL_ALIGN)
            else:
                h = max(GPT_IMAGE_PIXEL_ALIGN, h - GPT_IMAGE_PIXEL_ALIGN)

        return "{}x{}".format(w, h)

    def normalize_gpt_image_aspect_ratio_pixels(self, aspect_ratio, image_size="1K", model="gpt-image-2.6"):
        ratio = str(aspect_ratio or "").strip().lower()
        size = str(image_size or "").strip().upper()
        model = str(model or "").strip().lower()

        if not ratio or ratio == "auto":
            ratio = "1:1"

        if self.is_gpt_image_hires_model(model):
            if size == "4K":
                pixels = GPT_IMAGE_HIRES_4K.get(ratio) or GPT_IMAGE_HIRES_4K["1:1"]
            elif size == "2K":
                pixels = GPT_IMAGE_HIRES_2K.get(ratio) or GPT_IMAGE_HIRES_2K["1:1"]
            else:
                pixels = GPT_IMAGE_HIRES_1K.get(ratio) or GPT_IMAGE_HIRES_1K["1:1"]
            return self.clamp_gpt_image_pixels(pixels)

        # gpt-image-2.6：只支持 1K
        return GPT_IMAGE_BASE_1K.get(ratio) or GPT_IMAGE_BASE_1K["1:1"]

    def normalize_aspect_ratio_for_gpt_image(self, aspect_ratio):
        text = str(aspect_ratio or "").strip().lower()
        allowed = {
            "auto", "1:1", "3:2", "2:3", "16:9", "9:16",
            "5:4", "4:5", "4:3", "3:4", "21:9", "9:21",
            "1:3", "3:1", "2:1", "1:2"
        }
        if text in allowed:
            return text
        return "auto"

    def prepare_upload_image_bytes_and_mime(self, image_path, max_side=1536):
        try:
            image = QtGui.QImage(image_path)
            if image.isNull():
                ext = os.path.splitext(image_path)[1].lower()
                mime = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".bmp": "image/bmp",
                }.get(ext, "application/octet-stream")
                return read_binary(image_path), mime

            src_w = image.width()
            src_h = image.height()
            if src_w <= 0 or src_h <= 0:
                return read_binary(image_path), "application/octet-stream"

            max_side = max(256, int(max_side))

            if max(src_w, src_h) <= max_side:
                ext = os.path.splitext(image_path)[1].lower()
                mime = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".bmp": "image/bmp",
                }.get(ext, "image/png")
                return read_binary(image_path), mime

            scaled = image.scaled(
                QtCore.QSize(max_side, max_side),
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation
            )

            has_alpha = scaled.hasAlphaChannel()

            byte_array = QtCore.QByteArray()
            buffer = QtCore.QBuffer(byte_array)
            buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)

            if has_alpha:
                ok = scaled.save(buffer, "PNG")
                mime = "image/png"
            else:
                ok = scaled.save(buffer, "JPG", quality=92)
                mime = "image/jpeg"

            buffer.close()

            if ok and not byte_array.isEmpty():
                return bytes(byte_array), mime

        except Exception:
            pass

        ext = os.path.splitext(image_path)[1].lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".bmp": "image/bmp",
        }.get(ext, "application/octet-stream")
        return read_binary(image_path), mime

    def get_upload_max_side(self, image_path=None):
        return 1536

    def image_file_to_base64(self, image_path, force_data_url_prefix=None):
        max_side = self.get_upload_max_side(image_path)
        data, mime = self.prepare_upload_image_bytes_and_mime(image_path, max_side=max_side)
        b64 = base64.b64encode(data).decode("utf-8")

        log_debug("API", "GRSAI encode image={} mime={} bytes={} max_side={}".format(
            os.path.basename(str(image_path or "")),
            mime,
            len(data),
            max_side
        ))

        if force_data_url_prefix is None:
            use_prefix = self.use_data_url_prefix
        else:
            use_prefix = bool(force_data_url_prefix)

        if use_prefix:
            return "data:{};base64,{}".format(mime, b64)

        return b64

    def submit_task_common(self, prompt, model, aspect_ratio, image_size, urls=None, shut_progress=True,
                           cancel_cb=None, quality=None):
        if cancel_cb and cancel_cb():
            raise RuntimeError("已取消")

        model = str(model or "").strip()
        url = self.api_base + self.submit_path

        images = list(urls or [])

        # quality 只有部分 gpt-image 模型支持，不支持时不下发（避免上游直接报错）
        resolved_quality = self.resolve_quality(quality, model)

        if self.is_gpt_image_model(model):
            payload = {
                "model": model,
                "prompt": prompt,
                "images": images,
                "aspectRatio": self.normalize_gpt_image_aspect_ratio_pixels(
                    aspect_ratio=aspect_ratio,
                    image_size=image_size,
                    model=model
                ),
                "replyType": "async"
            }
        else:
            payload = {
                "model": model,
                "prompt": prompt,
                "images": images,
                "aspectRatio": str(aspect_ratio or "auto").strip() or "auto",
                "imageSize": str(image_size or DEFAULT_IMAGE_SIZE).strip().upper(),
                "replyType": "async"
            }

        if resolved_quality:
            payload["quality"] = resolved_quality

        log_info("API", "提交任务: provider=grsai model={} images={}".format(model, len(images)))
        log_debug("API", "GRSAI submit url={} payload={}".format(
            url,
            short_json(payload, 500)
        ))

        _, text, data = http_post_json(
            url=url,
            headers=self._headers(),
            payload=payload,
            timeout=max(120, int(self.poll_timeout))
        )

        if cancel_cb and cancel_cb():
            raise RuntimeError("已取消")

        if isinstance(data, dict):
            status = str(data.get("status", "") or "").strip().lower()

            if status in ("failed", "violation"):
                raise RuntimeError("提交失败: {}".format(json.dumps(data, ensure_ascii=False)))

            task_id = str(data.get("id", "") or "").strip()
            if not task_id:
                raise RuntimeError("提交成功但缺少 id: {}".format(text))

            if status == "succeeded":
                results = data.get("results", []) or []
                if results:
                    image_url = str((results[0] or {}).get("url", "") or "").strip()
                    if image_url:
                        self._stream_result_cache[task_id] = image_url

            log_debug("API", "GRSAI 提交成功: task_id={} status={}".format(task_id, status))
            return task_id

        events = parse_sse_data_json_lines(text)
        if events:
            first = events[0] or {}
            last = events[-1] or {}

            task_id = str(first.get("id") or last.get("id") or "").strip()
            if not task_id:
                raise RuntimeError("提交返回 stream，但缺少 id: {}".format(short_text(text, 1000)))

            status = str(last.get("status", "") or "").strip().lower()

            if status in ("failed", "violation"):
                error = last.get("error", "")
                failure_reason = last.get("failure_reason", "")
                raise RuntimeError(
                    "提交失败: status={}, failure_reason={}, error={}, raw={}".format(
                        status,
                        failure_reason,
                        error,
                        json.dumps(last, ensure_ascii=False)
                    )
                )

            if status == "succeeded":
                results = last.get("results", []) or []
                if results:
                    image_url = str((results[0] or {}).get("url", "") or "").strip()
                    if image_url:
                        self._stream_result_cache[task_id] = image_url
                        log_debug("API", "GRSAI stream 已完成，缓存结果 url: task_id={}".format(task_id))

            log_debug("API", "GRSAI stream 提交成功: task_id={} status={}".format(task_id, status))
            return task_id

        raise RuntimeError("提交接口返回不是 JSON，也不是可解析的 stream: {}".format(short_text(text, 1200)))

    def submit_task_multi(self, image_paths, prompt, model, aspect_ratio, image_size, shut_progress=True,
                          cancel_cb=None, quality=None):
        urls = []

        force_data_url = self.is_gpt_image_model(model)

        for image_path in (image_paths or []):
            if cancel_cb and cancel_cb():
                raise RuntimeError("已取消")
            urls.append(self.image_file_to_base64(
                image_path,
                force_data_url_prefix=force_data_url
            ))

        return self.submit_task_common(
            prompt=prompt,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            urls=urls if urls else None,
            shut_progress=shut_progress,
            cancel_cb=cancel_cb,
            quality=quality
        )

    def generate_from_images(self, image_paths, prompt, model, aspect_ratio, image_size, shut_progress=True,
                             progress_cb=None, cancel_cb=None, quality=None):
        if not self.api_key:
            raise RuntimeError("API Key 为空")

        task_id = self.submit_task_multi(
            image_paths=image_paths,
            prompt=prompt,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            shut_progress=shut_progress,
            cancel_cb=cancel_cb,
            quality=quality
        )

        if progress_cb:
            progress_cb("任务已提交，ID={}".format(task_id))

        image_url = self.poll_result_url(task_id, progress_cb=progress_cb, cancel_cb=cancel_cb)

        if progress_cb:
            progress_cb("结果已完成，正在下载图片...")

        return self.download_image(image_url, cancel_cb=cancel_cb)

    def submit_task(self, image_path, prompt, model, aspect_ratio, image_size, shut_progress=True, cancel_cb=None,
                    quality=None):
        image_b64 = self.image_file_to_base64(
            image_path,
            force_data_url_prefix=self.is_gpt_image_model(model)
        )

        return self.submit_task_common(
            prompt=prompt,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            urls=[image_b64],
            shut_progress=shut_progress,
            cancel_cb=cancel_cb,
            quality=quality
        )

    def query_result(self, task_id, cancel_cb=None):
        if cancel_cb and cancel_cb():
            raise RuntimeError("已取消")

        from urllib.parse import urlencode

        query = urlencode({
            "id": task_id
        })

        url = self.api_base + self.result_path + "?" + query

        log_debug("API", "GRSAI query_result task_id={}".format(task_id))

        _, text, data = http_get_json(
            url=url,
            headers=self._headers(),
            timeout=20
        )

        if cancel_cb and cancel_cb():
            raise RuntimeError("已取消")

        if not isinstance(data, dict):
            raise RuntimeError("结果接口返回不是 JSON: {}".format(text))

        return data

    def poll_result_url(self, task_id, progress_cb=None, cancel_cb=None):
        cached_url = None
        try:
            cached_url = self._stream_result_cache.pop(task_id, None)
        except Exception:
            cached_url = None

        if cached_url:
            if progress_cb:
                progress_cb("任务已通过 stream 完成")
            return cached_url

        start_time = time.time()

        last_resp = None
        transient_error_count = 0
        max_transient_errors = 8

        while True:
            if cancel_cb and cancel_cb():
                raise RuntimeError("已取消")

            elapsed = time.time() - start_time
            if elapsed > self.poll_timeout:
                raise TimeoutError(
                    "轮询超时 {} 秒，最后响应: {}".format(
                        self.poll_timeout,
                        json.dumps(last_resp, ensure_ascii=False) if last_resp else "None"
                    )
                )

            try:
                data = self.query_result(task_id, cancel_cb=cancel_cb)
                last_resp = data
                transient_error_count = 0
            except Exception as e:
                transient_error_count += 1
                msg = str(e)

                is_transient = (
                        "UNEXPECTED_EOF_WHILE_READING" in msg or
                        "SSLEOFError" in msg or
                        "URLError" in msg or
                        "timed out" in msg.lower() or
                        "timeout" in msg.lower() or
                        "connection reset" in msg.lower()
                )

                if not is_transient or transient_error_count > max_transient_errors:
                    raise RuntimeError("查询结果失败（已重试{}次）: {}".format(transient_error_count - 1, e))

                if progress_cb:
                    progress_cb("结果轮询网络波动，正在重试({}/{})...".format(
                        transient_error_count, max_transient_errors
                    ))

                wait_left = min(2.0, self.poll_interval)
                while wait_left > 0:
                    if cancel_cb and cancel_cb():
                        raise RuntimeError("已取消")
                    step = min(0.2, wait_left)
                    time.sleep(step)
                    wait_left -= step
                continue

            status = str(data.get("status", "") or "").strip().lower()
            progress = data.get("progress", 0)

            if progress_cb:
                progress_cb("任务中... status={} progress={}%".format(status or "unknown", progress))

            if status == "succeeded":
                results = data.get("results", [])
                if not results:
                    raise RuntimeError("任务成功，但 results 为空: {}".format(
                        json.dumps(data, ensure_ascii=False)
                    ))

                first = results[0] or {}
                image_url = str(first.get("url", "") or "").strip()
                if not image_url:
                    raise RuntimeError("任务成功，但 results[0].url 为空: {}".format(
                        json.dumps(data, ensure_ascii=False)
                    ))

                return image_url

            if status in ("failed", "violation"):
                error = data.get("error", "")
                raise RuntimeError(
                    "生成失败: status={}, error={}, raw={}".format(
                        status,
                        error,
                        json.dumps(data, ensure_ascii=False)
                    )
                )

            wait_left = self.poll_interval
            while wait_left > 0:
                if cancel_cb and cancel_cb():
                    raise RuntimeError("已取消")
                step = min(0.2, wait_left)
                time.sleep(step)
                wait_left -= step

    def download_image(self, image_url, cancel_cb=None):
        if cancel_cb and cancel_cb():
            raise RuntimeError("已取消")
        return http_get_bytes(image_url, timeout=30)

    def generate_from_prompt(self, prompt, model, aspect_ratio, image_size, shut_progress=True, progress_cb=None,
                             cancel_cb=None, quality=None):
        if not self.api_key:
            raise RuntimeError("API Key 为空")

        task_id = self.submit_task_common(
            prompt=prompt,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            urls=None,
            shut_progress=shut_progress,
            cancel_cb=cancel_cb,
            quality=quality
        )

        if progress_cb:
            progress_cb("任务已提交，ID={}".format(task_id))

        image_url = self.poll_result_url(task_id, progress_cb=progress_cb, cancel_cb=cancel_cb)

        if progress_cb:
            progress_cb("结果已完成，正在下载图片...")

        return self.download_image(image_url, cancel_cb=cancel_cb)

    def generate_from_image(self, image_path, prompt, model, aspect_ratio, image_size, shut_progress=True, progress_cb=None, cancel_cb=None, quality=None):
        if not self.api_key:
            raise RuntimeError("API Key 为空")

        task_id = self.submit_task(
            image_path=image_path,
            prompt=prompt,
            model=model,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            shut_progress=shut_progress,
            cancel_cb=cancel_cb,
            quality=quality
        )

        if progress_cb:
            progress_cb("任务已提交，ID={}".format(task_id))

        image_url = self.poll_result_url(task_id, progress_cb=progress_cb, cancel_cb=cancel_cb)

        if progress_cb:
            progress_cb("结果已完成，正在下载图片...")

        return self.download_image(image_url, cancel_cb=cancel_cb)


def build_image_client(settings_data):
    s = merge_plugin_settings(settings_data)
    provider = s.get("provider", PROVIDER_GRSAI)

    if provider == PROVIDER_GRSAI:
        return NanoBananaClient(
            api_base=s["api_base"],
            api_key=s["api_key"],
            submit_path=s["submit_path"],
            result_path=s["result_path"],
            poll_interval=s["poll_interval"],
            poll_timeout=s["poll_timeout"],
            use_data_url_prefix=s["use_data_url_prefix"],
            auth_mode=s["auth_mode"],
        )

    raise RuntimeError("不支持的平台类型: {}".format(provider))
