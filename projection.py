# -*- coding: utf-8 -*-
"""projection module - 相机视锥 <-> 平面投影 gizmo 的精确换算。

为什么需要这个模块
------------------
把 AI 生成的"屏幕截图结果"贴回模型，本质上是要让 Painter 的
``ProjectionMode.Planar`` gizmo 与截图时那台相机**完全重合**。

Painter 的 Python API 只给了两个东西：

* :mod:`substance_painter.display` 的 ``Camera``：
  ``position / rotation / field_of_view / focal_length / focus_distance /
  aperture / orthographic_height / projection_type``
* :mod:`substance_painter.layerstack` 的 ``PlanarProjectionParams``：
  ``Projection3DParams(offset, rotation, scale)`` + ``UVTransformationParams``

没有"直接把某张图按当前相机投回去"的接口（本地 python-doc / javascript-doc
里都不存在 ``project_mesh`` / ``camera_projection`` / 屏幕空间反投影 API），
所以只能自己把两者对齐。这里把对齐所需的全部数学集中在一处，便于排查和标定。

三个容易踩的坑（本模块逐一修正）
--------------------------------
1. **gizmo 的 scale 是 gizmo 局部轴向的**，不是世界轴。
   旧代码固定用 ``尺寸 / bbox_x, 尺寸 / bbox_y, 尺寸 / bbox_z``。
   对 front/back 是对的，但：
   * left/right（绕 Y 转 90°）时 gizmo 的局部 X 落在世界 **Z** 轴上，
     局部 Z 落在世界 **X** 轴上 -> X / Z 用反了；
   * top/bottom（绕 X 转 ±90°）时 gizmo 的局部 Y 落在世界 **Z** 轴上
     -> Y / Z 用反了。
   模型 bbox 不是立方体时，这会让侧视/顶视的贴图被非等比拉伸，
   表现就是"角度歪、对不上"。

2. **投影平面的世界尺寸要按"实际送进 gizmo 的那张图"算**，不是直接等于
   相机的正交高度。截图被裁过边（``MULTIVIEW_VIEWPORT_TRIM_*``），
   还可能被裁过主体（多视角图集流程）。真正的关系是
   ``world_per_pixel = orthographic_height / 视口像素高``。

3. **裁边不对称时，图像中心 ≠ 视口中心**，需要额外补偿一个偏移
   （默认关闭，量很小，但可通过开关打开）。
"""

import math

from ai_view_to_paint.config import (
    MULTIVIEW_ROT_PRESETS,
    MULTIVIEW_SLOT_ROT_CALIB,
    MULTIVIEW_VIEWPORT_TRIM_BOTTOM,
    MULTIVIEW_VIEWPORT_TRIM_LEFT,
    MULTIVIEW_VIEWPORT_TRIM_RIGHT,
    MULTIVIEW_VIEWPORT_TRIM_TOP,
    PROJECTOR_DEPTH_SCALE,
    PROJECTOR_EULER_ORDER,
    PROJECTOR_GLOBAL_SCALE_MULTIPLIER,
    PROJECTOR_OFFSET_SPACE,
    PROJECTOR_ROTATION_EULER_OFFSET,
)

EPS = 1e-6


# --------------------------------------------------------------------------
# 基础数学
# --------------------------------------------------------------------------
def _axis_matrix(axis, deg):
    """绕单个轴旋转的 3x3 矩阵（右手系，列向量约定）。"""
    a = math.radians(float(deg))
    c = math.cos(a)
    s = math.sin(a)

    if axis == "X":
        return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]
    if axis == "Y":
        return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]
    if axis == "Z":
        return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
    raise ValueError("未知旋转轴: {}".format(axis))


def _mat_mul(a, b):
    return [
        [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]


def euler_matrix(rx, ry, rz, order=None):
    """欧拉角(度) -> 3x3 旋转矩阵。

    ``order="XYZ"`` 表示内在旋转顺序 X -> Y -> Z，即 ``R = Rz·Ry·Rx``。

    注意：对于多视角的 6 个预设（front/back/left/right/top/bottom）每一次
    只有一个轴非零，任意旋转序结果**完全相同**，所以这个参数不会影响多视角。
    它只在"用任意机位做单视角投射"时才有意义；若发现单视角有偏差，
    改 :data:`~ai_view_to_paint.config.PROJECTOR_EULER_ORDER` 试另一个顺序即可。
    """
    order = (order or PROJECTOR_EULER_ORDER or "XYZ").upper().replace(" ", "")
    parts = {"X": float(rx), "Y": float(ry), "Z": float(rz)}

    result = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    if len(order) != 3 or any(ch not in parts for ch in order):
        order = "XYZ"

    # 内在旋转顺序 order[0] -> order[1] -> order[2]  ==> 右乘到左
    for ch in order:
        result = _mat_mul(result, _axis_matrix(ch, parts[ch]))
    return result


def matrix_axes(matrix):
    """返回旋转矩阵的三个列向量，即 gizmo 局部 X/Y/Z 轴在世界空间的方向。"""
    return [
        [matrix[0][0], matrix[1][0], matrix[2][0]],
        [matrix[0][1], matrix[1][1], matrix[2][1]],
        [matrix[0][2], matrix[1][2], matrix[2][2]],
    ]


def _mat_transpose_mul(matrix, vec):
    """R^T · v：把世界向量转到 gizmo 局部空间。"""
    return [sum(matrix[k][i] * vec[k] for k in range(3)) for i in range(3)]


def bbox_extent_along(bbox_size, axis):
    """包围盒在给定方向上的投影长度。

    对轴对齐方向会精确退化为对应的边长（这正是旧代码缺失的那一步）。
    """
    size = [abs(float(v)) for v in bbox_size]
    return (
        abs(float(axis[0])) * size[0]
        + abs(float(axis[1])) * size[1]
        + abs(float(axis[2])) * size[2]
    )


def normalize_angle_deg(value):
    v = float(value)
    while v > 180.0:
        v -= 360.0
    while v <= -180.0:
        v += 360.0
    return v


def normalize_rotation_deg(rot):
    return [normalize_angle_deg(rot[0]), normalize_angle_deg(rot[1]), normalize_angle_deg(rot[2])]


def slot_rotation(slot_name, camera_rotation=None):
    """得到某个视角槽位对应的 gizmo 欧拉角。

    优先级：相机实际旋转（单视角）> 视角预设（多视角）。
    之后再叠加全局偏移与按槽位标定的偏移。
    """
    if camera_rotation is not None:
        base = [float(camera_rotation[0]), float(camera_rotation[1]), float(camera_rotation[2])]
    else:
        base = list(MULTIVIEW_ROT_PRESETS.get(slot_name, [0.0, 0.0, 0.0]))

    rot = [
        base[0] + float(PROJECTOR_ROTATION_EULER_OFFSET[0]),
        base[1] + float(PROJECTOR_ROTATION_EULER_OFFSET[1]),
        base[2] + float(PROJECTOR_ROTATION_EULER_OFFSET[2]),
    ]

    calib = (MULTIVIEW_SLOT_ROT_CALIB or {}).get(slot_name)
    if calib:
        try:
            rot[0] += float(calib[0])
            rot[1] += float(calib[1])
            rot[2] += float(calib[2])
        except Exception:
            pass

    return normalize_rotation_deg(rot)


# --------------------------------------------------------------------------
# 平面尺寸：由相机 + 视口像素几何推出
# --------------------------------------------------------------------------
def world_per_pixel(camera_state, viewport_size):
    """正交相机下，一个视口像素对应多少世界单位。

    ``orthographic_height`` = 视口高度覆盖的世界高度，所以
    ``wpp = orthographic_height / viewport_height_px``。
    透视相机退化处理：用 focus_distance 和 fov 反推等效高度。
    """
    if not isinstance(camera_state, dict):
        return None

    viewport_h = 0.0
    if viewport_size:
        try:
            viewport_h = float(viewport_size[1])
        except Exception:
            viewport_h = 0.0

    if viewport_h <= EPS:
        return None

    projection = str(camera_state.get("projection_type", "") or "").lower()
    if "ortho" in projection:
        ortho_h = float(camera_state.get("orthographic_height") or 0.0)
        if ortho_h > EPS:
            return ortho_h / viewport_h

    fov_deg = float(camera_state.get("field_of_view") or 35.0)
    fov_deg = max(1.0, min(175.0, fov_deg))
    dist = float(camera_state.get("focus_distance") or 0.0)
    if dist <= EPS:
        return None
    view_h = 2.0 * dist * math.tan(math.radians(fov_deg) * 0.5)
    return view_h / viewport_h


def default_trim_rect(viewport_size):
    """截图时对视口裁掉的边框 -> 返回 [x, y, w, h]（视口像素坐标）。"""
    if not viewport_size:
        return None
    try:
        vw = float(viewport_size[0])
        vh = float(viewport_size[1])
    except Exception:
        return None
    if vw <= 0 or vh <= 0:
        return None

    left = max(0.0, float(MULTIVIEW_VIEWPORT_TRIM_LEFT))
    top = max(0.0, float(MULTIVIEW_VIEWPORT_TRIM_TOP))
    right = max(0.0, float(MULTIVIEW_VIEWPORT_TRIM_RIGHT))
    bottom = max(0.0, float(MULTIVIEW_VIEWPORT_TRIM_BOTTOM))

    w = vw - left - right
    h = vh - top - bottom
    if w <= 1.0 or h <= 1.0:
        return None
    return [left, top, w, h]


def plane_world_size(camera_state, geometry=None, viewport_size=None, result_size=None):
    """算出"送进 gizmo 的那张图"在世界中应当覆盖的宽高。

    geometry 可包含：
      * ``viewport_size``: [W, H]
      * ``trim_rect``:     [x, y, w, h] 视口像素坐标下实际被截图的区域
      * ``content_rect``:  [x, y, w, h] trim_rect 坐标系下，最终图片覆盖的子区域
                           （多视角图集流程裁过主体时需要）
    """
    if isinstance(geometry, dict):
        viewport_size = geometry.get("viewport_size") or viewport_size
        trim_rect = geometry.get("trim_rect")
        content_rect = geometry.get("content_rect")
    else:
        trim_rect = None
        content_rect = None

    wpp = world_per_pixel(camera_state, viewport_size)
    if wpp is None:
        return None, None, "no_viewport_geometry"

    if not trim_rect:
        trim_rect = default_trim_rect(viewport_size)
    if not trim_rect:
        return None, None, "no_viewport_geometry"

    trim_w = float(trim_rect[2])
    trim_h = float(trim_rect[3])

    if content_rect:
        plane_w = float(content_rect[2]) * wpp
        plane_h = float(content_rect[3]) * wpp
        source = "content_rect"
    else:
        plane_w = trim_w * wpp
        plane_h = trim_h * wpp
        source = "trim_rect"

    plane_w = max(plane_w, EPS)
    plane_h = max(plane_h, EPS)
    return plane_w, plane_h, source


def center_offset_world(camera_state, geometry, viewport_size, rotation, wpp):
    """图像中心相对视口中心的偏移（世界向量）。

    裁边左右/上下不对称、或图集流程裁了主体时，图片中心并不在视口中心，
    此时投影平面也要跟着挪，否则内容整体偏一点。
    """
    if not geometry or not viewport_size or wpp is None:
        return [0.0, 0.0, 0.0]

    try:
        vw = float(viewport_size[0])
        vh = float(viewport_size[1])
    except Exception:
        return [0.0, 0.0, 0.0]

    trim_rect = geometry.get("trim_rect") or default_trim_rect(viewport_size)
    if not trim_rect:
        return [0.0, 0.0, 0.0]

    tx, ty, tw, th = [float(v) for v in trim_rect]

    if geometry.get("content_rect"):
        cx, cy, cw, ch = [float(v) for v in geometry["content_rect"]]
        center_x = tx + cx + cw * 0.5
        center_y = ty + cy + ch * 0.5
    else:
        center_x = tx + tw * 0.5
        center_y = ty + th * 0.5

    dx_px = center_x - vw * 0.5
    dy_px = center_y - vh * 0.5

    if abs(dx_px) < 0.5 and abs(dy_px) < 0.5:
        return [0.0, 0.0, 0.0]

    matrix = euler_matrix(rotation[0], rotation[1], rotation[2])
    right, up, _forward = matrix_axes(matrix)

    dx_world = dx_px * wpp
    dy_world = -dy_px * wpp  # 屏幕 y 向下，世界上方向相反

    return [right[i] * dx_world + up[i] * dy_world for i in range(3)]


# --------------------------------------------------------------------------
# 对外主入口
# --------------------------------------------------------------------------
def build_planar_anchor(
        slot_name,
        rotation,
        bbox_size,
        bbox_center,
        camera_state=None,
        geometry=None,
        viewport_size=None,
        result_size=None,
        radius=1.0,
        apply_center_offset=False,
):
    """算出 Planar 投影 gizmo 的 offset / rotation / scale。

    返回 dict，字段与旧版 ``build_projection_anchor_*`` 兼容，额外带上诊断信息。
    """
    matrix = euler_matrix(rotation[0], rotation[1], rotation[2])
    axis_x, axis_y, axis_z = matrix_axes(matrix)

    plane_w, plane_h, size_source = plane_world_size(
        camera_state=camera_state,
        geometry=geometry,
        viewport_size=viewport_size,
        result_size=result_size,
    )

    if plane_w is None:
        # 退化：拿不到视口几何时沿用旧逻辑（用正交高度 / 包围盒估算）
        default_h = max(float(radius) * 2.2, 0.1)
        ortho_h = 0.0
        if isinstance(camera_state, dict):
            ortho_h = float(camera_state.get("orthographic_height") or 0.0)
        plane_h = ortho_h if ortho_h > EPS else default_h

        aspect = 1.0
        if result_size:
            try:
                if float(result_size[1]) > 0:
                    aspect = float(result_size[0]) / float(result_size[1])
            except Exception:
                aspect = 1.0
        plane_w = plane_h * aspect
        size_source = "fallback_ortho_height"

    extent_x = max(bbox_extent_along(bbox_size, axis_x), EPS)
    extent_y = max(bbox_extent_along(bbox_size, axis_y), EPS)
    extent_z = max(bbox_extent_along(bbox_size, axis_z), EPS)

    depth_world = max(extent_z * float(PROJECTOR_DEPTH_SCALE), plane_h, 0.1)

    mul = float(PROJECTOR_GLOBAL_SCALE_MULTIPLIER)
    scale = [
        max(plane_w / extent_x * mul, 1e-4),
        max(plane_h / extent_y * mul, 1e-4),
        max(depth_world / extent_z * mul, 1e-4),
    ]

    offset = [0.0, 0.0, 0.0]
    offset_applied = False
    if apply_center_offset:
        wpp = world_per_pixel(camera_state, viewport_size or (geometry or {}).get("viewport_size"))
        world_offset = center_offset_world(
            camera_state=camera_state,
            geometry=geometry or {},
            viewport_size=viewport_size or (geometry or {}).get("viewport_size"),
            rotation=rotation,
            wpp=wpp,
        )
        if any(abs(v) > 1e-7 for v in world_offset):
            if str(PROJECTOR_OFFSET_SPACE).lower().startswith("local"):
                offset = _mat_transpose_mul(matrix, world_offset)
            else:
                offset = list(world_offset)
            offset_applied = True

    return {
        "offset": offset,
        "rotation": list(rotation),
        "scale": scale,
        "target": [float(bbox_center[0]), float(bbox_center[1]), float(bbox_center[2])],
        "aspect": float(plane_w / max(plane_h, EPS)),
        "radius": float(radius),
        "source": "camera_aligned_planar",
        "size_source": size_source,
        "world_size": [float(plane_w), float(plane_h), float(depth_world)],
        "gizmo_axes": [axis_x, axis_y, axis_z],
        "bbox_extent": [extent_x, extent_y, extent_z],
        "center_offset_applied": offset_applied,
    }


def content_rect_from_capture_manifest(view_manifest, crop_rect_in_capture, trim_rect):
    """把"方形图上的主体裁剪框"换算成 trim_rect 坐标系下的矩形。

    多视角图集流程里，每个视角先被 contain 进方形图（留下 letterbox），
    再被 ``crop_subject_from_capture`` 裁掉空白。这里把这条链路逆推回
    "视口像素"坐标，好让平面尺寸算准。
    """
    if not view_manifest or not crop_rect_in_capture or not trim_rect:
        return None

    try:
        rect = view_manifest.get("content_rect")
        if not rect:
            return None
        pl, pt, sw, sh = [float(v) for v in rect]
        cx, cy, cw, ch = [float(v) for v in crop_rect_in_capture]
        tw, th = float(trim_rect[2]), float(trim_rect[3])
        if sw <= EPS or sh <= EPS:
            return None

        sx = tw / sw
        sy = th / sh
        return [
            (cx - pl) * sx,
            (cy - pt) * sy,
            cw * sx,
            ch * sy,
        ]
    except Exception:
        return None
