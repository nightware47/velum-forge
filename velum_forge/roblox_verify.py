"""Roblox Studio Matched-Perspective Camera Capture & Pixel Verification Harness (`velum_forge.roblox_verify`).

Converts each reference photo's solved perspective camera `(lens_mm, azimuth_deg, elevation_deg, roll_deg,
distance_scale, loadout_parts)` into exact Roblox Studio `workspace.CurrentCamera.FieldOfView` (vertical FOV
matching 36x24 mm full-frame lens perspective) and exact `Camera.CFrame` targeting the imported asset inside
Roblox Studio, generates a standalone Luau verification rig (`*_RobloxVerifyCam.luau`), and evaluates
Roblox Studio `screen_capture` PNGs through `vflib.ref_audit` pixel-for-pixel Ghost + Red/Cyan Diff metrics!
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def lens_mm_to_roblox_vfov_deg(lens_mm: float, sensor_h_mm: float = 24.0) -> float:
    """Convert 35mm full-frame focal length (mm) to exact Roblox Studio vertical `Camera.FieldOfView` (deg)."""
    f = max(8.0, float(lens_mm))
    return round(math.degrees(2.0 * math.atan(sensor_h_mm / (2.0 * f))), 3)


def compute_roblox_camera_pose(
    bbox_min_m: tuple[float, float, float],
    bbox_max_m: tuple[float, float, float],
    *,
    lens_mm: float = 85.0,
    azimuth_deg: float = -90.0,
    elevation_deg: float = 0.0,
    roll_deg: float = 0.0,
    distance_scale: float = 1.15,
    studs_per_meter: float = 3.0,
    aspect_w_over_h: float = 16.0 / 9.0,
) -> dict[str, Any]:
    """Compute exact Roblox Studio world-space `Camera.CFrame` (eye, target, up) & `FieldOfView` (deg).

    Blender (+X right, +Y forward, +Z up) -> Roblox (+X right, -Z forward, +Y up) scaled by `studs_per_meter`.
    """
    spm = float(studs_per_meter)
    lo = [float(v) for v in bbox_min_m]
    hi = [float(v) for v in bbox_max_m]
    ctr_b = [0.5 * (lo[i] + hi[i]) for i in range(3)]
    ext_b = [max(1e-4, hi[i] - lo[i]) for i in range(3)]

    # Blender azimuth convention: 0 deg = +Y forward looking toward origin, -90 deg = -X (left side), +90 deg = +X (right side)
    az = math.radians(float(azimuth_deg))
    el = math.radians(float(elevation_deg))
    dir_b = [
        math.sin(az) * math.cos(el),
        math.cos(az) * math.cos(el),
        math.sin(el),
    ]
    # Compute tight bounding projection radius perpendicular to view ray
    vfov_deg = lens_mm_to_roblox_vfov_deg(lens_mm)
    vfov_rad = math.radians(vfov_deg)
    hfov_rad = 2.0 * math.atan(math.tan(vfov_rad * 0.5) * max(0.3, float(aspect_w_over_h)))

    # Project all 8 bbox corners onto camera right & up axes in Blender space
    fwd_b = [-dir_b[0], -dir_b[1], -dir_b[2]]
    up_w = [0.0, 0.0, 1.0]
    rx = fwd_b[1] * up_w[2] - fwd_b[2] * up_w[1]
    ry = fwd_b[2] * up_w[0] - fwd_b[0] * up_w[2]
    rz = fwd_b[0] * up_w[1] - fwd_b[1] * up_w[0]
    rl = max(1e-8, math.sqrt(rx * rx + ry * ry + rz * rz))
    right_b = [rx / rl, ry / rl, rz / rl]
    ux = right_b[1] * fwd_b[2] - right_b[2] * fwd_b[1]
    uy = right_b[2] * fwd_b[0] - right_b[0] * fwd_b[2]
    uz = right_b[0] * fwd_b[1] - right_b[1] * fwd_b[0]
    up_b = [ux, uy, uz]

    max_r, max_u, max_d = 1e-4, 1e-4, 1e-4
    for sx in (-0.5, 0.5):
        for sy in (-0.5, 0.5):
            for sz in (-0.5, 0.5):
                dx, dy, dz = sx * ext_b[0], sy * ext_b[1], sz * ext_b[2]
                max_r = max(max_r, abs(dx * right_b[0] + dy * right_b[1] + dz * right_b[2]))
                max_u = max(max_u, abs(dx * up_b[0] + dy * up_b[1] + dz * up_b[2]))
                max_d = max(max_d, abs(dx * dir_b[0] + dy * dir_b[1] + dz * dir_b[2]))

    dist_v = max_u / max(math.tan(vfov_rad * 0.5), 1e-4)
    dist_h = max_r / max(math.tan(hfov_rad * 0.5), 1e-4)
    dist_m = (max(dist_v, dist_h) + max_d) * float(distance_scale)
    eye_b = [ctr_b[i] + dir_b[i] * dist_m for i in range(3)]

    def _b2r(p: list[float]) -> list[float]:
        return [round(p[0] * spm, 4), round(p[2] * spm, 4), round(-p[1] * spm, 4)]

    return {
        "lens_mm": round(float(lens_mm), 2),
        "roblox_fov_deg": vfov_deg,
        "azimuth_deg": round(float(azimuth_deg), 2),
        "elevation_deg": round(float(elevation_deg), 2),
        "roll_deg": round(float(roll_deg), 2),
        "distance_studs": round(dist_m * spm, 4),
        "eye_studs": _b2r(eye_b),
        "target_studs": _b2r(ctr_b),
    }


def generate_roblox_verify_luau(
    asset_spec_path: str | Path,
    bbox_min_m: tuple[float, float, float],
    bbox_max_m: tuple[float, float, float],
    out_luau_path: str | Path,
    *,
    model_name: str = "CMP9_SMG",
    studs_per_meter: float = 3.0,
) -> Path:
    """Write a self-contained Roblox Studio Luau perspective camera verification rig matching every reference photo."""
    spec = json.loads(Path(asset_spec_path).read_text(encoding="utf-8-sig"))
    refs = spec.get("references") or []

    cam_entries: list[dict[str, Any]] = []
    for idx, ref in enumerate(refs):
        cam = dict(ref.get("camera") or {})
        w_px = float(ref.get("width_px") or 1280)
        h_px = float(ref.get("height_px") or 720)
        pose = compute_roblox_camera_pose(
            bbox_min_m,
            bbox_max_m,
            lens_mm=float(cam.get("lens_mm", 70.0)),
            azimuth_deg=float(cam.get("azimuth_deg", -90.0)),
            elevation_deg=float(cam.get("elevation_deg", 0.0)),
            roll_deg=float(cam.get("roll_deg", 0.0)),
            distance_scale=float(cam.get("distance_scale", 1.15)),
            studs_per_meter=studs_per_meter,
            aspect_w_over_h=w_px / max(h_px, 1.0),
        )
        pose["index"] = idx + 1
        pose["filename"] = str(ref.get("filename") or f"ref_{idx + 1}")
        pose["loadout_parts"] = list(ref.get("loadout_parts") or [])
        cam_entries.append(pose)

    lines = [
        "-- Velum Forge Matched-Perspective Roblox Studio Reference Verification Camera Rig",
        "-- Positions the imported asset on a neutral backdrop and aligns workspace.CurrentCamera",
        "-- (FieldOfView, CFrame, roll, and modular loadout visibility) to match every reference photo 1:1.",
        "-- Usage: Run in Roblox Studio Command Bar or via Roblox_Studio MCP execute_luau.",
        "",
        "local M = {}",
        f'M.ModelName = "{model_name}"',
        "M.Cameras = {",
    ]
    for c in cam_entries:
        ex, ey, ez = c["eye_studs"]
        tx, ty, tz = c["target_studs"]
        parts_lua = ", ".join(f'"{p}"' for p in c["loadout_parts"])
        lines.append(
            f'    {{ index = {c["index"]}, name = "{c["filename"]}", fov = {c["roblox_fov_deg"]}, '
            f'rollDeg = {c["roll_deg"]}, eye = Vector3.new({ex}, {ey}, {ez}), '
            f'target = Vector3.new({tx}, {ty}, {tz}), loadout = {{ {parts_lua} }} }},'
        )
    lines.extend([
        "}",
        "",
        "function M.applyCamera(camIndex: number)",
        "    local spec = M.Cameras[camIndex]",
        '    assert(spec, "Invalid camera index: " .. tostring(camIndex))',
        "    local model = workspace:FindFirstChild(M.ModelName, true)",
        "    if model and #spec.loadout > 0 then",
        "        local keep = {}",
        "        for _, pname in ipairs(spec.loadout) do keep[pname] = true end",
        "        for _, desc in ipairs(model:GetDescendants()) do",
        '            if desc:IsA("BasePart") then',
        "                desc.Transparency = keep[desc.Name] and (desc:GetAttribute('GlassTransparency') or 0) or 1",
        "            end",
        "        end",
        "    end",
        "    local pivot = if model and model:IsA('Model') then model:GetPivot().Position else Vector3.zero",
        "    local cam = workspace.CurrentCamera",
        "    cam.CameraType = Enum.CameraType.Scriptable",
        "    cam.FieldOfView = spec.fov",
        "    local baseCF = CFrame.lookAt(pivot + spec.eye, pivot + spec.target)",
        "    cam.CFrame = baseCF * CFrame.Angles(0, 0, math.rad(spec.rollDeg))",
        "    return spec",
        "end",
        "",
        "return M",
        "",
    ])

    out_p = Path(out_luau_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return out_p


def verify_roblox_capture_vs_ref(
    ref_img_path: str | Path,
    roblox_capture_png: str | Path,
    out_diff_png: str | Path,
) -> dict[str, Any]:
    """Compare an actual Roblox Studio perspective capture against its reference photo via `vflib.ref_audit`."""
    blender_dir = str(REPO_ROOT / "engine" / "blender")
    if blender_dir not in sys.path:
        sys.path.insert(0, blender_dir)
    from vflib import ref_audit  # type: ignore

    metrics = ref_audit.compute_pixel_verification_metrics(str(ref_img_path), str(roblox_capture_png))
    ref_audit.compose_4panel_verification_strip(
        str(ref_img_path),
        str(roblox_capture_png),
        metrics,
        str(out_diff_png),
        title=f"ROBLOX STUDIO PERSPECTIVE VERIFICATION — {Path(ref_img_path).name}",
    )
    return metrics
