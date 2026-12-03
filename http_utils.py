# -*- coding: utf-8 -*-
"""http_utils module - split from AI_View_To_Paint.py (auto-generated)."""
import os
import time
import json
import base64
import traceback
import ssl
import socket
import urllib.parse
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
from ai_view_to_paint import config
from ai_view_to_paint.config import PROXY_MODE_CUSTOM, PROXY_MODE_NONE, PROXY_MODE_SYSTEM, PROXY_MODES
from ai_view_to_paint.log_utils import log_debug, log_error, short_json, short_text
from ai_view_to_paint.utils import sanitize_headers, ssl_context

# 代理配置，由 set_http_proxy() 注入
#   system -> 不传 ProxyHandler，用 urllib 默认（读环境变量 / Windows 注册表）
#   none   -> 传空 ProxyHandler({})，跳过默认代理，强制直连
#   custom -> 传指定地址的 ProxyHandler
_HTTP_PROXY_MODE = PROXY_MODE_SYSTEM
_HTTP_PROXY_URL = ""


def set_http_proxy(proxy_url="", proxy_mode=PROXY_MODE_SYSTEM):
    """设置代理。

    proxy_mode:
        system(默认) 跟随系统，读取环境变量 / Windows 注册表里的代理
        none         直连，完全不使用任何代理
        custom       使用 proxy_url 指定的代理，例如 http://127.0.0.1:7890
    """
    global _HTTP_PROXY_MODE, _HTTP_PROXY_URL

    mode = str(proxy_mode or PROXY_MODE_SYSTEM).strip().lower()
    if mode not in PROXY_MODES:
        mode = PROXY_MODE_SYSTEM

    url = str(proxy_url or "").strip()

    # 选了「自定义」却没填地址，退回跟随系统，避免被误当成直连
    if mode == PROXY_MODE_CUSTOM and not url:
        mode = PROXY_MODE_SYSTEM

    _HTTP_PROXY_MODE = mode
    _HTTP_PROXY_URL = url if mode == PROXY_MODE_CUSTOM else ""
    return get_http_proxy()


def get_http_proxy():
    return {"mode": _HTTP_PROXY_MODE, "url": _HTTP_PROXY_URL}


def _build_opener():
    """构造 opener。注意 build_opener 只在没传 ProxyHandler 时才补默认 ProxyHandler
    （默认那个会读环境变量/注册表），所以「直连」必须显式传一个空的 ProxyHandler({})。"""
    if _HTTP_PROXY_MODE == PROXY_MODE_CUSTOM and _HTTP_PROXY_URL:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": _HTTP_PROXY_URL, "https": _HTTP_PROXY_URL}),
            urllib.request.HTTPSHandler(context=ssl_context()),
        )

    if _HTTP_PROXY_MODE == PROXY_MODE_NONE:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl_context()),
        )

    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl_context()),
    )


def _friendly_url_error(url, err):
    """把底层网络异常翻成看得懂的中文提示"""
    reason = getattr(err, "reason", err)

    host = ""
    try:
        host = urllib.parse.urlparse(url).netloc
    except Exception:
        host = url

    if isinstance(reason, socket.gaierror):
        return RuntimeError(
            "网络连接失败：无法解析域名 {host}（DNS 解析失败）。\n"
            "可能原因：本机 DNS 无法解析该域名、断网、或需要走代理才能访问。\n"
            "可尝试：① 在设置里把 API 地址换成全球节点 https://grsaiapi.com ；"
            "② 本机换用 223.5.5.5 / 8.8.8.8 等公共 DNS；"
            "③ 如果你上网要走代理，请在插件设置里填写代理地址。".format(host=host or "?")
        )

    if isinstance(reason, (socket.timeout, TimeoutError)):
        return RuntimeError("网络连接超时：{} 长时间无响应，稍后重试或检查网络/代理。".format(host or "?"))

    if isinstance(reason, ConnectionRefusedError):
        return RuntimeError("连接被拒绝：{} 拒绝了连接，检查代理端口是否正确。".format(host or "?"))

    if isinstance(reason, ssl.SSLError):
        return RuntimeError("SSL 握手失败：{}（{}），检查系统时间或代理证书。".format(host or "?", reason))

    reason_text = str(reason).lower()
    if "tunnel connection failed" in reason_text or "proxy" in reason_text:
        return RuntimeError(
            "代理连接失败：{}（{}）。\n"
            "请检查插件设置里的代理地址是否正确、代理软件是否正在运行；不需要代理就把代理地址清空。".format(
                host or "?", reason
            )
        )

    return RuntimeError("网络请求失败：{}".format(reason))


def http_post_json(url, headers, payload, timeout=120):
    data = json.dumps(payload).encode("utf-8")
    safe_headers = sanitize_headers(headers)

    log_debug("HTTP", "POST {} headers={}".format(url, short_json(safe_headers, 240)))
    log_debug("HTTP", "POST {} payload={}".format(url, short_json(payload, 400)))

    req = urllib.request.Request(url=url, data=data, headers=headers, method="POST")
    try:
        with _build_opener().open(req, timeout=timeout) as resp:
            status_code = resp.getcode()
            body = resp.read()
            text = body.decode("utf-8", errors="replace")

            log_debug("HTTP", "POST {} -> status={}".format(url, status_code))
            if config.ENABLE_HTTP_DEBUG_BODY:
                log_debug("HTTP", "POST {} response={}".format(url, short_text(text, 1200)))

            try:
                parsed = json.loads(text)
            except Exception:
                parsed = None
            return status_code, text, parsed

    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log_error("HTTP", "POST {} -> HTTPError {} body={}".format(
            url, e.code, short_text(body, 600)
        ))
        raise RuntimeError("HTTPError {}: {}".format(e.code, body))

    except urllib.error.URLError as e:
        log_error("HTTP", "POST {} -> URLError {}".format(url, repr(e)))
        raise _friendly_url_error(url, e)


def http_post_json_stream(url, headers, payload, on_event=None, timeout=120):
    """POST JSON，并按 SSE 逐条回调 on_event(obj_dict)。

    on_event 返回 False 表示调用方要求中断（比如用户点了停止），函数会立刻停止读取。

    返回服务端返回的原始文本：
      - 流式时是拼起来的原始 SSE 文本（调用方一般不用它）
      - 服务端无视 stream 直接回普通 JSON 时就是那段 JSON 文本
    """
    data = json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})

    log_debug("HTTP", "STREAM POST {} headers={}".format(url, short_json(sanitize_headers(req_headers), 240)))
    log_debug("HTTP", "STREAM POST {} payload={}".format(url, short_json(payload, 400)))

    req = urllib.request.Request(url=url, data=data, headers=req_headers, method="POST")

    try:
        with _build_opener().open(req, timeout=timeout) as resp:
            status_code = resp.getcode()
            content_type = ""
            try:
                content_type = str(resp.headers.get("Content-Type", "") or "").lower()
            except Exception:
                content_type = ""

            log_debug("HTTP", "STREAM POST {} -> status={} content_type={}".format(
                url, status_code, content_type
            ))

            # 不是事件流（服务端忽略了 stream），整段读回来交给调用方按普通 JSON 解析
            if "event-stream" not in content_type:
                text = resp.read().decode("utf-8", errors="replace")
                if config.ENABLE_HTTP_DEBUG_BODY:
                    log_debug("HTTP", "STREAM POST {} response={}".format(url, short_text(text, 1200)))
                return text

            lines = []
            aborted = False

            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()

                if not line:
                    continue

                lines.append(line)

                if not line.startswith("data:"):
                    continue

                body = line[len("data:"):].strip()
                if not body or body == "[DONE]" or on_event is None:
                    continue

                try:
                    obj = json.loads(body)
                except Exception:
                    continue

                if isinstance(obj, dict) and on_event(obj) is False:
                    aborted = True
                    break

            if aborted:
                log_debug("HTTP", "STREAM POST {} 已按调用方要求中断".format(url))

            return "\n".join(lines)

    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log_error("HTTP", "STREAM POST {} -> HTTPError {} body={}".format(
            url, e.code, short_text(body, 600)
        ))
        raise RuntimeError("HTTPError {}: {}".format(e.code, body))

    except urllib.error.URLError as e:
        log_error("HTTP", "STREAM POST {} -> URLError {}".format(url, repr(e)))
        raise _friendly_url_error(url, e)


def http_post_multipart(url, headers=None, fields=None, files=None, timeout=120):
    import uuid

    boundary = "----WebKitFormBoundary{}".format(uuid.uuid4().hex)
    body = bytearray()

    def add_field(name, value):
        body.extend(("--{}\r\n".format(boundary)).encode("utf-8"))
        body.extend(('Content-Disposition: form-data; name="{}"\r\n\r\n'.format(name)).encode("utf-8"))
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")

    def add_file(name, filename, content, content_type="application/octet-stream"):
        body.extend(("--{}\r\n".format(boundary)).encode("utf-8"))
        body.extend(
            ('Content-Disposition: form-data; name="{}"; filename="{}"\r\n'.format(name, filename)).encode("utf-8")
        )
        body.extend(("Content-Type: {}\r\n\r\n".format(content_type)).encode("utf-8"))
        body.extend(content)
        body.extend(b"\r\n")

    for k, v in (fields or {}).items():
        add_field(k, v)

    for f in (files or []):
        add_file(
            f["name"],
            f.get("filename", "file.bin"),
            f.get("content", b""),
            f.get("content_type", "application/octet-stream")
        )

    body.extend(("--{}--\r\n".format(boundary)).encode("utf-8"))

    req_headers = dict(headers or {})
    req_headers["Content-Type"] = "multipart/form-data; boundary={}".format(boundary)

    debug_files = []
    for f in (files or []):
        debug_files.append({
            "name": f.get("name"),
            "filename": f.get("filename"),
            "content_type": f.get("content_type"),
            "bytes": len(f.get("content", b"") or b"")
        })

    log_debug("HTTP", "MULTIPART POST {} headers={}".format(
        url, short_json(sanitize_headers(req_headers), 240)
    ))
    log_debug("HTTP", "MULTIPART POST {} files={}".format(
        url, short_json(debug_files, 400)
    ))

    req = urllib.request.Request(url=url, data=bytes(body), headers=req_headers, method="POST")
    try:
        with _build_opener().open(req, timeout=timeout) as resp:
            status_code = resp.getcode()
            raw = resp.read()
            text = raw.decode("utf-8", errors="replace")

            log_debug("HTTP", "MULTIPART POST {} -> status={}".format(url, status_code))
            if config.ENABLE_HTTP_DEBUG_BODY:
                log_debug("HTTP", "MULTIPART POST {} response={}".format(url, short_text(text, 1200)))

            try:
                parsed = json.loads(text)
            except Exception:
                parsed = None
            return status_code, text, parsed
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log_error("HTTP", "MULTIPART POST {} -> HTTPError {} body={}".format(
            url, e.code, short_text(body, 600)
        ))
        raise RuntimeError("HTTPError {}: {}".format(e.code, body))
    except urllib.error.URLError as e:
        log_error("HTTP", "MULTIPART POST {} -> URLError {}".format(url, repr(e)))
        raise _friendly_url_error(url, e)


def http_get_json(url, headers=None, timeout=120):
    req_headers = dict(headers or {})

    log_debug("HTTP", "GET {} headers={}".format(
        url,
        short_json(sanitize_headers(req_headers), 240)
    ))

    req = urllib.request.Request(url=url, headers=req_headers, method="GET")

    try:
        with _build_opener().open(req, timeout=timeout) as resp:
            status_code = resp.getcode()
            body = resp.read()
            text = body.decode("utf-8", errors="replace")

            log_debug("HTTP", "GET {} -> status={}".format(url, status_code))
            if config.ENABLE_HTTP_DEBUG_BODY:
                log_debug("HTTP", "GET {} response={}".format(url, short_text(text, 1200)))

            try:
                parsed = json.loads(text)
            except Exception:
                parsed = None

            return status_code, text, parsed

    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log_error("HTTP", "GET {} -> HTTPError {} body={}".format(
            url, e.code, short_text(body, 600)
        ))
        raise RuntimeError("HTTPError {}: {}".format(e.code, body))

    except urllib.error.URLError as e:
        log_error("HTTP", "GET {} -> URLError {}".format(url, repr(e)))
        raise _friendly_url_error(url, e)


def http_get_bytes(url, timeout=120):
    req = urllib.request.Request(url=url, method="GET")
    log_debug("HTTP", "GET {}".format(url))
    try:
        with _build_opener().open(req, timeout=timeout) as resp:
            data = resp.read()
            log_debug("HTTP", "GET {} -> {} bytes".format(url, len(data)))
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log_error("HTTP", "GET {} -> HTTPError {} body={}".format(
            url, e.code, short_text(body, 600)
        ))
        raise RuntimeError("HTTPError {}: {}".format(e.code, body))
    except urllib.error.URLError as e:
        log_error("HTTP", "GET {} -> URLError {}".format(url, repr(e)))
        raise _friendly_url_error(url, e)
