# -*- coding: utf-8 -*-
"""prompt_ai module - 用文本模型生成提示词。

和图片接口是同一个供应商、同一套 api_base / api_key，只换成 OpenAI 兼容的
/v1/chat/completions，所以模型名可以在设置里随便填（gpt-6.2-sol / gpt-6.1-terra ...）。
"""
import json
import os
import re
import threading
import time

from PySide6 import QtCore

from ai_view_to_paint.config import (
    DEFAULT_PROMPT_AI_TIMEOUT,
    DEFAULT_PROMPT_MODEL,
    MODE_MULTI,
    MODE_PROMPT_ONLY,
    MODE_SINGLE,
    MODE_UV_GUIDE,
    PROMPT_AI_IMAGE_JPEG_QUALITY,
    PROMPT_AI_IMAGE_MAX_SIDE,
    PROMPT_AI_SYSTEM_PROMPT,
    PROMPT_CHAT_PATH,
)
from ai_view_to_paint.http_utils import http_post_json_stream
from ai_view_to_paint.image_utils import encode_image_for_api
from ai_view_to_paint.log_utils import log_debug, log_error, log_info, short_text
from ai_view_to_paint.utils import parse_sse_data_json_lines

# 流式回调节流：太快刷 QPlainTextEdit 反而卡
STREAM_EMIT_INTERVAL = 0.07

# ---------------------------------------------------------------------------
# 每个模式给模型交代清楚：输入图是什么顺序、每张图什么角色、必须守住什么
# ---------------------------------------------------------------------------
MODE_BRIEFS = {
    MODE_SINGLE: """模式：单视角生成
输入图构成：
- 第一张：从 Substance 3D Painter 视口截取的模型视角图，是唯一需要被重绘贴图的主体
- 如果还有参考图：其余所有图都只是材质 / 风格参考，不参与结构参考
任务：保持这张模型视角图的结构完全不变，重绘它的贴图与材质表现。""",

    MODE_MULTI: """模式：多视角映射
输入图构成：
- 每次只提交一张图：当前视角的模型视角图（同一模型的多个视角会被分别提交）
- 如果还有参考图：其余图是材质 / 风格参考
任务：保持当前视角模型图的结构完全不变，重绘贴图与材质，并且材质与配色要和同组的其他视角保持一致。
注意：插件会自动在提示词前面补上「当前视角：正视图」这类前缀，你不要自己写视角名。""",

    MODE_UV_GUIDE: """模式：UV贴图生成
输入图构成：
- 第一张：UV 布局图，它决定最终输出的区域、边界、排布与留白
- 第二张：模型四视角参考图拼图，用来判断各部位与 UV 区域的对应关系
- 如果还有参考图：其余图是材质 / 风格参考
任务：生成最终 UV 贴图。必须严格保持 UV 区域、边界、布局与留白不变；把正确的颜色、材质和结构放进对应 UV 区域；前后左右映射不能错位、颠倒或混乱；输入图里的颜色只用于定位，不代表最终颜色。""",

    MODE_PROMPT_ONLY: """模式：提示词生成（纯文生图）
输入图构成：
- 只有参考图，没有模型视角截图
任务：直接生成一张材质 / 风格图，属于自由创作，不需要保持任何既有模型的结构。
因为没有结构图，提示词要把主体、材质、配色、构图、光照、细节说得更具体。""",
}


def build_prompt_chat_url(api_base, chat_path=PROMPT_CHAT_PATH):
    base = str(api_base or "").strip().rstrip("/")
    path = str(chat_path or "").strip() or PROMPT_CHAT_PATH
    if not path.startswith("/"):
        path = "/" + path
    return base + path


def build_request_payload(mode, ref_count, material_note="", view_count=4, baseline_prompt="", model=None,
                          stream=False, images=None):
    """组装 chat/completions 请求体。

    images: [(说明文字, data_url), ...]，会按顺序附在消息里，并在正文里逐个交代角色。
    """
    brief = MODE_BRIEFS.get(str(mode or ""), MODE_BRIEFS[MODE_SINGLE])

    image_items = [(str(label or "参考图"), str(url or "")) for label, url in (images or []) if url]

    lines = [brief, ""]

    if str(mode or "") == MODE_MULTI:
        lines.append("视角数量：{} 个（每个视角单独出一张图）".format(max(2, int(view_count or 4))))

    lines.append("参考图数量：{} 张".format(max(0, int(ref_count or 0))))

    if image_items:
        lines.append("")
        lines.append("随消息附上 {} 张图，按顺序是：".format(len(image_items)))
        for i, (label, _url) in enumerate(image_items, 1):
            lines.append("{}. {}".format(i, label))
        lines.append("这些图是给你判断材质用的，不是要你描述画面；先看图再写提示词。")

    note = str(material_note or "").strip()
    if note:
        lines.append("")
        lines.append("用户自己填的材质要求（正文里不要照抄这段原文，它由插件追加在末尾；"
                     "但正文的约束可以据此调整，例如金属要提反光与划痕、织物要提编织与绒感）：")
        lines.append(note)

    baseline = str(baseline_prompt or "").strip()
    if baseline:
        lines.append("")
        lines.append("当前使用的默认模板（只作为基线参考，请改写得比它更具体、更专业）：")
        lines.append("<<<")
        lines.append(baseline)
        lines.append(">>>")

    lines.append("")
    lines.append("现在输出改写后的提示词正文。")

    user_text = "\n".join(lines)

    if image_items:
        content = [{"type": "text", "text": user_text}]
        for _label, url in image_items:
            content.append({"type": "image_url", "image_url": {"url": url}})
    else:
        content = user_text

    return {
        "model": str(model or DEFAULT_PROMPT_MODEL).strip() or DEFAULT_PROMPT_MODEL,
        "stream": bool(stream),
        "messages": [
            {"role": "system", "content": PROMPT_AI_SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    }


def _content_to_text(content):
    """content 可能是字符串，也可能是 [{type:text, text:...}] 这种分段数组。"""
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)

    return ""


def extract_text_from_response(data):
    """从非流式 chat/completions 响应里取正文。"""
    if not isinstance(data, dict):
        return ""

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""

    first = choices[0] or {}
    if not isinstance(first, dict):
        return ""

    message = first.get("message")
    if isinstance(message, dict):
        text = _content_to_text(message.get("content"))
        if text:
            return text

    # 少数上游会把内容直接放在 choices[0].text
    text = _content_to_text(first.get("text"))
    return text


def extract_text_from_stream_text(text):
    """兜底：服务端无视 stream=false 直接回 SSE 时，把 delta.content 拼起来。"""
    events = parse_sse_data_json_lines(text)
    if not events:
        return ""

    parts = []
    for event in events:
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        first = choices[0] or {}
        if not isinstance(first, dict):
            continue

        delta = first.get("delta")
        if isinstance(delta, dict):
            parts.append(_content_to_text(delta.get("content")))

    return "".join(parts)


PROMPT_INTRO_RE = re.compile(r"^(以下|下面|这是|好的|为你|提示词|重写后|改写后|输出).{0,18}[：:]$")

PROMPT_MATERIAL_TAIL_LINES = ("材质指定", "材质指定：", "材质指定:", "材质要求：", "材质要求:")


def sanitize_generated_prompt(text):
    """清掉模型偶尔夹带的围栏、开场白、以及重复的「材质指定：」结尾。"""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""

    # 去掉 ``` / ```text 这类围栏行
    raw = "\n".join(
        [line for line in raw.split("\n") if not line.strip().startswith("```")]
    ).strip()

    # 「提示词：」开头的直接砍掉
    for prefix in ("提示词：", "提示词:", "Prompt:", "Prompt：", "PROMPT:", "PROMPT："):
        if raw.startswith(prefix):
            raw = raw[len(prefix):].strip()
            break

    # 首尾都会有多余内容：前面是「以下是提示词：」这类开场白，后面是重复的空字段
    while True:
        lines = raw.split("\n")

        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()

        if not lines:
            return ""

        changed = False

        first = lines[0].strip()
        if len(first) <= 26 and PROMPT_INTRO_RE.match(first):
            lines.pop(0)
            changed = True

        if lines and lines[-1].strip() in PROMPT_MATERIAL_TAIL_LINES:
            lines.pop()
            changed = True

        raw = "\n".join(lines).strip()

        if not changed:
            break

    # 连续空行压成一个
    while "\n\n\n" in raw:
        raw = raw.replace("\n\n\n", "\n\n")

    return raw.strip()


class PromptWriter(object):
    """调用文本模型写提示词。"""

    def __init__(
        self,
        api_base,
        api_key,
        chat_path=PROMPT_CHAT_PATH,
        model=DEFAULT_PROMPT_MODEL,
        auth_mode="bearer",
        timeout=DEFAULT_PROMPT_AI_TIMEOUT,
    ):
        self.api_base = str(api_base or "").strip().rstrip("/")
        self.api_key = str(api_key or "").strip()
        self.chat_path = chat_path
        self.model = str(model or DEFAULT_PROMPT_MODEL).strip() or DEFAULT_PROMPT_MODEL
        self.auth_mode = (str(auth_mode or "bearer").strip().lower() or "bearer")
        self.timeout = max(10, int(timeout or DEFAULT_PROMPT_AI_TIMEOUT))

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            if self.auth_mode == "raw":
                headers["Authorization"] = self.api_key
            else:
                headers["Authorization"] = "Bearer {}".format(self.api_key)
        return headers

    def _encode_images(self, image_items):
        """把 [(路径, 说明)] 压成 data URL。单张失败就跳过，不影响整体。"""
        encoded = []

        for item in image_items or []:
            if isinstance(item, dict):
                path = item.get("path")
                label = item.get("label")
            else:
                path = item
                label = ""

            path = str(path or "").strip()
            if not path:
                continue

            try:
                url = encode_image_for_api(
                    path,
                    max_side=PROMPT_AI_IMAGE_MAX_SIDE,
                    jpeg_quality=PROMPT_AI_IMAGE_JPEG_QUALITY,
                )
            except Exception as e:
                log_info("PROMPT", "图片处理失败，跳过 {}：{}".format(os.path.basename(path), e))
                continue

            encoded.append((str(label or os.path.basename(path)).strip(), url))

        return encoded

    def write_stream(self, mode, ref_count, material_note="", view_count=4, baseline_prompt="",
                     on_delta=None, cancel_event=None, image_items=None):
        """流式写提示词：每攒到一段就通过 on_delta(累计正文) 回调，最后返回清洗好的完整正文。

        image_items: [{"path": ..., "label": ...}]，会跟文字一起发给模型当看图依据。
        """
        if not self.api_base:
            raise RuntimeError("API Base 为空，无法调用提示词模型")
        if not self.api_key:
            raise RuntimeError("API Key 为空，无法调用提示词模型")

        url = build_prompt_chat_url(self.api_base, self.chat_path)
        images = self._encode_images(image_items)

        payload = build_request_payload(
            mode=mode,
            ref_count=ref_count,
            material_note=material_note,
            view_count=view_count,
            baseline_prompt=baseline_prompt,
            model=self.model,
            stream=True,
            images=images,
        )

        log_info("PROMPT", "请求提示词模型(流式): model={} mode={} refs={} images={}".format(
            self.model, mode, ref_count, len(images)
        ))
        log_debug("PROMPT", "STREAM POST {} payload={}".format(url, short_text(str(payload), 600)))

        chunks = []
        last_emit = [0.0]

        def handle_event(obj):
            if cancel_event is not None and cancel_event.is_set():
                return False

            choices = obj.get("choices")
            if not isinstance(choices, list) or not choices:
                return True

            first = choices[0] or {}
            if not isinstance(first, dict):
                return True

            delta = first.get("delta")
            piece = ""
            if isinstance(delta, dict):
                piece = _content_to_text(delta.get("content"))

            if not piece:
                return True

            chunks.append(piece)

            now = time.time()
            if on_delta is not None and (now - last_emit[0]) >= STREAM_EMIT_INTERVAL:
                last_emit[0] = now
                try:
                    on_delta("".join(chunks))
                except Exception:
                    pass

            return True

        text = http_post_json_stream(
            url=url,
            headers=self._headers(),
            payload=payload,
            on_event=handle_event,
            timeout=self.timeout,
        )

        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("已取消")

        body = "".join(chunks)

        if not body:
            # 服务端无视 stream，直接回了整段 JSON
            try:
                data = json.loads(text)
            except Exception:
                data = None

            if isinstance(data, dict):
                error = data.get("error")
                if isinstance(error, dict) and error.get("message"):
                    raise RuntimeError("提示词模型返回错误: {}".format(error.get("message")))
                body = extract_text_from_response(data)
            if not body:
                body = extract_text_from_stream_text(text)

        if on_delta is not None and body:
            try:
                on_delta(body)
            except Exception:
                pass

        body = sanitize_generated_prompt(body)
        if not body:
            raise RuntimeError("提示词模型返回空内容: {}".format(short_text(text, 400)))

        log_info("PROMPT", "提示词模型返回 {} 字".format(len(body)))
        return body


class PromptAiSignals(QtCore.QObject):
    """跨线程回传结果：token 用来丢弃过期请求的返回。"""

    delta = QtCore.Signal(int, str)          # token, 累计正文
    finished = QtCore.Signal(int, str, str)  # token, body, error


def should_retry_without_images(error_text):
    """带图失败后是否值得退回纯文字重试。

    只认「请求本身有问题」和「返回空内容」这两类 —— 前者通常是模型不支持图片输入
    或图片太大，后者是网关把非文本内容吞了。鉴权/网络错误重试也没用，别白花一次。
    """
    text = str(error_text or "")

    if "返回空内容" in text:
        return True

    for prefix in ("HTTPError 400", "HTTPError 413", "HTTPError 415", "HTTPError 422"):
        if text.startswith(prefix):
            return True

    return False


def start_prompt_ai(signals, token, settings, mode, ref_count, material_note="", view_count=4,
                    baseline_prompt="", cancel_event=None, image_items=None):
    """在后台线程里流式请求提示词模型，增量走 signals.delta，结束走 signals.finished。"""
    settings = settings or {}
    image_items = list(image_items or [])

    def emit_delta(draft):
        try:
            signals.delta.emit(int(token), str(draft or ""))
        except Exception:
            pass

    def run():
        body = ""
        error = ""
        try:
            writer = PromptWriter(
                api_base=settings.get("api_base", ""),
                api_key=settings.get("api_key", ""),
                chat_path=settings.get("prompt_chat_path", PROMPT_CHAT_PATH),
                model=settings.get("prompt_model", DEFAULT_PROMPT_MODEL),
                auth_mode=settings.get("auth_mode", "bearer"),
                timeout=settings.get("prompt_ai_timeout", DEFAULT_PROMPT_AI_TIMEOUT),
            )

            try:
                body = writer.write_stream(
                    mode=mode,
                    ref_count=ref_count,
                    material_note=material_note,
                    view_count=view_count,
                    baseline_prompt=baseline_prompt,
                    on_delta=emit_delta,
                    cancel_event=cancel_event,
                    image_items=image_items,
                )
            except Exception as first_error:
                # 带图被拒（模型不支持图片输入 / 图片过大）时，退回纯文字重试一次
                cancelled = cancel_event is not None and cancel_event.is_set()
                if not image_items or cancelled or not should_retry_without_images(first_error):
                    raise

                log_info("PROMPT", "带图请求失败，退回纯文字重试：{}".format(first_error))

                body = writer.write_stream(
                    mode=mode,
                    ref_count=ref_count,
                    material_note=material_note,
                    view_count=view_count,
                    baseline_prompt=baseline_prompt,
                    on_delta=emit_delta,
                    cancel_event=cancel_event,
                    image_items=None,
                )
                error = ""
        except Exception as e:
            error = str(e) or "未知错误"
            if error != "已取消":
                log_error("PROMPT", "提示词模型调用失败: {}".format(error))

        try:
            signals.finished.emit(int(token), body or "", error or "")
        except Exception:
            pass

    thread = threading.Thread(target=run, name="prompt-ai-{}".format(token), daemon=True)
    thread.start()
    return thread
