"""Reference image staging, perspective vs ortho blueprint classification, palette extraction & `asset_spec.json`."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .brief import segment_foreground_mask
from .genres.registry import canonical_kind, resolve_methodology
from .review import normalize_review_config

VALID_KINDS: tuple[str, ...] = (
    "building",
    "arch",
    "ugc",
    "prop",
    "cad",
    "vehicle",
    "boat",
    "organic",
    "fish",
    "retexture",
    "weapon",
)
DEFAULT_KIND_LENGTHS: dict[str, float] = {
    "building": 16.0,
    "arch": 16.0,
    "ugc": 0.35,
    "prop": 0.85,
    "cad": 0.25,
    "vehicle": 4.6,
    "boat": 7.2,
    "organic": 1.2,
    "fish": 1.1,
    "retexture": 1.0,
    "weapon": 0.72,
}

VALID_DETAIL_TIERS: tuple[str, ...] = ("low", "standard", "high", "ultra")
DEFAULT_DETAIL_TIER: str = "standard"
VALID_SCALE_MODES: tuple[str, ...] = ("classic", "normal", "slender")
DEFAULT_SCALE_MODE: str = "normal"


def normalize_scale_mode(scale_mode: str | None = None, *, default: str = DEFAULT_SCALE_MODE) -> str:
    """Resolve a validated UGC/rig scale mode (`classic`, `normal`, `slender`)."""
    raw = str(scale_mode or "").strip().lower()
    if raw in VALID_SCALE_MODES:
        return raw
    return default if default in VALID_SCALE_MODES else DEFAULT_SCALE_MODE

# Shared summary metadata mirroring engine/blender/vflib/detail.py presets
DETAIL_TIER_PRESETS: dict[str, dict[str, Any]] = {
    "low": {
        "label": "Low · 8 segs · 1 bevel",
        "hero_segs": 8,
        "tube_segs": 6,
        "arch_fillet_segs": 8,
        "bevel_segs": 1,
        "substeps": 2,
        "cad_linear_deflection": 0.0050,
        "cad_angular_deflection": 0.70,
        "cad_max_tris_per_prop": 2500,
        "hero_rho_min": 200.0,
        "hero_rho_max": 2000.0,
        "cad_rho_max": 3500.0,
        "min_n_eff": 6,
        "max_razor_ratio": 0.62,
        "max_spread_ratio": 12.0,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
    },
    "standard": {
        "label": "Standard · 16 segs · 2 bevels",
        "hero_segs": 16,
        "tube_segs": 8,
        "arch_fillet_segs": 12,
        "bevel_segs": 2,
        "substeps": 3,
        "cad_linear_deflection": 0.0032,
        "cad_angular_deflection": 0.45,
        "cad_max_tris_per_prop": 6000,
        "hero_rho_min": 350.0,
        "hero_rho_max": 3500.0,
        "cad_rho_max": 6000.0,
        "min_n_eff": 12,
        "max_razor_ratio": 0.45,
        "max_spread_ratio": 11.5,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
    },
    "high": {
        "label": "High · 24 segs · 3 bevels",
        "hero_segs": 24,
        "tube_segs": 12,
        "arch_fillet_segs": 18,
        "bevel_segs": 3,
        "substeps": 3,
        "cad_linear_deflection": 0.0020,
        "cad_angular_deflection": 0.32,
        "cad_max_tris_per_prop": 12000,
        "hero_rho_min": 700.0,
        "hero_rho_max": 6500.0,
        "cad_rho_max": 10500.0,
        "min_n_eff": 16,
        "max_razor_ratio": 0.30,
        "max_spread_ratio": 10.5,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
    },
    "ultra": {
        "label": "Ultra · 32 segs · 4 bevels",
        "hero_segs": 32,
        "tube_segs": 16,
        "arch_fillet_segs": 24,
        "bevel_segs": 4,
        "substeps": 4,
        "cad_linear_deflection": 0.0010,
        "cad_angular_deflection": 0.22,
        "cad_max_tris_per_prop": 20000,
        "hero_rho_min": 1200.0,
        "hero_rho_max": 12000.0,
        "cad_rho_max": 16000.0,
        "min_n_eff": 24,
        "max_razor_ratio": 0.22,
        "max_spread_ratio": 10.0,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
    },
}


def normalize_detail_tier(detail_tier: str | None = None, *, high_poly: bool = False) -> str:
    """Resolve a validated detail tier (`low`, `standard`, `high`, `ultra`).

    When `detail_tier` is omitted (`None` or empty), defaults to `"high"` if `high_poly` is True,
    otherwise `"standard"`. Explicit tier selections are always preserved so Detail Tier and
    High-Poly Uncapped coexist cleanly.
    """
    raw = str(detail_tier or "").strip().lower()
    if raw in DETAIL_TIER_PRESETS:
        return raw
    return "high" if high_poly else DEFAULT_DETAIL_TIER


def normalize_detail_overrides(raw: dict[str, Any] | list[str] | str | None) -> dict[str, int]:
    """Parse optional per-category segment overrides from dict, JSON string, or `'k=v'` list/string."""
    if not raw:
        return {}
    parsed: dict[str, Any] = {}
    if isinstance(raw, dict):
        parsed = dict(raw)
    elif isinstance(raw, str):
        s = raw.strip()
        if not s:
            return {}
        if s.startswith("{"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    parsed = obj
            except Exception:
                parsed = {}
        if not parsed:
            for token in re.split(r"[\r\n,;]+", s):
                if "=" in token:
                    k, v = token.split("=", 1)
                    parsed[k.strip()] = v.strip()
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, str) and "=" in item:
                k, v = item.split("=", 1)
                parsed[k.strip()] = v.strip()

    clean: dict[str, int] = {}
    for k, v in parsed.items():
        key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(k).strip().lower()).strip("_")
        if not key:
            continue
        try:
            segs = int(round(float(v)))
        except (TypeError, ValueError):
            continue
        if segs > 0:
            clean[key] = max(4, min(128, segs))
    return clean

ORTHO_VIEWS = {"ortho_side", "ortho_front", "ortho_back", "ortho_top", "side", "front", "back", "top"}
PERSPECTIVE_VIEWS = {"hero", "street_view", "quarter_left", "quarter_right", "closeup", "aerial", "interior", "photo"}

# Default perspective camera presets (azimuth_deg: 0=+Y front, 90=+X right; elevation_deg; lens_mm)
DEFAULT_CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    "hero": {"lens_mm": 50.0, "azimuth_deg": 40.0, "elevation_deg": 20.0, "distance_scale": 1.15},
    "street_view": {"lens_mm": 28.0, "azimuth_deg": 32.0, "elevation_deg": 4.0, "eye_height_m": 1.65, "distance_scale": 1.18},
    "quarter_left": {"lens_mm": 35.0, "azimuth_deg": -45.0, "elevation_deg": 14.0, "distance_scale": 1.15},
    "quarter_right": {"lens_mm": 35.0, "azimuth_deg": 45.0, "elevation_deg": 14.0, "distance_scale": 1.15},
    "closeup": {"lens_mm": 55.0, "azimuth_deg": 18.0, "elevation_deg": 10.0, "distance_scale": 0.72},
    "aerial": {"lens_mm": 35.0, "azimuth_deg": 38.0, "elevation_deg": 48.0, "distance_scale": 1.25},
    "interior": {"lens_mm": 24.0, "azimuth_deg": 0.0, "elevation_deg": 5.0, "eye_height_m": 1.60, "distance_scale": 0.85},
    "side_profile": {"lens_mm": 85.0, "azimuth_deg": 90.0, "elevation_deg": 0.0, "distance_scale": 1.12},
    "front_persp": {"lens_mm": 65.0, "azimuth_deg": 0.0, "elevation_deg": 4.0, "distance_scale": 1.15},
    "top_persp": {"lens_mm": 65.0, "azimuth_deg": 0.0, "elevation_deg": 82.0, "distance_scale": 1.15},
    "photo": {"lens_mm": 35.0, "azimuth_deg": 35.0, "elevation_deg": 16.0, "distance_scale": 1.15},
}


def classify_reference_view(filename: str, explicit_view: str = "auto", explicit_projection: str = "auto") -> tuple[str, str]:
    """Infer `(view, projection)` where `projection` is `'perspective'` or `'ortho_blueprint'`.

    Only classifies as `ortho_blueprint` when explicitly requested or when the filename clearly
    indicates an orthographic elevation/blueprint (avoiding false ortho grids on real photos!).
    """
    low = Path(filename).stem.lower()
    ev = (explicit_view or "auto").strip().lower()
    ep = (explicit_projection or "auto").strip().lower()

    if ev != "auto":
        view = ev
    elif any(k in low for k in ("street", "streetview", "gsv", "curb", "corner", "facade")):
        view = "street_view"
    elif any(k in low for k in ("aerial", "drone", "bird", "satellite")):
        view = "aerial"
    elif any(k in low for k in ("close", "detail", "macro", "door", "sign", "trim")):
        view = "closeup"
    elif any(k in low for k in ("interior", "inside", "lobby", "cockpit")):
        view = "interior"
    elif any(k in low for k in ("ortho_top", "blueprint_top", "top_plan", "floorplan", "plan_view")):
        view = "ortho_top"
    elif any(k in low for k in ("ortho_front", "blueprint_front", "front_elevation", "front_ortho")):
        view = "ortho_front"
    elif any(k in low for k in ("ortho_back", "blueprint_back", "rear_elevation", "back_ortho")):
        view = "ortho_back"
    elif any(k in low for k in ("ortho_side", "blueprint_side", "side_elevation", "side_ortho", "profile_blueprint")):
        view = "ortho_side"
    elif any(k in low for k in ("blueprint", "ortho", "elevation")):
        if "front" in low:
            view = "ortho_front"
        elif "back" in low or "rear" in low:
            view = "ortho_back"
        elif "top" in low or "plan" in low:
            view = "ortho_top"
        else:
            view = "ortho_side"
    elif "side" in low or "profile" in low:
        # Real photographed side/profile shots are ALWAYS perspective unless explicitly tagged ortho/blueprint!
        view = "side_profile"
    elif "front" in low:
        view = "front_persp"
    elif "top" in low:
        view = "top_persp"
    else:
        # Default real photos, pasted screenshots, and multi-angle captures to perspective!
        view = "hero"

    if ep in ("perspective", "ortho_blueprint"):
        proj = ep
    elif ep == "ortho":
        proj = "ortho_blueprint"
    elif view in ORTHO_VIEWS:
        proj = "ortho_blueprint"
    else:
        proj = "perspective"

    return view, proj


def default_camera_for_reference(view: str, projection: str, lens_mm: float | None = None) -> dict[str, Any]:
    """Return default camera specification for a reference image."""
    if projection == "ortho_blueprint":
        axis_map = {
            "ortho_front": "front",
            "front": "front",
            "ortho_back": "back",
            "back": "back",
            "ortho_top": "top",
            "top": "top",
            "ortho_side": "side",
            "side": "side",
        }
        return {"type": "ORTHO", "ortho_axis": axis_map.get(view, "side")}

    preset = dict(DEFAULT_CAMERA_PRESETS.get(view, DEFAULT_CAMERA_PRESETS["hero"]))
    preset["type"] = "PERSP"
    if lens_mm is not None and lens_mm > 0:
        preset["lens_mm"] = round(float(lens_mm), 1)
    return preset


def classify_asset_kind(
    name_or_prompt: str,
    *,
    explicit_kind: str | None = None,
    explicit_subcategory: str | None = None,
) -> tuple[str, str]:
    """Classify `(kind, subcategory)` without ever silently falling back to `boat` (`18.0 m`).

    Unknown slugs/prompts default safely to `('prop', 'furniture')` unless an explicit `kind` or
    clear domain keywords indicate `building`, `ugc`, `cad`, `vehicle`/`boat`, or `organic`/`fish`.
    """
    raw_kind = str(explicit_kind or "").strip().lower()
    if raw_kind and raw_kind != "auto":
        meth = resolve_methodology(raw_kind, subcategory=explicit_subcategory, prompt=name_or_prompt)
        return raw_kind if raw_kind in VALID_KINDS else meth.kind, meth.subcategory

    low = f" {str(name_or_prompt or '').lower()} "
    if any(k in low for k in ("retexture", "resurface", "re-unwrap", "reunwrap", "uv unwrap", "engrave existing", "texture existing", "in-place texture", "in place texture")):
        meth = resolve_methodology("retexture", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return "retexture", meth.subcategory
    if any(k in low for k in ("hat", "cap", "helmet", "beanie", "fedora", "ugc", "hair", "pauldron", "backpack", "wings", "glasses", "mask", "collar", "scarf", "waist")):
        meth = resolve_methodology("ugc", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return "ugc", meth.subcategory
    if any(
        k in low
        for k in (
            "weapon",
            "firearm",
            "submachine",
            " smg",
            "smg ",
            "pdw",
            "rifle",
            "carbine",
            "pistol",
            "handgun",
            "sidearm",
            "revolver",
            "shotgun",
            "sniper",
            "gun",
            "cmp9",
            "mp5",
            "mp7",
            "ar15",
            "ar-15",
            "ak47",
            "suppressor",
            "blaster",
            "bayonet",
            "dagger",
            "combat knife",
        )
    ):
        meth = resolve_methodology("weapon", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return "weapon", meth.subcategory
    if any(k in low for k in ("building", "arch", "cafe", "bistro", "store", "supermarket", "shop", "garage", "warehouse", "memorial", "cairn", "monument", "house", "villa", "restaurant", "hotel")):
        meth = resolve_methodology("building", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return "building", meth.subcategory
    if any(k in low for k in ("cad", "bracket", "rotor", "caliper", "flange", "valve", "gear", "instrument")):
        meth = resolve_methodology("cad", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return "cad", meth.subcategory
    if any(k in low for k in ("boat", "yacht", "rib", "cruiser", "vessel", "ship", "car", "truck", "sedan", "plane", "jet", "aircraft", "helicopter")):
        meth = resolve_methodology("vehicle", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return ("boat" if meth.subcategory == "marine_boat" else "vehicle"), meth.subcategory
    if any(k in low for k in ("fish", "snapper", "mahi", "tuna", "shark", "whale", "creature", "animal", "tree", "palm")):
        meth = resolve_methodology("organic", subcategory=explicit_subcategory, prompt=name_or_prompt)
        return ("fish" if meth.subcategory == "fish_marine" else "organic"), meth.subcategory

    meth = resolve_methodology("prop", subcategory=explicit_subcategory, prompt=name_or_prompt)
    return "prop", meth.subcategory


def analyze_reference_image(
    img_path: str | Path,
    *,
    view: str = "auto",
    projection: str = "auto",
    lens_mm: float | None = None,
    camera: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract dimensions, foreground-segmented aspect ratio, foreground-only palette & camera metadata."""
    p = Path(img_path)
    with Image.open(p) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
        seg = segment_foreground_mask(rgba)

    subj_aspect = seg["subject_aspect_w_over_h"]
    hex_colors = list(seg.get("dominant_palette") or ["#12687A", "#E8B914", "#EEF2EB", "#1E293B"])

    resolved_view, resolved_proj = classify_reference_view(p.name, explicit_view=view, explicit_projection=projection)
    cam_spec = default_camera_for_reference(resolved_view, resolved_proj, lens_mm=lens_mm)
    if isinstance(camera, dict):
        cam_spec.update({k: v for k, v in camera.items() if v is not None})

    pal_dict = seg.get("palette_hex") or {}
    return {
        "filename": p.name,
        "path": str(p.resolve()),
        "view": resolved_view,
        "projection": resolved_proj,
        "camera": cam_spec,
        "width_px": w,
        "height_px": h,
        "segmentation_mode": seg.get("segmentation_mode", "outdoor_perspective"),
        "foreground_bbox": list(seg.get("bbox") or [0, 0, w, h]),
        "subject_aspect_w_over_h": subj_aspect,
        "raw_bbox_aspect_w_over_h": seg.get("raw_bbox_aspect_w_over_h"),
        "palette_swatches": {
            "mean": pal_dict.get("mean"),
            "p25": pal_dict.get("p25"),
            "p75": pal_dict.get("p75"),
        },
        "dominant_palette": hex_colors,
    }


def save_uploaded_reference(
    asset_dir: Path,
    filename: str,
    data_url_or_bytes: str | bytes,
    *,
    view: str = "auto",
    projection: str = "auto",
    lens_mm: float | None = None,
    camera: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save a base64 data-URL or raw bytes into `<asset_dir>/references/` and analyze it."""
    ref_dir = asset_dir / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)

    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.basename(filename)) or "reference.png"
    if view != "auto" and view not in safe_name.lower():
        stem, ext = os.path.splitext(safe_name)
        safe_name = f"ref_{view}_{stem}{ext or '.png'}"

    dst = ref_dir / safe_name
    if isinstance(data_url_or_bytes, str):
        raw_b64 = data_url_or_bytes.split(",", 1)[-1] if "," in data_url_or_bytes else data_url_or_bytes
        raw = base64.b64decode(raw_b64)
    else:
        raw = data_url_or_bytes

    dst.write_bytes(raw)
    with Image.open(dst) as im:
        if dst.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            png_dst = dst.with_suffix(".png")
            im.convert("RGBA").save(png_dst, format="PNG")
            dst.unlink(missing_ok=True)
            dst = png_dst

    return analyze_reference_image(dst, view=view, projection=projection, lens_mm=lens_mm, camera=camera)


def stage_local_reference_files(
    asset_dir: Path,
    file_paths: list[str],
    *,
    view: str = "auto",
    projection: str = "auto",
    lens_mm: float | None = None,
) -> list[dict[str, Any]]:
    """Copy local reference image files into `<asset_dir>/references/` and analyze them."""
    ref_dir = asset_dir / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for fp in file_paths:
        src = Path(fp)
        if not src.is_file():
            continue
        dst = ref_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        results.append(analyze_reference_image(dst, view=view, projection=projection, lens_mm=lens_mm))
    return results


_WEB_REF_USER_AGENT = "VelumForge/3.2 (3D Asset Reference Fetcher; https://github.com/velumix/velum-forge)"
_VALID_IMAGE_MIMES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _dhash_hex(pil_img: Image.Image) -> str:
    """Compute a 64-bit difference perceptual hash (`dhash`) for near-duplicate photo rejection."""
    gray = pil_img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    arr = np.asarray(gray, dtype=np.int16)
    bits = (arr[:, 1:] > arr[:, :-1]).ravel()
    val = 0
    for b in bits:
        val = (val << 1) | int(bool(b))
    return f"{val:016x}"


def _fetch_url_bytes(url: str, *, timeout: int = 25, max_bytes: int = 25 * 1024 * 1024) -> tuple[bytes, str]:
    """Download URL bytes with safe User-Agent, returning `(raw_bytes, content_type)`."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _WEB_REF_USER_AGENT,
            "Accept": "image/jpeg,image/png,image/webp,application/json;q=0.9,*/*;q=0.5",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        if status is not None and int(status) >= 400:
            raise urllib.error.HTTPError(url, int(status), f"HTTP {status}", resp.headers, None)
        ctype = str(resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = resp.read(65536)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ValueError(f"Response exceeded {max_bytes} bytes limit")
            chunks.append(buf)
    return b"".join(chunks), ctype


def _query_wikimedia_commons_images(
    query: str,
    *,
    limit: int = 12,
    min_short_edge: int = 640,
    timeout: int = 20,
) -> list[dict[str, Any]]:
    """Query Wikimedia Commons public MediaWiki API (zero API key, licensed photography)."""
    q = str(query or "").strip()
    if not q:
        return []
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": q,
            "gsrlimit": str(max(4, min(30, int(limit) * 2))),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
        }
    )
    api_url = f"https://commons.wikimedia.org/w/api.php?{params}"
    raw, _ctype = _fetch_url_bytes(api_url, timeout=timeout, max_bytes=4 * 1024 * 1024)
    payload = json.loads(raw.decode("utf-8", errors="replace"))
    pages = ((payload.get("query") or {}).get("pages") or {})
    out: list[dict[str, Any]] = []
    for page in sorted(pages.values(), key=lambda p: int(p.get("index") or 9999)):
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        ii = infos[0]
        mime = str(ii.get("mime") or "").lower()
        if mime not in _VALID_IMAGE_MIMES:
            continue
        w = int(ii.get("width") or 0)
        h = int(ii.get("height") or 0)
        if min(w, h) < int(min_short_edge):
            continue
        url = str(ii.get("url") or "").strip()
        if not url:
            continue
        extmeta = ii.get("extmetadata") or {}
        lic = str(((extmeta.get("LicenseShortName") or {}).get("value")) or "Wikimedia Commons").strip()
        lic = re.sub(r"<[^>]+>", "", lic).strip()
        title = str(page.get("title") or "").replace("File:", "").strip()
        out.append(
            {
                "url": url,
                "title": title,
                "width": w,
                "height": h,
                "mime": mime,
                "license": lic or "Wikimedia Commons",
                "provider": "wikimedia_commons",
            }
        )
        if len(out) >= limit:
            break
    return out


def _validate_image_bytes(
    raw: bytes,
    *,
    content_type: str = "",
    min_short_edge: int = 320,
) -> tuple[Image.Image, str, tuple[int, int]]:
    """Reject HTML/404 payloads & corrupt files; decode via Pillow and enforce minimum dimensions."""
    if not raw or len(raw) < 64:
        raise ValueError("Empty or truncated image payload")
    head = raw[:512].lstrip().lower()
    if (
        "text/html" in content_type
        or "application/json" in content_type
        or head.startswith((b"<!doctype html", b"<html", b"<head", b"<?xml", b"{"))
    ):
        raise ValueError(f"Rejected non-image response (content_type={content_type or 'html/xml/json'})")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception as exc:
        raise ValueError(f"Invalid/corrupt image data: {exc}") from exc
    w, h = im.size
    if min(w, h) < int(min_short_edge):
        raise ValueError(f"Image too small ({w}x{h}px < {min_short_edge}px short-edge minimum)")
    fmt = str(im.format or "PNG").upper()
    ext = ".jpg" if fmt in ("JPEG", "JPG") else (".webp" if fmt == "WEBP" else ".png")
    return im, ext, (int(w), int(h))


def _update_reference_manifest_and_dossier(
    asset_dir: Path,
    entries: list[dict[str, Any]],
    *,
    query: str = "",
    kind: str = "",
    part_refs: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Write/merge `references/reference_manifest.json` and `references/reference_dossier.json`."""
    ref_dir = asset_dir / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()

    manifest_path = ref_dir / "reference_manifest.json"
    prev_man: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            prev_man = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except Exception:
            prev_man = {}

    merged_items: list[dict[str, Any]] = list(prev_man.get("references") or [])
    by_sha = {str(it.get("sha256") or ""): i for i, it in enumerate(merged_items) if it.get("sha256")}
    by_path = {str(it.get("path") or "").lower(): i for i, it in enumerate(merged_items) if it.get("path")}
    for ent in entries:
        sha = str(ent.get("sha256") or "")
        pth = str(ent.get("path") or "").lower()
        idx = by_sha.get(sha) if sha else None
        if idx is None and pth:
            idx = by_path.get(pth)
        if idx is not None:
            merged_items[idx] = {**merged_items[idx], **ent}
        else:
            merged_items.append(dict(ent))
            new_i = len(merged_items) - 1
            if sha:
                by_sha[sha] = new_i
            if pth:
                by_path[pth] = new_i

    queries_hist = list(prev_man.get("queries") or [])
    if query and query not in queries_hist:
        queries_hist.append(query)

    manifest_doc = {
        "schema": "velum-forge/reference-manifest/v3.2",
        "asset_dir": str(asset_dir.resolve()),
        "kind": kind or prev_man.get("kind") or "",
        "updated_at": now_iso,
        "queries": queries_hist,
        "count": len(merged_items),
        "references": merged_items,
    }
    manifest_path.write_text(json.dumps(manifest_doc, indent=2), encoding="utf-8")

    dossier_path = ref_dir / "reference_dossier.json"
    prev_dos: dict[str, Any] = {}
    if dossier_path.is_file():
        try:
            prev_dos = json.loads(dossier_path.read_text(encoding="utf-8-sig"))
        except Exception:
            prev_dos = {}

    merged_parts = dict(prev_dos.get("part_refs") or {})
    if isinstance(part_refs, dict):
        merged_parts.update(part_refs)
    dossier_doc = {
        "schema": "velum-forge/reference-dossier/v3.2",
        "asset_dir": str(asset_dir.resolve()),
        "kind": kind or prev_dos.get("kind") or "",
        "updated_at": now_iso,
        "reference_count": len(merged_items),
        "references": merged_items,
        "part_refs": merged_parts,
        "part_references": list(prev_dos.get("part_references") or []),
    }
    dossier_path.write_text(json.dumps(dossier_doc, indent=2), encoding="utf-8")
    return manifest_path, dossier_path


def add_references_from_web_research(
    asset_dir: str | Path,
    query: str = "",
    *,
    count: int = 6,
    ref_urls: list[str] | None = None,
    views: list[str] | None = None,
    kind: str | None = None,
    projection: str = "auto",
    lens_mm: float | None = None,
    min_short_edge: int = 640,
    timeout: int = 25,
    fetcher: Any = None,
    searcher: Any = None,
) -> dict[str, Any]:
    """Discover, download, validate, SHA-256/dhash deduplicate, and stage real-world photo references.

    - Supports direct image URLs (`ref_urls`) and/or Wikimedia Commons API search (`query`).
    - Rejects HTML/404/broken files and undersized images (`< min_short_edge`).
    - Saves verified files into `<asset_dir>/references/real_photos/` (and mirrors staged metadata
      into `asset_spec.json["references"]`, `references/reference_manifest.json`, and
      `references/reference_dossier.json`).
    - Never bypasses CAPTCHAs or anti-bot gates.
    """
    ad = Path(asset_dir).resolve()
    ref_dir = ad / "references"
    real_dir = ref_dir / "real_photos"
    real_dir.mkdir(parents=True, exist_ok=True)

    max_count = max(1, min(24, int(count)))
    fetch_fn = fetcher or _fetch_url_bytes
    search_fn = searcher or _query_wikimedia_commons_images
    view_cycle = [v.strip() for v in (views or []) if str(v).strip()] or ["hero", "3q", "interior_hero", "macro_detail"]

    candidates: list[dict[str, Any]] = []
    for u in normalize_reference_urls(ref_urls):
        candidates.append(
            {
                "url": u,
                "title": Path(urllib.parse.urlparse(u).path).stem or "web_ref",
                "license": "direct_url",
                "provider": "direct_url",
            }
        )

    search_error: str | None = None
    if str(query or "").strip() and len(candidates) < max_count:
        need = max_count - len(candidates) + 4
        try:
            found = search_fn(
                str(query).strip(),
                limit=need,
                min_short_edge=min_short_edge,
                timeout=timeout,
            )
            candidates.extend(found or [])
        except Exception as exc:
            search_error = str(exc)

    # Seed deduplication tables from any already-staged real_photos or reference_manifest.json
    seen_sha: set[str] = set()
    seen_dhash: set[str] = set()
    existing_idx = 0
    for existing_img in sorted(real_dir.glob("*")):
        if existing_img.is_file() and existing_img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            existing_idx += 1
            try:
                raw_ex = existing_img.read_bytes()
                seen_sha.add(hashlib.sha256(raw_ex).hexdigest())
                with Image.open(existing_img) as im_ex:
                    seen_dhash.add(_dhash_hex(im_ex))
            except Exception:
                pass

    staged: list[dict[str, Any]] = []
    manifest_entries: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()

    for cand in candidates:
        if len(staged) >= max_count:
            break
        url = str(cand.get("url") or "").strip()
        if not url:
            continue
        try:
            raw_bytes, ctype = fetch_fn(url, timeout=timeout)
            sha = hashlib.sha256(raw_bytes).hexdigest()
            if sha in seen_sha:
                rejected.append({"url": url, "reason": f"duplicate sha256 ({sha[:12]})"})
                continue
            im, ext, (w, h) = _validate_image_bytes(
                raw_bytes, content_type=ctype, min_short_edge=min_short_edge
            )
            dh = _dhash_hex(im)
            if dh in seen_dhash:
                rejected.append({"url": url, "reason": f"duplicate perceptual hash ({dh})"})
                continue

            existing_idx += 1
            v_tag = view_cycle[(len(staged)) % len(view_cycle)]
            safe_v = re.sub(r"[^a-zA-Z0-9_-]+", "_", v_tag).strip("_") or "hero"
            fname = f"ref_{existing_idx:02d}_{safe_v}{ext}"
            dst = real_dir / fname
            if ext == ".webp":
                dst = dst.with_suffix(".png")
                im.convert("RGB").save(dst, format="PNG")
            else:
                dst.write_bytes(raw_bytes)

            seen_sha.add(sha)
            seen_dhash.add(dh)

            explicit_v = safe_v if safe_v in (ORTHO_VIEWS | PERSPECTIVE_VIEWS | {"side_profile", "front_persp", "top_persp"}) else "auto"
            meta = analyze_reference_image(dst, view=explicit_v, projection=projection, lens_mm=lens_mm)
            meta["source_type"] = "web_photo"
            meta["source_url"] = url
            meta["provider"] = str(cand.get("provider") or "web_research")
            meta["license"] = str(cand.get("license") or "unknown")
            meta["retrieved_at"] = now_iso
            meta["sha256"] = sha
            meta["dhash"] = dh
            meta["tags"] = sorted({t for t in (safe_v, str(kind or "").strip().lower(), "real_photo") if t})
            staged.append(meta)
            manifest_entries.append(
                {
                    "filename": dst.name,
                    "path": str(dst.resolve()),
                    "rel_path": f"references/real_photos/{dst.name}",
                    "source_type": "web_photo",
                    "source_url": url,
                    "provider": meta["provider"],
                    "license": meta["license"],
                    "retrieved_at": now_iso,
                    "width_px": w,
                    "height_px": h,
                    "sha256": sha,
                    "dhash": dh,
                    "view": meta["view"],
                    "projection": meta["projection"],
                    "tags": meta["tags"],
                }
            )
        except Exception as exc:
            rejected.append({"url": url, "reason": str(exc)})

    manifest_path, dossier_path = _update_reference_manifest_and_dossier(
        ad,
        manifest_entries,
        query=str(query or "").strip(),
        kind=str(kind or "").strip(),
    )
    if staged:
        sync_references_into_spec(ad, staged)

    return {
        "ok": len(staged) > 0,
        "asset_dir": str(ad),
        "query": str(query or "").strip(),
        "count": len(staged),
        "staged": staged,
        "rejected": rejected,
        "search_error": search_error,
        "real_photos_dir": str(real_dir.resolve()),
        "manifest_path": str(manifest_path.resolve()),
        "dossier_path": str(dossier_path.resolve()),
    }


# Spec alias matching forge_audit_spec.md Section 2.2.1
discover_and_stage_web_references = add_references_from_web_research


def sync_references_into_spec(asset_dir: Path, added_refs: list[dict[str, Any]]) -> Path | None:
    """Append newly staged references into `<asset_dir>/asset_spec.json` if it exists."""
    spec_path = asset_dir / "asset_spec.json"
    if not spec_path.is_file():
        return None
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None

    existing = list(spec.get("references") or [])
    by_path = {str(r.get("path", "")).lower(): idx for idx, r in enumerate(existing)}
    by_name = {Path(str(r.get("path", "") or r.get("filename", ""))).name.lower(): idx for idx, r in enumerate(existing)}
    for r in added_refs:
        key = str(r.get("path", "")).lower()
        name_key = Path(str(r.get("path", "") or r.get("filename", ""))).name.lower()
        idx_match = by_path.get(key)
        if idx_match is None and name_key:
            idx_match = by_name.get(name_key)
        if idx_match is not None:
            prev = dict(existing[idx_match])
            merged = dict(prev)
            merged.update(r)
            # Preserve manually solved camera pose, custom per-ref loadout_parts, part_offsets & explicit role!
            for keep_k in ("camera", "loadout_parts", "part_offsets", "role", "view", "projection", "notes"):
                if prev.get(keep_k) is not None and prev.get(keep_k) != "" and prev.get(keep_k) != {}:
                    if keep_k == "camera" and isinstance(prev.get("camera"), dict) and prev["camera"].get("azimuth_deg") is not None:
                        merged["camera"] = prev["camera"]
                    elif keep_k != "camera":
                        merged[keep_k] = prev[keep_k]
            if not merged.get("role") and r.get("suggested_role"):
                merged["role"] = r["suggested_role"]
            existing[idx_match] = merged
        else:
            new_r = dict(r)
            if not new_r.get("role") and new_r.get("suggested_role"):
                new_r["role"] = new_r["suggested_role"]
            existing.append(new_r)

    merged_palette: list[str] = list(spec.get("extracted_palette") or [])
    for r in existing:
        for hx in r.get("dominant_palette", []):
            if hx not in merged_palette:
                merged_palette.append(hx)

    spec["references"] = existing
    spec["extracted_palette"] = merged_palette[:6] or ["#0E7490", "#EAB308", "#F1F5F9", "#1E293B"]
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return spec_path


def normalize_reference_urls(raw_urls: list[str] | str | None) -> list[str]:
    """Clean and deduplicate optional reference URLs (Google Maps, Street View, official website, spec sheets)."""
    if not raw_urls:
        return []
    items: list[str] = []
    if isinstance(raw_urls, str):
        items = re.split(r"[\r\n,]+", raw_urls)
    else:
        for entry in raw_urls:
            if entry is not None:
                items.extend(re.split(r"[\r\n]+", str(entry)))
    clean: list[str] = []
    seen: set[str] = set()
    for it in items:
        u = it.strip()
        if not u:
            continue
        key = u.lower()
        if key not in seen:
            seen.add(key)
            clean.append(u)
    return clean


def write_asset_spec(
    asset_dir: Path,
    *,
    slug: str,
    title: str,
    kind: str,
    prompt: str,
    subcategory: str | None = None,
    ugc_type: str | None = None,
    scale_mode: str | None = None,
    length_m: float | None = None,
    profile: str = "auto",
    bake_res: int | None = None,
    variants_count: int | None = None,
    rate_to_ten: bool | None = None,
    high_poly_uncapped: bool = False,
    include_botanics: bool = False,
    include_roads: bool = False,
    generate_lods: bool = False,
    generate_variants: bool = False,
    detail_tier: str | None = None,
    detail_overrides: dict[str, Any] | list[str] | str | None = None,
    references: list[dict[str, Any]] | None = None,
    reference_urls: list[str] | str | None = None,
    allow_web_research: bool = False,
    ortho_blueprint_grid: bool = False,
    review_loop: dict[str, Any] | None = None,
    source_blend: str | None = None,
    target_object: str | None = None,
    in_place: bool = True,
    textures_out_dir: str | None = None,
) -> Path:
    """Write `<asset_dir>/asset_spec.json` — the single source of truth read by Velum Forge & AI agents."""
    hp_on = bool(high_poly_uncapped)
    bot_on = bool(include_botanics)
    roads_on = bool(include_roads)
    lods_on = bool(generate_lods)
    variants_on = bool(generate_variants)
    resolved_tier = normalize_detail_tier(detail_tier, high_poly=hp_on)
    clean_overrides = normalize_detail_overrides(detail_overrides)
    resolved_variants_count = int(variants_count) if variants_count is not None else (4 if variants_on else 1)

    c_kind = canonical_kind(kind)
    sub_hint = subcategory or (ugc_type if c_kind == "ugc" else None)
    methodology = resolve_methodology(kind, subcategory=sub_hint, prompt=prompt)
    resolved_subcategory = methodology.subcategory
    resolved_ugc_type = (ugc_type or resolved_subcategory) if c_kind == "ugc" else None
    resolved_scale_mode = normalize_scale_mode(scale_mode, default=DEFAULT_SCALE_MODE)

    if length_m is None:
        resolved_length_m = 0.35 if c_kind == "ugc" else DEFAULT_KIND_LENGTHS.get(kind, 1.20)
    else:
        resolved_length_m = float(length_m)

    if bake_res is None:
        resolved_bake_res = methodology.default_bake_res if c_kind in ("ugc", "retexture") else 2048
    else:
        resolved_bake_res = int(bake_res)

    clean_urls = normalize_reference_urls(reference_urls)
    web_research_on = bool(allow_web_research or clean_urls)
    if profile == "auto":
        if c_kind == "ugc":
            resolved_profile = "roblox-ugc"
        elif hp_on or kind in ("building", "arch") or c_kind == "building":
            resolved_profile = "game"
        else:
            resolved_profile = methodology.qa_profile or "roblox"
    else:
        resolved_profile = profile

    if hp_on:
        qa_max_tris = 0
    elif resolved_profile == "roblox-ugc" or c_kind == "ugc":
        qa_max_tris = 4000
    else:
        qa_max_tris = 300000
    refs = [dict(r) for r in (references or [])]
    # Spread default azimuths automatically when multiple perspective photos share the same default angle
    spread_az = [32.0, 0.0, -32.0, 145.0, -145.0, 62.0, -62.0, 180.0]
    seen_persp = 0
    for r in refs:
        if r.get("projection") == "perspective":
            cam = dict(r.get("camera") or {})
            if "location" not in cam and not cam.get("custom_azimuth"):
                if seen_persp > 0:
                    cam["azimuth_deg"] = spread_az[seen_persp % len(spread_az)]
                    r["camera"] = cam
            seen_persp += 1
    merged_palette: list[str] = []
    for r in refs:
        for hx in r.get("dominant_palette", []):
            if hx not in merged_palette:
                merged_palette.append(hx)

    has_ortho = any(r.get("projection") == "ortho_blueprint" for r in refs)
    raw_review = dict(review_loop) if isinstance(review_loop, dict) else {}
    if rate_to_ten is True and raw_review.get("enabled") is not False:
        raw_review.setdefault("enabled", True)
    review_cfg = normalize_review_config(raw_review or None)

    qa_cmd = f'vforge qa "{asset_dir / f"build_{slug}.py"}" --profile {resolved_profile}'
    if hp_on:
        qa_cmd += " --high-poly --max-tris 0"
    elif resolved_profile == "roblox-ugc":
        qa_cmd += " --max-tris 4000"
    elif resolved_profile == "game":
        qa_cmd += " --max-tris 300000"
    qa_cmd += f" --forward-axis +Y --detail-tier {resolved_tier}"
    if ortho_blueprint_grid and has_ortho:
        qa_cmd += " --ortho-grid"
    if review_cfg["enabled"]:
        qa_cmd += " --snapshot-iteration"

    bake_cmd = f'vforge bake "{asset_dir / "bake_lod_variants.py"}"'
    if lods_on:
        bake_cmd += " --lods"
    if variants_on:
        bake_cmd += " --variants"

    retex_run_cmd = None
    if c_kind == "retexture":
        src_b = str(Path(source_blend).resolve()) if source_blend else "<path/to/source.blend>"
        obj_flag = f' --object "{target_object}"' if target_object else ""
        ip_flag = " --in-place" if in_place else " --no-in-place"
        retex_run_cmd = f'vforge run "{asset_dir / f"retexture_{slug}.py"}" --blend "{src_b}" --{obj_flag}{ip_flag}'

    spec = {
        "schema": "velum-forge/asset-spec/v2",
        "slug": slug,
        "title": title,
        "kind": kind,
        "subcategory": resolved_subcategory,
        "ugc_type": resolved_ugc_type,
        "scale_mode": resolved_scale_mode,
        "prompt": prompt,
        "target_length_m": float(resolved_length_m),
        "qa_profile": resolved_profile,
        "high_poly_uncapped": hp_on,
        "qa_max_tris": qa_max_tris,
        "include_botanics": bot_on,
        "include_roads": roads_on,
        "generate_lods": lods_on,
        "generate_variants": variants_on,
        "detail_tier": resolved_tier,
        "detail_overrides": clean_overrides,
        "detail_tier_preset": dict(DETAIL_TIER_PRESETS[resolved_tier]),
        "allow_web_research": web_research_on,
        "reference_urls": clean_urls,
        "bake_res": int(resolved_bake_res),
        "variants_count": resolved_variants_count,
        "ortho_blueprint_grid": bool(ortho_blueprint_grid and has_ortho),
        "rate_to_ten": bool(review_cfg["enabled"] or (rate_to_ten is True)),
        "review_loop": review_cfg,
        "extracted_palette": merged_palette[:6] or ["#0E7490", "#EAB308", "#F1F5F9", "#1E293B"],
        "references": refs,
        "workflow_commands": {
            "analyze_ref": f'vforge analyze-ref "{asset_dir}"',
            "asset_brief": f'vforge brief "{asset_dir}" --write-brief',
            "qa_fast": f"{qa_cmd} --fast",
            "qa": qa_cmd,
            "bake": bake_cmd,
            "verify_export": f'vforge verify-export "{asset_dir}"',
            "review_status": f'vforge review status "{asset_dir}"',
            "review_prompt": f'vforge review prompt "{asset_dir}"',
        },
    }
    if c_kind == "retexture":
        spec["retexture"] = {
            "source_blend": str(Path(source_blend).resolve()) if source_blend else "",
            "target_object": str(target_object or ""),
            "in_place": bool(in_place),
            "preserve_project_settings": True,
            "backup_before_save": True,
            "textures_out_dir": str(Path(textures_out_dir).resolve()) if textures_out_dir else "",
        }
        spec["workflow_commands"]["retexture_run"] = retex_run_cmd
    spec_path = asset_dir / "asset_spec.json"
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return spec_path
