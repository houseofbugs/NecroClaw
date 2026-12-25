#!/usr/bin/env python3
"""Generate seamless 2048x2048 (2K) PBR JPEG maps + 4096x2048 equirectangular workshop panorama.

Reads photorealistic Nano Banana source images and produces:
  - <name>_albedo.jpg     (2048x2048, sRGB, zero-seam overlap-cosine tileable)
  - <name>_normal.jpg     (2048x2048, OpenGL tangent-space, circularly wrapped Sobel/Scharr)
  - <name>_roughness.jpg  (2048x2048, physically calibrated per material)
  for:
    butcher_block_maple, esd_mat_green (with crisp 2K vector TH3D metric grid overlay),
    cmu_cinderblock_wall, pegboard_brown, epoxy_concrete_floor, plush_minky_fabric
  - maker_workshop_pano.jpg (4096x2048, 360-degree seamless equirectangular 4800K DSLR HDR-look)

Usage:
  python tools/generate_2k_pbr.py [--src-dir <dir>] [--out-dir <dir>]
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = REPO_ROOT / "software" / "web3d" / "textures"
DEFAULT_SRC_DIRS = [
    Path(r"C:\Users\timot\.gemini\antigravity\brain\18e926b1-bdf5-480a-b4f3-4f56a4cb7d22"),
    Path(r"C:\Users\timot\.gemini\antigravity\brain\18e926b1-bdf5-480a-b4f3-4f56a4cb7d22\scratch\nano_src"),
]

TARGET_SIZE = 2048
PANO_W = 4096
PANO_H = 2048


# Per-material synthesis & PBR calibration parameters
MATERIAL_SPECS: dict[str, dict[str, Any]] = {
    "butcher_block_maple": {
        "structured": True,
        "flatten_strength": 0.45,
        "overlap_frac_x": 0.12,
        "overlap_frac_y": 0.12,
        "sharpen": 0.30,
        "normal_strength": 2.4,
        "normal_weights": (0.45, 0.35, 0.20),  # (fine, mid, macro)
        "rough_range": (0.28, 0.54),           # satin polyurethane varnish; pores rougher
        "invert_rough": True,                  # darker pores/seams -> higher roughness
        "neutralize_white": False,
        "esd_overlay": False,
    },
    "esd_mat_green": {
        "structured": False,
        "flatten_strength": 0.60,
        "overlap_frac_x": 0.12,
        "overlap_frac_y": 0.12,
        "sharpen": 0.18,
        "normal_strength": 1.35,
        "normal_weights": (0.65, 0.25, 0.10),
        "rough_range": (0.74, 0.88),           # matte anti-static silicone rubber
        "invert_rough": True,
        "neutralize_white": False,
        "esd_overlay": True,
    },
    "cmu_cinderblock_wall": {
        "structured": True,
        "flatten_strength": 0.52,
        "overlap_frac_x": 0.10,
        "overlap_frac_y": 0.10,
        "sharpen": 0.28,
        "normal_strength": 3.4,
        "normal_weights": (0.35, 0.35, 0.30),  # strong mortar joint + aggregate relief
        "rough_range": (0.72, 0.94),           # matte painted CMU + rough recessed mortar
        "invert_rough": True,
        "neutralize_white": False,
        "esd_overlay": False,
    },
    "pegboard_brown": {
        "structured": True,
        "flatten_strength": 0.42,
        "overlap_frac_x": 0.08,
        "overlap_frac_y": 0.08,
        "sharpen": 0.26,
        "normal_strength": 3.8,
        "normal_weights": (0.35, 0.40, 0.25),  # crisp beveled peg holes
        "rough_range": (0.58, 0.96),           # pressed tempered hardboard + dark holes
        "invert_rough": True,
        "neutralize_white": False,
        "esd_overlay": False,
    },
    "epoxy_concrete_floor": {
        "structured": False,
        "flatten_strength": 0.65,
        "overlap_frac_x": 0.12,
        "overlap_frac_y": 0.12,
        "sharpen": 0.25,
        "normal_strength": 1.65,
        "normal_weights": (0.55, 0.30, 0.15),
        "rough_range": (0.28, 0.56),           # semi-gloss speckled epoxy floor
        "invert_rough": True,
        "neutralize_white": False,
        "esd_overlay": False,
    },
    "plush_minky_fabric": {
        "structured": False,
        "flatten_strength": 0.70,
        "overlap_frac_x": 0.14,
        "overlap_frac_y": 0.14,
        "sharpen": 0.22,
        "normal_strength": 2.9,
        "normal_weights": (0.55, 0.35, 0.10),  # soft minky fleece pile fibers
        "rough_range": (0.78, 0.96),           # plush matte-velvet nap
        "invert_rough": True,
        "neutralize_white": True,              # neutral bright white so any hex tint pops!
        "esd_overlay": False,
    },
}


def find_source_image(name: str, search_dirs: list[Path]) -> Path:
    """Locate `<name>.png`/`.jpg` or newest `<name>_*.png`/`.jpg` across search directories."""
    candidates: list[Path] = []
    for d in search_dirs:
        if not d.is_dir():
            continue
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            exact = d / f"{name}{ext}"
            if exact.is_file():
                candidates.append(exact)
            for p in d.glob(f"{name}_*{ext}"):
                if p.is_file():
                    candidates.append(p)
    if not candidates:
        dirs_str = ", ".join(str(d) for d in search_dirs)
        raise FileNotFoundError(f"Could not find source image for '{name}' in: {dirs_str}")
    # Prefer v2 / newest modified file if multiple versions exist
    candidates.sort(key=lambda p: ("_v2_" in p.name, p.stat().st_mtime), reverse=True)
    return candidates[0]


def load_rgb_float(path: Path) -> np.ndarray:
    """Load image as float32 RGB in [0, 1]."""
    im = Image.open(path).convert("RGB")
    return np.asarray(im, dtype=np.float32) / 255.0


def center_crop_square(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    if h == w:
        return img
    s = min(h, w)
    y0 = (h - s) // 2
    x0 = (w - s) // 2
    return img[y0 : y0 + s, x0 : x0 + s]


def flatten_illumination(img: np.ndarray, strength: float = 0.55) -> np.ndarray:
    """Remove low-frequency lighting vignette so tiled textures have zero brightness grid."""
    if strength <= 0.0:
        return img
    h, w = img.shape[:2]
    sigma = max(48.0, min(h, w) * 0.16)
    low = cv2.GaussianBlur(img, (0, 0), sigmaX=sigma, sigmaY=sigma, borderType=cv2.BORDER_REFLECT)
    mean_rgb = img.mean(axis=(0, 1), keepdims=True)
    # Divide out slow illumination drift safely
    leveled = img * (mean_rgb / np.maximum(low, 0.08))
    out = img * (1.0 - strength) + leveled * strength
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def find_best_period(gray: np.ndarray, axis: int, min_frac: float = 0.72, max_frac: float = 0.90) -> int:
    """Find optimal tile period P along axis minimizing overlap strip mismatch (locks bricks/holes/staves!)."""
    n = gray.shape[axis]
    p_min = int(n * min_frac)
    p_max = int(n * max_frac)
    band = max(24, min(64, n - p_max))
    if band < 12 or p_max <= p_min:
        return int(n * 0.88)

    best_p = int(n * 0.86)
    best_err = float("inf")
    step = 2
    for p in range(p_min, p_max + 1, step):
        ov = min(band, n - p)
        if ov < 12:
            continue
        if axis == 1:
            a = gray[:, :ov]
            b = gray[:, p : p + ov]
        else:
            a = gray[:ov, :]
            b = gray[p : p + ov, :]
        err = float(np.mean(np.abs(a - b)))
        if err < best_err:
            best_err = err
            best_p = p
    return best_p


def cosine_overlap_wrap_1d(img: np.ndarray, period: int, overlap: int, axis: int) -> np.ndarray:
    """Zero-seam raised-cosine overlap wrap along one axis: output length == period."""
    n = img.shape[axis]
    ov = max(8, min(overlap, n - period, period // 3))
    t = np.linspace(0.0, 1.0, ov, dtype=np.float32)
    alpha = 0.5 * (1.0 - np.cos(np.pi * t))  # 0 at 0 -> 1 at ov-1, zero derivative at both ends

    if axis == 1:
        out = img[:, :period].copy()
        w = alpha[None, :, None]
        out[:, :ov] = img[:, :ov] * w + img[:, period : period + ov] * (1.0 - w)
        return out
    else:
        out = img[:period, :].copy()
        w = alpha[:, None, None]
        out[:ov, :] = img[:ov, :] * w + img[period : period + ov, :] * (1.0 - w)
        return out


def gaussian_blur_wrap(img: np.ndarray, sigma: float, horizontal_only: bool = False) -> np.ndarray:
    """Circularly-wrapped Gaussian blur (OpenCV GaussianBlur rejects BORDER_WRAP directly)."""
    pad = max(4, int(math.ceil(sigma * 3.5)))
    if horizontal_only:
        padded = cv2.copyMakeBorder(img, pad, pad, 0, 0, cv2.BORDER_REPLICATE)
        padded = cv2.copyMakeBorder(padded, 0, 0, pad, pad, cv2.BORDER_WRAP)
    else:
        padded = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_WRAP)
    blurred = cv2.GaussianBlur(padded, (0, 0), sigmaX=sigma, sigmaY=sigma, borderType=cv2.BORDER_REPLICATE)
    return blurred[pad:-pad, pad:-pad]


def scharr_wrap(field: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Circularly-wrapped Scharr gradients for 100% seamless tangent-space normal maps."""
    pad = 4
    padded = cv2.copyMakeBorder(field, pad, pad, pad, pad, cv2.BORDER_WRAP)
    gx = cv2.Scharr(padded, cv2.CV_32F, 1, 0, scale=1.0 / 32.0, borderType=cv2.BORDER_REPLICATE)
    gy = cv2.Scharr(padded, cv2.CV_32F, 0, 1, scale=1.0 / 32.0, borderType=cv2.BORDER_REPLICATE)
    return gx[pad:-pad, pad:-pad], gy[pad:-pad, pad:-pad]


def make_seamless_2k(img: np.ndarray, spec: dict[str, Any], target_size: int = TARGET_SIZE) -> np.ndarray:
    """Convert square source image to mathematically seamless 2048x2048 tile via overlap-cosine wrap."""
    sq = center_crop_square(img)
    sq = flatten_illumination(sq, strength=float(spec.get("flatten_strength", 0.55)))

    if spec.get("structured", False):
        # Auto-lock tile period to repeating grid/brick/stave structure BEFORE upscaling to 2K!
        gray = cv2.cvtColor(sq, cv2.COLOR_RGB2GRAY)
        px = find_best_period(gray, axis=1, min_frac=0.72, max_frac=0.90)
        py = find_best_period(gray, axis=0, min_frac=0.72, max_frac=0.90)
        ov_x = max(24, min(sq.shape[1] - px, int(px * float(spec.get("overlap_frac_x", 0.10)))))
        ov_y = max(24, min(sq.shape[0] - py, int(py * float(spec.get("overlap_frac_y", 0.10)))))
        wrapped = cosine_overlap_wrap_1d(sq, px, ov_x, axis=1)
        wrapped = cosine_overlap_wrap_1d(wrapped, py, ov_y, axis=0)
        out = cv2.resize(wrapped, (target_size, target_size), interpolation=cv2.INTER_LANCZOS4)
    else:
        # Upscale slightly larger than 2K then overlap-cosine wrap directly at 2K resolution
        ov_x = int(target_size * float(spec.get("overlap_frac_x", 0.12)))
        ov_y = int(target_size * float(spec.get("overlap_frac_y", 0.12)))
        up = cv2.resize(sq, (target_size + ov_x, target_size + ov_y), interpolation=cv2.INTER_LANCZOS4)
        out = cosine_overlap_wrap_1d(up, target_size, ov_x, axis=1)
        out = cosine_overlap_wrap_1d(out, target_size, ov_y, axis=0)

    # Gentle crisp detail unsharp mask (circular wrap so zero border halo!)
    sharpen = float(spec.get("sharpen", 0.25))
    if sharpen > 0.0:
        blur = gaussian_blur_wrap(out, sigma=1.25)
        out = np.clip(out + (out - blur) * sharpen, 0.0, 1.0)

    return out.astype(np.float32)


def neutralize_plush_albedo(rgb: np.ndarray) -> np.ndarray:
    """Keep rich minky nap micro-shading while balancing to bright neutral white for clean hex tinting."""
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    mean_l = float(luma.mean())
    # Lift mean to ~0.87 and gently amplify nap contrast so plush texture pops under colored tinting
    target_mean = 0.87
    lifted = target_mean + (luma - mean_l) * 1.35
    lifted = np.clip(lifted, 0.42, 0.99)
    # Blend 85% neutral grayscale + 15% original subtle warm-cool sheen
    neutral = np.stack([lifted, lifted, lifted], axis=-1)
    scaled_orig = np.clip(rgb * (target_mean / max(mean_l, 0.1)), 0.0, 1.0)
    return np.clip(neutral * 0.88 + scaled_orig * 0.12, 0.0, 1.0).astype(np.float32)


def build_height_field(rgb: np.ndarray) -> np.ndarray:
    """Extract normalized [0, 1] height proxy from albedo luminance."""
    h = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    lo, hi = np.percentile(h, [1.5, 98.5])
    if hi - lo < 1e-4:
        return np.full_like(h, 0.5, dtype=np.float32)
    return np.clip((h - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def height_to_normal_map(height: np.ndarray, strength: float, weights: tuple[float, float, float]) -> np.ndarray:
    """Compute seamless multi-scale OpenGL tangent-space normal map (flipY=true -> +Y up)."""
    w_fine, w_mid, w_macro = weights
    h_fine = height
    h_mid = gaussian_blur_wrap(height, sigma=2.4)
    h_macro = gaussian_blur_wrap(height, sigma=7.5)

    gx1, gy1 = scharr_wrap(h_fine)
    gx2, gy2 = scharr_wrap(h_mid)
    gx3, gy3 = scharr_wrap(h_macro)

    dx = (gx1 * w_fine + gx2 * w_mid + gx3 * w_macro) * strength
    dy = (gy1 * w_fine + gy2 * w_mid + gy3 * w_macro) * strength

    # OpenGL tangent space for Three.js TextureLoader (flipY=true):
    #   +X right => nx = -dH/dx_img
    #   +Y up    => ny = +dH/dy_img (since image row +y points downward = -V)
    nx = -dx
    ny = dy
    nz = np.ones_like(nx, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    out = np.empty((height.shape[0], height.shape[1], 3), dtype=np.float32)
    out[:, :, 0] = nx * 0.5 + 0.5
    out[:, :, 1] = ny * 0.5 + 0.5
    out[:, :, 2] = nz * 0.5 + 0.5
    return np.clip(out, 0.0, 1.0)


def height_to_roughness_map(height: np.ndarray, rough_range: tuple[float, float], invert: bool = True) -> np.ndarray:
    """Calibrate physical roughness map in [r_min, r_max] with subtle micro-detail."""
    r_min, r_max = rough_range
    # Combine macro height + micro variance so pores/crevices/mortar read naturally rougher
    base = (1.0 - height) if invert else height
    h_smooth = gaussian_blur_wrap(height, sigma=4.0)
    micro = np.abs(height - h_smooth) * 1.8
    r = r_min + np.clip(base * 0.82 + micro * 0.18, 0.0, 1.0) * (r_max - r_min)
    r = np.clip(r, r_min, r_max).astype(np.float32)
    return np.stack([r, r, r], axis=-1)


def _load_mono_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\consolab.ttf",
        r"C:\Windows\Fonts\CascadiaCode.ttf",
        r"C:\Windows\Fonts\lucon.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ]
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def composite_esd_metric_grid(
    albedo_f: np.ndarray,
    rough_f: np.ndarray,
    height_f: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Composite crisp 2048x2048 vector TH3D metric grid markings onto the Nano Banana ESD silicone mat."""
    size = albedo_f.shape[0]
    scale = size / 1024.0

    # Gently deepen ESD base slightly so mint-green vector grid lines pop with authentic studio clarity
    base_u8 = np.clip(albedo_f * 255.0, 0, 255).astype(np.uint8)
    base_img = Image.fromarray(base_u8, mode="RGB").convert("RGBA")

    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Ink mask (0..255) for syncing roughness (silkscreen ink slightly smoother) + subtle height bump
    ink_mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(ink_mask)

    pad = int(round(34 * scale))
    span = size - pad * 2
    cells = 96  # 960 mm / 10 mm
    step = span / cells

    # Outer inset border frame
    b_w = max(2, int(round(3 * scale)))
    draw.rectangle([pad, pad, size - pad, size - pad], outline=(108, 212, 152, 165), width=b_w)
    mdraw.rectangle([pad, pad, size - pad, size - pad], outline=180, width=b_w)

    # 10mm technical metric grid (major 100mm, mid 50mm, minor 10mm)
    for i in range(cells + 1):
        p = int(round(pad + i * step))
        is_major = (i % 10) == 0
        is_mid = (i % 5) == 0
        if is_major:
            col = (122, 230, 164, 152)
            lw = max(2, int(round(1.8 * scale)))
            mv = 170
        elif is_mid:
            col = (94, 188, 134, 96)
            lw = max(1, int(round(1.1 * scale)))
            mv = 100
        else:
            col = (78, 156, 114, 54)
            lw = 1
            mv = 45

        draw.line([(p, pad), (p, size - pad)], fill=col, width=lw)
        draw.line([(pad, p), (size - pad, p)], fill=col, width=lw)
        if is_major or is_mid:
            mdraw.line([(p, pad), (p, size - pad)], fill=mv, width=lw)
            mdraw.line([(pad, p), (size - pad, p)], fill=mv, width=lw)

    # Ruler tick numerals (0..900 mm) along top and bottom margins
    f_ruler = _load_mono_font(int(round(14 * scale)))
    for i in range(0, cells + 1, 10):
        p = pad + i * step
        label = str(i * 10)
        draw.text((p, size - pad + int(round(12 * scale))), label, fill=(154, 236, 184, 185), font=f_ruler, anchor="mm")
        draw.text((p, pad - int(round(14 * scale))), label, fill=(154, 236, 184, 185), font=f_ruler, anchor="mm")
        mdraw.text((p, size - pad + int(round(12 * scale))), label, fill=160, font=f_ruler, anchor="mm")
        mdraw.text((p, pad - int(round(14 * scale))), label, fill=160, font=f_ruler, anchor="mm")

    # Technical stencil markings along front edge
    f_title = _load_mono_font(int(round(21 * scale)))
    f_sub = _load_mono_font(int(round(13.5 * scale)))
    f_small = _load_mono_font(int(round(12 * scale)))
    f_water = _load_mono_font(int(round(29 * scale)))

    draw.text(
        (pad + int(round(18 * scale)), size - pad - int(round(30 * scale))),
        "NECROCLAW // TH3D STUDIO ESD-SAFE WORKBENCH",
        fill=(158, 248, 190, 195),
        font=f_title,
        anchor="lm",
    )
    mdraw.text(
        (pad + int(round(18 * scale)), size - pad - int(round(30 * scale))),
        "NECROCLAW // TH3D STUDIO ESD-SAFE WORKBENCH",
        fill=190,
        font=f_title,
        anchor="lm",
    )

    draw.text(
        (pad + int(round(18 * scale)), size - pad - int(round(56 * scale))),
        "10mm METRIC GRID  •  SURFACE RESISTANCE 10^6-10^9 OHM  •  SILICONE HEAT-SAFE 450C",
        fill=(255, 202, 102, 172),
        font=f_sub,
        anchor="lm",
    )
    mdraw.text(
        (pad + int(round(18 * scale)), size - pad - int(round(56 * scale))),
        "10mm METRIC GRID  •  SURFACE RESISTANCE 10^6-10^9 OHM  •  SILICONE HEAT-SAFE 450C",
        fill=160,
        font=f_sub,
        anchor="lm",
    )

    # Corner ESD ground snap icon
    gx = pad + int(round(36 * scale))
    gy = pad + int(round(36 * scale))
    r_out = int(round(16 * scale))
    r_in = int(round(6.5 * scale))
    draw.ellipse([gx - r_out, gy - r_out, gx + r_out, gy + r_out], outline=(255, 202, 102, 185), width=max(2, int(round(2 * scale))))
    draw.ellipse([gx - r_in, gy - r_in, gx + r_in, gy + r_in], fill=(214, 196, 138, 175))
    draw.text((gx + int(round(24 * scale)), gy), "ESD GND", fill=(255, 202, 102, 185), font=f_small, anchor="lm")

    # Stenciled M3/M5 Parts dashed box on right side (outside machine footprint)
    rx0 = size - pad - int(round(154 * scale))
    ry0 = pad + int(round(32 * scale))
    rx1 = size - pad - int(round(22 * scale))
    ry1 = pad + int(round(118 * scale))
    dash = int(round(12 * scale))
    gap = int(round(8 * scale))
    dw = max(2, int(round(1.6 * scale)))
    dcol = (122, 224, 162, 135)
    for x in range(rx0, rx1, dash + gap):
        draw.line([(x, ry0), (min(x + dash, rx1), ry0)], fill=dcol, width=dw)
        draw.line([(x, ry1), (min(x + dash, rx1), ry1)], fill=dcol, width=dw)
    for y in range(ry0, ry1, dash + gap):
        draw.line([(rx0, y), (rx0, min(y + dash, ry1))], fill=dcol, width=dw)
        draw.line([(rx1, y), (rx1, min(y + dash, ry1))], fill=dcol, width=dw)
    draw.text((rx0 + int(round(16 * scale)), ry0 + int(round(20 * scale))), "M3/M5 PARTS", fill=(154, 232, 182, 165), font=f_small, anchor="lm")

    # Subtle top-right studio watermark
    draw.text(
        (size - pad - int(round(20 * scale)), pad + int(round(178 * scale))),
        "TH3D UNDEAD LAB",
        fill=(84, 255, 134, 88),
        font=f_water,
        anchor="rm",
    )

    comp = Image.alpha_composite(base_img, overlay).convert("RGB")
    out_albedo = np.asarray(comp, dtype=np.float32) / 255.0

    # Sync roughness & subtle silkscreen ink relief
    ink_f = np.asarray(ink_mask, dtype=np.float32) / 255.0
    ink_3 = ink_f[:, :, None]
    out_rough = np.clip(rough_f * (1.0 - ink_3 * 0.45) + 0.56 * (ink_3 * 0.45), 0.52, 0.92).astype(np.float32)
    out_height = np.clip(height_f + ink_f * 0.08, 0.0, 1.0).astype(np.float32)
    return out_albedo, out_rough, out_height


def process_workshop_pano(src_path: Path, out_path: Path) -> None:
    """Convert Nano Banana workshop panorama into seamless bright 4096x2048 equirectangular JPEG."""
    rgb = load_rgb_float(src_path)

    # Upscale cleanly with horizontal overlap band so 0-deg / 360-deg wrap is 100% seamless!
    ov_x = 192
    up = cv2.resize(rgb, (PANO_W + ov_x, PANO_H), interpolation=cv2.INTER_LANCZOS4)
    pano = cosine_overlap_wrap_1d(up, PANO_W, ov_x, axis=1)

    # Gentle crisp 4800K DSLR exposure & midtone lift (bright, airy maker workshop!)
    # Lift midtones gently via gamma ~0.92 while preserving bright overhead T8 LED highlights
    pano = np.power(np.clip(pano, 0.0, 1.0), 0.91)
    # Subtle neutral 4800K white balance + clean highlight bloom protection
    wb = np.array([1.01, 1.02, 1.04], dtype=np.float32)[None, None, :]
    pano = np.clip(pano * wb, 0.0, 1.0)

    # Gentle horizontal-wrapped unsharp mask for crisp workshop reflection detail
    blur = gaussian_blur_wrap(pano, sigma=1.35, horizontal_only=True)
    pano = np.clip(pano + (pano - blur) * 0.24, 0.0, 1.0)

    save_jpeg(pano, out_path, quality=92)


def save_jpeg(rgb_float: np.ndarray, path: Path, quality: int = 90) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    u8 = np.clip(np.round(rgb_float * 255.0), 0, 255).astype(np.uint8)
    Image.fromarray(u8, mode="RGB").save(
        path,
        format="JPEG",
        quality=quality,
        optimize=True,
        progressive=True,
        subsampling=0 if quality >= 90 else 1,
    )


def verify_seam_continuity(img: np.ndarray, horizontal_only: bool = False) -> tuple[float, float]:
    """Return mean absolute edge difference (x_seam, y_seam) in [0..255] scale."""
    x_diff = float(np.mean(np.abs(img[:, 0, :] - img[:, -1, :]))) * 255.0
    y_diff = 0.0 if horizontal_only else float(np.mean(np.abs(img[0, :, :] - img[-1, :, :]))) * 255.0
    return x_diff, y_diff


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate seamless 2K PBR maps & 4K workshop panorama.")
    parser.add_argument("--src-dir", type=Path, default=None, help="Directory containing Nano Banana source images")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output textures directory")
    args = parser.parse_args()

    search_dirs = [args.src_dir] if args.src_dir else DEFAULT_SRC_DIRS
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[generate_2k_pbr] Output directory: {out_dir}")

    generated: list[tuple[str, tuple[int, int], float]] = []

    for name, spec in MATERIAL_SPECS.items():
        src_path = find_source_image(name, search_dirs)
        print(f"  -> {name} (source: {src_path.name})")
        rgb = load_rgb_float(src_path)
        albedo = make_seamless_2k(rgb, spec, target_size=TARGET_SIZE)

        if spec.get("neutralize_white", False):
            albedo = neutralize_plush_albedo(albedo)

        height = build_height_field(albedo)
        rough = height_to_roughness_map(height, spec["rough_range"], invert=bool(spec.get("invert_rough", True)))

        if spec.get("esd_overlay", False):
            albedo, rough, height = composite_esd_metric_grid(albedo, rough, height)

        normal = height_to_normal_map(height, float(spec["normal_strength"]), spec["normal_weights"])

        sx, sy = verify_seam_continuity(albedo, horizontal_only=False)
        print(f"     seam continuity delta (0..255): dX={sx:.2f}, dY={sy:.2f}")

        p_alb = out_dir / f"{name}_albedo.jpg"
        p_nrm = out_dir / f"{name}_normal.jpg"
        p_rgh = out_dir / f"{name}_roughness.jpg"
        save_jpeg(albedo, p_alb, quality=90)
        save_jpeg(normal, p_nrm, quality=90)
        save_jpeg(rough, p_rgh, quality=88)

        for p in (p_alb, p_nrm, p_rgh):
            generated.append((p.name, (TARGET_SIZE, TARGET_SIZE), p.stat().st_size / 1024.0))

    # 4096x2048 equirectangular workshop panorama
    pano_src = find_source_image("maker_workshop_pano", search_dirs)
    pano_out = out_dir / "maker_workshop_pano.jpg"
    print(f"  -> maker_workshop_pano (source: {pano_src.name})")
    process_workshop_pano(pano_src, pano_out)
    pano_arr = load_rgb_float(pano_out)
    px, _ = verify_seam_continuity(pano_arr, horizontal_only=True)
    print(f"     pano horizontal seam delta (0..255): dX={px:.2f}")
    generated.append((pano_out.name, (PANO_W, PANO_H), pano_out.stat().st_size / 1024.0))

    total_kb = sum(kb for _, _, kb in generated)
    print(f"\n[generate_2k_pbr] Generated {len(generated)} textures ({total_kb / 1024.0:.2f} MB total):")
    for fname, (w, h), kb in generated:
        print(f"  {fname:38s} {w:4d}x{h:<4d}  {kb:7.1f} KB")


if __name__ == "__main__":
    main()
