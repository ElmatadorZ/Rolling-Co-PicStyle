#!/usr/bin/env python3
"""
Rolling & Co. — film grade + watermark engine (the "body").
Decisions live in SKILL.md (the "brain"); this script only executes.

Usage:
  python3 rolling_grade.py IMG [IMG ...] --out-dir OUT [options]

Prints one JSON line per image with stats used by the skill to decide
whether a second pass is needed (busy watermark area, bright area, etc.).
"""
import argparse
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(HERE, "..", "assets", "rolling-logo-white.png")

# ---------------- brand look constants ----------------
BRAND_BROWN = np.array([0x99, 0x68, 0x40], np.float32) / 255.0
SHADOW_TINT = np.array([0.24, 0.20, 0.14], np.float32)   # warm olive-brown
HIGHLIGHT_TINT = np.array([1.00, 0.93, 0.80], np.float32)  # cream
CROPS = {"1:1": 1.0, "4:5": 4 / 5, "16:9": 16 / 9, "9:16": 9 / 16, "3:2": 3 / 2}


def lum(a):
    return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722


def center_crop(img, ratio):
    w, h = img.size
    if w / h > ratio:
        nw = int(h * ratio)
        x = (w - nw) // 2
        return img.crop((x, 0, x + nw, h))
    nh = int(w / ratio)
    y = (h - nh) // 2
    return img.crop((0, y, w, y + nh))


def classify_light(a):
    """Is the light itself the subject? Then the grade must not normalise it away.
    Thresholds measured on 21 real photos (wiki page 10): night median 0.11 vs >=0.25 for the rest;
    blue hour R/B 0.80 vs >=0.93; sun in frame warm-bright 0.27 % vs <=0.04 %."""
    h, w = a.shape[:2]
    f = max(1, max(h, w) // 512)
    t = a[::f, ::f]
    L = lum(t)
    med = float(np.median(L))
    m = t.reshape(-1, 3).mean(0)
    rb = float(m[0] / max(m[2], 1e-3))
    mx, mn = t.max(-1), t.min(-1)
    sat = (mx - mn) / np.maximum(mx, 1e-3)
    orange = (t[..., 0] > t[..., 1] * 1.05) & (t[..., 0] >= t[..., 2])     # sun, not sunlit green leaves
    warm_bright = float(((L > 0.85) & (sat > 0.25) & orange).mean())
    if med < 0.18 or (L < 0.08).mean() > 0.25:
        return "night"
    if rb < 0.88:
        return "blue"
    if warm_bright > 0.0012:
        return "golden"
    if med > 0.60:
        return "highkey"
    return "normal"


# how much of each brand step to apply when the light is the subject (normal = 1 everywhere)
LIGHT_MIX = {  # black lift, shadow tint, highlight tint, warmth, halation
    "night":   (0.0, 0.3, 0.6, 0.3, 0.5),
    "blue":    (0.4, 0.3, 0.3, 0.0, 0.5),
    "golden":  (0.5, 0.6, 1.0, 0.5, 0.0),
    "highkey": (0.6, 0.6, 0.8, 0.5, 0.5),
}


def film_grade(a, s, light="normal"):
    """a: float RGB 0..1, s: strength 0..1.5"""
    if light != "normal":
        return film_grade_preserve(a, s, LIGHT_MIX[light])
    # 1) normalise exposure on luminance so every photo starts alike
    L = lum(a)
    lo, hi = np.percentile(L, 0.5), np.percentile(L, 99.7)
    a = np.clip((a - lo) / max(hi - lo, 1e-3), 0, 1)
    med = np.median(lum(a))
    g = np.clip(np.log(0.40) / np.log(max(med, 1e-3)), 0.75, 1.35)
    a = a ** g

    # 2) half-neutralise white balance (gray world), brand warmth comes later
    m = a.reshape(-1, 3).mean(0)
    a = np.clip(a * (1 + 0.6 * (m.mean() / np.maximum(m, 1e-3) - 1)), 0, 1)

    # 3) film tone curve: soft S, lifted blacks, rolled highlights
    x = a
    x = x + 0.18 * s * (x - 0.5) * (1 - np.abs(2 * x - 1))
    black, white = 0.055 * s, 1 - 0.05 * s
    a = black + x * (white - black)

    # 4) split tone (shadows brown-olive, highlights cream)
    L = lum(a)[..., None]
    sw = np.clip(1 - L * 1.6, 0, 1) * 0.22 * s
    hw = np.clip((L - 0.55) * 2.2, 0, 1) * 0.16 * s
    a = a * (1 - sw) + SHADOW_TINT * sw
    a = a * (1 - hw) + (a * HIGHLIGHT_TINT) * hw

    # 5) film colour: soften saturation, push greens toward olive
    L = lum(a)[..., None]
    a = L + (a - L) * (1 - 0.06 * s)
    green = np.clip((a[..., 1] - np.maximum(a[..., 0], a[..., 2])) * 4, 0, 1)
    a[..., 0] += green * 0.035 * s
    a[..., 2] -= green * 0.025 * s
    a = np.clip(a, 0, 1)

    # 6) golden-hour warmth (the signature of the original photos)
    warm = np.array([1.0 + 0.07 * s, 1.0 + 0.015 * s, 1.0 - 0.13 * s], np.float32)
    a = a * warm
    return np.clip(a, 0, 1)


def film_grade_preserve(a, s, mix):
    """Same film character, but the photographer's exposure and colour of light are kept:
    no exposure normalisation, no white-balance neutralisation, scaled brand tints."""
    k_black, k_sh, k_hi, k_warm, _ = mix
    x = a + 0.18 * s * (a - 0.5) * (1 - np.abs(2 * a - 1))
    black, white = 0.055 * s * k_black, 1 - 0.05 * s
    a = black + x * (white - black)
    L = lum(a)[..., None]
    sw = np.clip(1 - L * 1.6, 0, 1) * 0.22 * s * k_sh
    hw = np.clip((L - 0.55) * 2.2, 0, 1) * 0.16 * s * k_hi
    a = a * (1 - sw) + SHADOW_TINT * sw
    a = a * (1 - hw) + (a * HIGHLIGHT_TINT) * hw
    L = lum(a)[..., None]
    a = L + (a - L) * (1 - 0.06 * s)
    green = np.clip((a[..., 1] - np.maximum(a[..., 0], a[..., 2])) * 4, 0, 1)
    a[..., 0] += green * 0.035 * s
    a[..., 2] -= green * 0.025 * s
    a = np.clip(a, 0, 1)
    sk = s * k_warm
    a = a * np.array([1.0 + 0.07 * sk, 1.0 + 0.015 * sk, 1.0 - 0.13 * sk], np.float32)
    return np.clip(a, 0, 1)


def halation(img, s):
    a = np.asarray(img).astype(np.float32) / 255.0
    hl = np.clip((lum(a) - 0.82) * 5, 0, 1).astype(np.float32)
    H, W = hl.shape
    small = cv2.resize(hl, (W // 4, H // 4), interpolation=cv2.INTER_AREA)   # wide blur at 1/4 res
    gl = cv2.resize(cv2.GaussianBlur(small, (0, 0), max(W, H) / 720), (W, H))[..., None]
    a = 1 - (1 - a) * (1 - gl * np.array([0.30, 0.12, 0.04]) * s)  # screen, red-orange
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def vignette(a, s):
    H, W = a.shape[:2]
    yy, xx = np.ogrid[0:H, 0:W]
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H * 0.52) / (H / 2)) ** 2)
    v = 1 - 0.26 * s * np.clip(d - 0.45, 0, 1) ** 1.6
    return a * v[..., None]


def grain(a, amount, seed):
    H, W = a.shape[:2]
    rng = np.random.default_rng(seed)
    n = rng.normal(0, 1, (H, W)).astype(np.float32)
    n = np.asarray(Image.fromarray(((n * 32) + 128).clip(0, 255).astype(np.uint8))
                   .filter(ImageFilter.GaussianBlur(0.7))).astype(np.float32)
    n = (n - 128) / 32
    L = lum(a)
    w = amount * (0.6 + 1.6 * L * (1 - L))  # strongest in midtones, like film
    return np.clip(a + (n * w)[..., None], 0, 1)


def busyness(a, box):
    x0, y0, x1, y1 = box
    r = lum(a[y0:y1, x0:x1])
    gy, gx = np.gradient(r)
    return float(np.mean(np.hypot(gx, gy)) * 100), float(r.mean())


def wm_box(W, H, pos, scale, logo_ratio):
    tw = int(W * scale)
    th = int(tw / logo_ratio)
    if isinstance(pos, tuple):
        cx, cy = pos
    else:
        cy = {"center": 0.5, "top": 0.22, "bottom": 0.80}[pos]
        cx = 0.5
    x0 = int(np.clip(cx * W - tw / 2, 0, W - tw))
    y0 = int(np.clip(cy * H - th / 2, 0, H - th))
    return x0, y0, x0 + tw, y0 + th


def watermark(a, pos, scale, opacity, tag_boost=True):
    H, W = a.shape[:2]
    logo = Image.open(LOGO)
    ratio = logo.width / logo.height
    if pos == "auto":
        cands = ["center", "top", "bottom"]
        scores = []
        for c in cands:
            b, l = busyness(a, wm_box(W, H, c, scale, ratio))
            scores.append(b + max(l - 0.55, 0) * 20 + (0 if c == "center" else 1.5))  # prefer center
        pos = cands[int(np.argmin(scores))]
    x0, y0, x1, y1 = wm_box(W, H, pos, scale, ratio)
    tw, th = x1 - x0, y1 - y0
    busy, bright = busyness(a, (x0, y0, x1, y1))

    alpha = np.asarray(logo.split()[3].resize((tw, th), Image.LANCZOS)).astype(np.float32) / 255.0
    rows = alpha.max(1) > 0.05
    empty = np.where(~rows)[0]
    empty = empty[(empty > th * 0.3) & (empty < th * 0.9)]
    split = int(empty[len(empty) // 2]) if len(empty) else th

    # tagline: thicker + near-opaque so it never melts into foliage
    tag = Image.fromarray((alpha * 255).astype(np.uint8)).filter(
        ImageFilter.MaxFilter(3 if tw < 1400 else 5)).filter(ImageFilter.GaussianBlur(0.8))
    tag = np.asarray(tag).astype(np.float32) / 255.0
    m = alpha * opacity
    if tag_boost:
        m[split:] = np.clip(tag[split:] * 0.95, 0, 1)

    blur_r = max(tw / 160, 4)
    sh = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(blur_r))).astype(np.float32) / 255.0 * 0.45
    sh2 = np.asarray(Image.fromarray((tag * 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(blur_r * 1.6))).astype(np.float32) / 255.0
    sh[split:] = np.clip(sh2[split:] * 0.85, 0, 0.7)

    # adaptive soft backdrop (stronger on bright areas)
    k = float(np.clip((bright - 0.20) * 1.2, 0.18, 0.5))
    yy, xx = np.ogrid[0:H, 0:W]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    e = ((xx - cx) / (tw * 0.75)) ** 2 + ((yy - cy) / (th * 1.4)) ** 2
    a = a * (1 - (np.exp(-e * 1.5) * k).astype(np.float32)[..., None])

    reg = a[y0:y1, x0:x1]
    reg = reg * (1 - sh[..., None])
    white = np.array([0.97, 0.96, 0.94], np.float32)
    a[y0:y1, x0:x1] = reg * (1 - m[..., None]) + white * m[..., None]
    return a, {"wm_pos": pos, "wm_busy": round(busy, 2), "wm_bright": round(bright, 2),
               "backdrop": round(k, 2)}


def parse_pos(p):
    if "," in p:
        x, y = p.split(",")
        return (float(x), float(y))
    return p


THORIUM = np.array([1.0, 0.972, 0.885], np.float32)   # aged thoriated glass: amber cast


def lens_stage(raw, img, args):
    """Full-frame / Takumar 50mm f/1.4 rendering. Decides on/off, returns (img, info)."""
    phone, make = (None, "")
    try:
        from takumar_lens import apply_lens, is_phone, DOF_PRESETS
        phone, make = is_phone(raw)
    except Exception as e:  # missing deps
        return img, {"lens": f"off (unavailable: {str(e)[:50]})"}
    mode = args.lens
    if mode == "auto":
        mode = "on" if phone else "off"
    if mode == "off":
        return img, {"lens": "off", "camera": make or "unknown", "phone": phone}
    ap = DOF_PRESETS[args.dof] if args.dof else args.aperture
    img, li = apply_lens(img, aperture=ap, focus=args.focus, depth_mode=args.depth,
                         cat_eye=args.cat_eye, subject_m=args.subject_m, melt=args.melt,
                         use_cache=not args.no_cache)
    return img, {"lens": "takumar-50-1.4", "camera": make or "unknown", "phone": phone, **li}


def process(path, args, idx):
    raw = Image.open(path)
    img = ImageOps.exif_transpose(raw).convert("RGB")
    # judge the light on the untouched photo (the lens stage adds its own warm bloom)
    light = args.light if args.light != "auto" else \
        classify_light(np.asarray(img).astype(np.float32) / 255.0)
    img, lens_info = lens_stage(raw, img, args)
    if args.crop != "none":
        img = center_crop(img, CROPS[args.crop])
    # colour grade is per-pixel -> do it at native size, upscale after (same look, fewer pixels)
    s = args.strength
    a = np.asarray(img.filter(ImageFilter.GaussianBlur(0.5))).astype(np.float32) / 255.0
    lens_info["light"] = light
    a = film_grade(a, s, light)
    if lens_info.get("lens", "off").startswith("takumar") and args.thorium > 0:
        a = np.clip(a * (1 + (THORIUM - 1) * args.thorium), 0, 1)
    img = Image.fromarray((a * 255).astype(np.uint8))
    long_edge = max(img.size)
    if args.upscale and long_edge < args.target_long:
        f = args.target_long / long_edge
        img = img.resize((int(img.width * f), int(img.height * f)), Image.LANCZOS)
    lens_on = lens_info.get("lens", "off").startswith("takumar")
    # large-radius "clarity" draws halos where a sharp subject meets smooth bokeh -> off with lens
    if not lens_on:
        img = img.filter(ImageFilter.UnsharpMask(radius=max(img.size) / 80, percent=int(22 * s), threshold=0))
    fine = 30 if lens_on else 80      # Takumar wide open is soft; phone files are pre-sharpened
    img = img.filter(ImageFilter.UnsharpMask(radius=1.6, percent=int(fine * min(s, 1.2)), threshold=4))
    hk = 1.0 if light == "normal" else LIGHT_MIX[light][4]
    if not lens_on and hk > 0:        # the lens stage already rendered highlight bloom
        img = halation(img, s * hk)
    a = np.asarray(img).astype(np.float32) / 255.0
    a = vignette(a, s)
    a = grain(a, args.grain * (max(a.shape[:2]) / 3240) ** 0.3, args.seed + idx)

    info = dict(lens_info)
    if args.wm_pos != "none":
        a, wmi = watermark(a, parse_pos(args.wm_pos), args.wm_scale, args.wm_opacity)
        info.update(wmi)

    out = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    base = os.path.splitext(os.path.basename(path))[0]
    name = f"{args.prefix} {idx + 1:02d}.jpg" if args.prefix else f"{base} rolling.jpg"
    op = os.path.join(args.out_dir, name)
    out.save(op, quality=94, subsampling=0, optimize=True)

    flags = []
    if info.get("wm_busy", 0) > 3.2:
        flags.append("busy_watermark_area")
    if info.get("wm_bright", 0) > 0.6:
        flags.append("bright_watermark_area")
    if str(info.get("depth", "")).startswith("heuristic"):
        flags.append("depth_fallback_check_blur")
    if info.get("lens", "").startswith("takumar") and info.get("subject_area", 1) == 0:
        flags.append("no_subject_found_check_focus")
    if info.get("phone") is None and args.lens == "auto":
        flags.append("no_exif_decide_lens")
    if args.verbose:
        rep = {"input": path, "output": op, "size": out.size, **info, "flags": flags}
    else:  # only what the brain needs to decide pass 2 (keeps tokens low)
        rep = {"i": idx + 1, "out": os.path.basename(op), "lens": info.get("lens", "off")[:7],
               "cache": info.get("cache"),
               "light": None if info.get("light") == "normal" else info.get("light"),
               "focus": info.get("focus"), "wm": info.get("wm_pos"), "flags": flags}
        rep = {k: v for k, v in rep.items() if v not in (None, [])}
    print(json.dumps(rep, ensure_ascii=False, separators=(",", ":")))
    return op, info.get("focus")


def contact_sheet(results, out):
    """One small image for the review step: numbered thumbs + red crosshair on the focus point."""
    from PIL import ImageDraw
    cw = 420
    thumbs = []
    for n, (p, focus) in enumerate(results, 1):
        im = Image.open(p)
        t = im.resize((cw, int(im.height * cw / im.width)))
        d = ImageDraw.Draw(t)
        if focus:
            x, y = focus[0] * t.width, focus[1] * t.height
            d.line((x - 14, y, x + 14, y), fill=(255, 40, 40), width=3)
            d.line((x, y - 14, x, y + 14), fill=(255, 40, 40), width=3)
        d.rectangle((0, 0, 34, 26), fill=(0, 0, 0))
        d.text((8, 6), str(n), fill=(255, 255, 255))
        thumbs.append(t)
    cols = min(3, len(thumbs))
    rows = (len(thumbs) + cols - 1) // cols
    rh = max(t.height for t in thumbs)
    sheet = Image.new("RGB", (cw * cols, rh * rows), "white")
    for i, t in enumerate(thumbs):
        sheet.paste(t, ((i % cols) * cw, (i // cols) * rh))
    sheet.save(out, quality=72)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("images", nargs="+")
    p.add_argument("--out-dir", default=".")
    p.add_argument("--prefix", default="Rolling and Co", help="output name prefix; '' keeps source name")
    p.add_argument("--strength", type=float, default=1.0, help="film look 0.0-1.5")
    p.add_argument("--grain", type=float, default=0.030)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--crop", default="none", choices=["none"] + list(CROPS))
    p.add_argument("--no-upscale", dest="upscale", action="store_false")
    p.add_argument("--target-long", type=int, default=3240)
    p.add_argument("--wm-pos", default="center", help="center|top|bottom|auto|none|x,y (fractions)")
    p.add_argument("--wm-scale", type=float, default=0.55, help="logo width / image width")
    p.add_argument("--wm-opacity", type=float, default=0.62)
    p.add_argument("--sheet", default="", help="write a contact sheet preview here")
    p.add_argument("--verbose", action="store_true", help="full JSON per image")
    p.add_argument("--no-cache", action="store_true", help="ignore and do not write the lens cache")
    p.add_argument("--light", default="auto",
                   choices=["auto", "normal", "night", "blue", "golden", "highkey"],
                   help="auto detects photos where the light is the subject and keeps it")
    p.add_argument("--index", type=int, default=None, help="numbering offset (pass 2 keeps names)")
    # full-frame lens emulation (Canon RP + Super-Takumar 50mm f/1.4)
    p.add_argument("--lens", default="auto", choices=["auto", "on", "off"],
                   help="auto = on for phone photos (EXIF), off for camera files")
    p.add_argument("--dof", choices=["shallow", "medium", "deep"], help="f/1.4, f/2.8, f/8")
    p.add_argument("--aperture", type=float, default=1.4)
    p.add_argument("--focus", default="auto", help="auto or x,y fractions of the subject")
    p.add_argument("--subject-m", type=float, default=4.0, help="distance to subject in metres")
    p.add_argument("--melt", type=float, default=1.5)
    p.add_argument("--cat-eye", type=float, default=0.35)
    p.add_argument("--thorium", type=float, default=1.0, help="amber cast strength 0-1.5")
    p.add_argument("--depth", default="model", choices=["model", "heuristic"])
    args = p.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    outs = []
    for i, spec in enumerate(args.images):
        # per-image overrides in one call:  photo.jpg@subject_m=0.8;wm_pos=top;focus=0.5,0.4
        pth, _, ov = spec.partition("@")
        a = argparse.Namespace(**vars(args))
        n = (args.index or 0) + i
        for kv in filter(None, ov.split(";")):
            k, _, v = kv.partition("=")
            k = k.strip().replace("-", "_")
            if k == "n":                      # keep the original number (and file name) in pass 2
                n = int(v) - 1
                continue
            cur = getattr(a, k)
            setattr(a, k, type(cur)(v) if isinstance(cur, (int, float)) and not isinstance(cur, bool) else v)
        outs.append(process(pth, a, n))
    if args.sheet:
        contact_sheet(outs, args.sheet)


if __name__ == "__main__":
    sys.exit(main())
