#!/usr/bin/env python3
"""
Takumar lens engine — full-frame depth of field from a single (phone) photo.

Emulates: Canon RP (full frame) + Asahi Pentax Super-Takumar 50mm f/1.4 (thoriated glass).

Pipeline (linear light):
  depth (Depth Anything V2 Small, ONNX)  -> edge-aware refine (guided filter)
  -> focus plane (auto "object over ground" or x,y)
  -> signed circle of confusion  CoC = A(N) * |disparity - focus|  (thin-lens: CoC is linear in 1/distance)
  -> layered back-to-front disc bokeh with highlight energy, rim, cat's-eye at frame edges
  -> wide-open spherical-aberration glow + optical vignetting
Thorium amber cast is applied later by rolling_grade.py (after its white-balance step).

Can be used standalone:
  python3 takumar_lens.py in.jpg out.jpg --aperture 1.4 --focus auto --save-depth d.png
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

MODEL_URL = ("https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/"
             "v2.0.0/depth_anything_v2_vits_dynamic.onnx")
MODEL_SHA256 = "46c4e8eeda3a27f34701831b6a2ec7753d7b38779b215acb5633424703deed8f"
MODEL_NAME = "depth_anything_v2_vits_dynamic.onnx"

DOF_PRESETS = {"shallow": 1.4, "medium": 2.8, "deep": 8.0}


# ---------------------------------------------------------------- colour
def srgb_to_lin(a):
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def lin_to_srgb(a):
    a = np.clip(a, 0, None)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(a, 1 / 2.4) - 0.055).astype(np.float32)


def luminance(a):
    return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722


# ---------------------------------------------------------------- depth
def model_path():
    cands = [os.environ.get("ROLLING_DEPTH_MODEL", ""),
             os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", MODEL_NAME),
             os.path.join(os.path.expanduser("~"), ".cache", "rolling", MODEL_NAME)]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    dst = cands[-1]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    sys.stderr.write(f"[takumar] downloading depth model (~99 MB) to {dst}\n")
    tmp = dst + ".part"
    urllib.request.urlretrieve(MODEL_URL, tmp)
    h = hashlib.sha256(open(tmp, "rb").read()).hexdigest()
    if h != MODEL_SHA256:
        os.remove(tmp)
        raise RuntimeError("depth model checksum mismatch")
    os.replace(tmp, dst)
    return dst


_SESSION = None


def estimate_disparity(rgb01, size=518):
    """Relative inverse depth, normalised 0 (far) .. 1 (near). rgb01: HxWx3 float sRGB."""
    global _SESSION
    import onnxruntime as ort
    if _SESSION is None:
        so = ort.SessionOptions()
        so.log_severity_level = 3
        _SESSION = ort.InferenceSession(model_path(), so, providers=["CPUExecutionProvider"])
    H, W = rgb01.shape[:2]
    s = size / min(H, W)
    h, w = max(14, int(round(H * s / 14)) * 14), max(14, int(round(W * s / 14)) * 14)
    x = cv2.resize(rgb01, (w, h), interpolation=cv2.INTER_CUBIC)
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    d = _SESSION.run(None, {"image": x})[0][0]
    d = cv2.resize(d, (W, H), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(d, 0.5), np.percentile(d, 99.5)
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)


def heuristic_disparity(rgb01):
    """Fallback when the model is unavailable: ground plane + detail. Coarse but safe."""
    H, W = rgb01.shape[:2]
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    ground = np.clip((y - 0.35) / 0.65, 0, 1) ** 1.3
    g = cv2.cvtColor(rgb01, cv2.COLOR_RGB2GRAY)
    det = cv2.GaussianBlur(np.abs(cv2.Laplacian(g, cv2.CV_32F)), (0, 0), W / 60)
    det = det / (det.max() + 1e-6)
    return np.clip(0.75 * ground + 0.35 * det, 0, 1).astype(np.float32) * np.ones((H, W), np.float32)


def guided_filter(I, p, r, eps):
    k = (2 * r + 1, 2 * r + 1)
    mI = cv2.boxFilter(I, -1, k)
    mp = cv2.boxFilter(p, -1, k)
    cIp = cv2.boxFilter(I * p, -1, k) - mI * mp
    vI = cv2.boxFilter(I * I, -1, k) - mI * mI
    a = cIp / (vI + eps)
    b = mp - a * mI
    return cv2.boxFilter(a, -1, k) * I + cv2.boxFilter(b, -1, k)


def refine_depth(disp, rgb01):
    g = cv2.cvtColor(rgb01, cv2.COLOR_RGB2GRAY)
    r = max(4, int(max(disp.shape) / 400))
    d = guided_filter(g, disp, r, 1e-3)
    d = guided_filter(g, d, max(2, r // 2), 2e-4)
    # snap depth discontinuities: a pixel belongs to the near OR the far side, never "half way",
    # otherwise a ring of half-blurred background texture appears around sharp subjects
    k = np.ones((7, 7), np.uint8)
    dmin, dmax = cv2.erode(d, k), cv2.dilate(d, k)
    edge = (dmax - dmin) > 0.08
    snapped = np.where(np.abs(d - dmin) < np.abs(d - dmax), dmin, dmax)
    d = np.where(edge, snapped, d)
    d = guided_filter(g, d.astype(np.float32), 2, 5e-5)   # anti-alias along image edges
    return np.clip(d, 0, 1).astype(np.float32)


# ---------------------------------------------------------------- focus
def auto_focus(disp):
    """Pick the object that stands out from the ground plane, centre-weighted."""
    H, W = disp.shape
    small = cv2.resize(disp, (160, int(160 * H / W)), interpolation=cv2.INTER_AREA)
    h, w = small.shape
    rows = np.median(small, axis=1)                       # ground/scene trend per row
    resid = small - rows[:, None]
    resid = cv2.GaussianBlur(resid, (0, 0), 3)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cw = np.exp(-(((xx / w - 0.5) / 0.40) ** 2 + ((yy / h - 0.66) / 0.30) ** 2))
    edge = np.ones_like(small)
    edge[: int(h * 0.25)] = 0                               # never focus on sky / canopy
    score = resid * cw * edge
    y, x = np.unravel_index(np.argmax(score), score.shape)
    return (x + 0.5) / w, (y + 0.5) / h, float(score.max())


def subject_mask(disp, fx, fy):
    """The focused object as one piece (head to wheels), so it shares a single focus plane.
    Ground is removed first (disparity that just follows the row trend), so the mask cannot
    leak along the strip of road that happens to sit at the same distance."""
    H, W = disp.shape
    sc = 640 / max(H, W)
    small = cv2.resize(disp, (int(W * sc), int(H * sc)), interpolation=cv2.INTER_AREA)
    h, w = small.shape
    sx, sy = min(w - 1, int(fx * w)), min(h - 1, int(fy * h))
    fv = float(np.median(small[max(0, sy - 2):sy + 3, max(0, sx - 2):sx + 3]))
    # ground/background trend per row: low percentile (a wide handlebar can fill >50 % of a row,
    # so the median would mistake the object for ground), smoothed across rows
    rowbg = np.percentile(small, 20, axis=1).astype(np.float32)
    rowbg = cv2.GaussianBlur(rowbg[:, None], (0, 0), max(1.0, h / 40))[:, 0]
    resid = small - rowbg[:, None]
    obj = resid > 0.04
    # background level just around the subject
    ring = np.zeros_like(obj)
    ring[max(0, sy - h // 4):sy, max(0, sx - w // 10):sx + w // 10] = True
    bgv = small[ring & ~obj]
    bg = float(np.median(bgv)) if bgv.size else 0.0
    lo = (fv + bg) / 2
    cand = (obj & (small > lo) & (small < fv + 0.18)).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab = cv2.connectedComponents(cand, connectivity=8)
    if n <= 1:
        return np.zeros((H, W), np.float32), 0.0
    r = max(3, w // 40)                                # seed may sit just off the object
    win = lab[max(0, sy - r):sy + r + 1, max(0, sx - r):sx + r + 1]
    ids = win[win > 0]
    if ids.size == 0:
        return np.zeros((H, W), np.float32), 0.0
    keep = np.bincount(ids).argmax()
    m = (lab == keep).astype(np.float32)
    if m.mean() > 0.30:                                # a whole tree line is not a subject
        return np.zeros((H, W), np.float32), 0.0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    m = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
    m = cv2.GaussianBlur(m, (0, 0), max(1.5, W / 900))
    return np.clip(m, 0, 1), float(m.mean())


def focus_value(disp, fx, fy):
    H, W = disp.shape
    x, y = int(fx * W), int(fy * H)
    r = max(3, int(min(H, W) * 0.02))
    patch = disp[max(0, y - r):y + r, max(0, x - r):x + r]
    return float(np.median(patch))


# ---------------------------------------------------------------- bokeh kernels
def disc_kernel(r, squash=1.0, angle=0.0, rim=0.18):
    """Soft-edged disc with slightly bright rim; squash<1 compresses along `angle` (cat's eye)."""
    R = int(np.ceil(r)) + 1
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1].astype(np.float32)
    ca, sa = np.cos(angle), np.sin(angle)
    u = xx * ca + yy * sa          # radial axis
    v = -xx * sa + yy * ca         # tangential axis
    rho = np.sqrt((u / max(squash, 1e-3)) ** 2 + v ** 2)
    k = np.clip(r + 0.5 - rho, 0, 1)                      # anti-aliased edge
    k *= 1 + rim * np.clip(rho / max(r, 1e-3), 0, 1) ** 4  # Takumar: gently brighter edge
    return (k / k.sum()).astype(np.float32)


def conv(img, k):
    return cv2.filter2D(img, -1, k, borderType=cv2.BORDER_REFLECT)


# ---------------------------------------------------------------- render
FOCAL_MM, SENSOR_MM = 50.0, 36.0


def coc_scale(W, aperture, subject_m, fval, melt=1.0):
    """Pixels of blur RADIUS per unit of disparity difference (thin lens, full frame).
    disparity ~ a / distance, calibrated so the focused point sits at `subject_m`.
    c_mm = f^2/N * |1/s - 1/z|  ->  radius_px = c_mm/2 * W/36"""
    a = 1.0 / (subject_m * 1000.0 * max(fval, 0.05))
    c_per_unit = FOCAL_MM ** 2 / aperture * a
    return c_per_unit / 2 * W / SENSOR_MM * melt


def render(lin, disp, fval, aperture, k_px, cat_eye=0.35, highlight=3.0):
    H, W = disp.shape
    delta = disp - fval
    coc = delta * k_px                                      # px, + = in front of focus, - = behind
    acc = 0.75                                              # acceptable CoC (px) = depth of field zone
    coc = np.sign(coc) * np.maximum(np.abs(coc) - acc, 0)
    rmax = float(np.abs(coc).max()) + 1e-3

    lvl = [0, 1.5, 3, 5, 8, 12, 17, 24, 33, 45, 60, 80, 105, 135]
    lvl = [v for v in lvl if v <= rmax * 1.05] or [0]
    if len(lvl) == 1:
        return lin, coc
    if lvl[-1] < rmax * 0.95:
        lvl.append(rmax)
    centers = [-v for v in reversed(lvl[1:])] + lvl         # far ... 0 ... near
    if np.nanmax(coc) < 0.5 and np.nanmin(coc) > -0.5:
        return lin, coc

    L = luminance(lin)
    boost = 1 + highlight * np.clip((L - 0.72) / 0.28, 0, 1) ** 2
    lin_b = lin * boost[..., None]

    # background fill for disocclusions (behind in-focus / near objects)
    wfar = np.clip(-coc / max(rmax, 1e-3), 0, 1) + 0.02
    sig = max(rmax * 0.6, 2)
    num = cv2.GaussianBlur(lin_b * wfar[..., None], (0, 0), sig)
    den = cv2.GaussianBlur(wfar, (0, 0), sig)[..., None]
    canvas = num / np.maximum(den, 1e-4)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    theta = np.arctan2(yy - H / 2, xx - W / 2)
    rn = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / np.sqrt(2)
    zone = np.clip((rn - 0.35) / 0.55, 0, 1) * cat_eye

    # contaminated edge pixels: on the blurrier side of a strong depth step they still carry the
    # sharp object's colour (anti-aliasing / depth misalignment). Rendering them blurred smears a dark
    # ghost of the subject into the bokeh. Make them holes; blurred neighbours fill them.
    ac = np.abs(coc).astype(np.float32)
    win = np.ones((2 * max(2, W // 500) + 1,) * 2, np.uint8)
    lo_, hi_ = cv2.erode(ac, win), cv2.dilate(ac, win)
    hole = ((hi_ - lo_) > 6) & (ac > lo_ + 1.0)
    keep = (~hole).astype(np.float32)

    eye = np.eye(len(centers), dtype=np.float32)
    for i, c in enumerate(centers):
        m = np.interp(coc, centers, eye[i]).astype(np.float32) * keep
        if m.max() < 1e-3:
            continue
        r = abs(c)
        src = lin if r < 2 else lin_b
        if r < 0.75:
            col, a = src, m
        else:
            f = 1 if r < 6 else (2 if r < 18 else 4)
            rs = r / f
            hs, ws = H // f, W // f
            stack = np.dstack([src * m[..., None], m])
            if f > 1:
                stack = cv2.resize(stack, (ws, hs), interpolation=cv2.INTER_AREA)
            out = conv(stack, disc_kernel(rs))
            if cat_eye > 0 and rs >= 4:
                th = cv2.resize(theta, (ws, hs)) if f > 1 else theta
                zz = cv2.resize(zone, (ws, hs)) if f > 1 else zone
                acc = np.zeros_like(out)
                wsum = np.zeros(out.shape[:2], np.float32)
                for phi in (0, np.pi / 4, np.pi / 2, 3 * np.pi / 4):
                    wgt = np.clip(np.cos(2 * (th - phi)), 0, 1) ** 2
                    acc += conv(stack, disc_kernel(rs, squash=0.62, angle=phi)) * wgt[..., None]
                    wsum += wgt
                ell = acc / np.maximum(wsum, 1e-4)[..., None]
                out = out * (1 - zz[..., None]) + ell * zz[..., None]
            if f > 1:
                out = cv2.resize(out, (W, H), interpolation=cv2.INTER_LINEAR)
            a = np.clip(out[..., 3], 0, 1)
            col = out[..., :3] / np.maximum(out[..., 3:4], 1e-4)
        canvas = col * a[..., None] + canvas * (1 - a[..., None])

    # highlight shoulder (bokeh balls stay bright without clipping flat)
    x = canvas
    canvas = np.where(x > 0.8, 0.8 + 0.2 * (1 - np.exp(-(x - 0.8) / 0.2)), x)
    return canvas.astype(np.float32), coc


def lens_character(lin, aperture, W):
    """Wide-open spherical-aberration glow + optical vignetting."""
    k = (1.4 / aperture) ** 1.5
    g = cv2.GaussianBlur(lin, (0, 0), 0.010 * W)
    hl = cv2.GaussianBlur(np.clip(lin - 0.65, 0, None), (0, 0), 0.025 * W)
    out = lin * (1 - 0.07 * k) + g * 0.07 * k + hl * np.array([0.16, 0.11, 0.06]) * k
    H = lin.shape[0]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rho2 = (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2
    vig = 1 - 0.40 * k * rho2 ** 1.2
    return out * np.clip(vig, 0.3, 1)[..., None]


def apply_lens(img, aperture=1.4, focus="auto", depth_mode="model", cat_eye=0.35,
               work_long=2400, save_depth=None, subject_m=4.0, melt=1.5):
    """img: PIL RGB. Returns (PIL RGB, info dict)."""
    if cv2 is None:
        raise RuntimeError("opencv-python is required for the lens engine")
    W0, H0 = img.size
    s = min(1.0, work_long / max(W0, H0))
    work = img.resize((int(W0 * s), int(H0 * s)), Image.LANCZOS) if s < 1 else img
    rgb = np.asarray(work).astype(np.float32) / 255.0
    info = {"aperture": aperture}
    try:
        if depth_mode == "heuristic":
            raise RuntimeError("heuristic requested")
        disp = estimate_disparity(rgb)
        info["depth"] = "depth-anything-v2-small"
    except Exception as e:  # network blocked, onnxruntime missing, …
        disp = heuristic_disparity(rgb)
        info["depth"] = f"heuristic ({str(e)[:60]})"
    disp = refine_depth(disp, rgb)
    if save_depth:
        Image.fromarray((disp * 255).astype(np.uint8)).save(save_depth)

    if focus == "auto":
        fx, fy, conf = auto_focus(disp)
        info["focus_conf"] = round(conf, 3)
    else:
        fx, fy = [float(v) for v in focus.split(",")]
    fval = focus_value(disp, fx, fy)
    sm, area = subject_mask(disp, fx, fy)
    disp = disp * (1 - sm) + fval * sm
    info["subject_area"] = round(area, 3)
    info.update(focus=[round(fx, 3), round(fy, 3)], focus_disp=round(fval, 3))

    lin = srgb_to_lin(rgb)
    k_px = coc_scale(lin.shape[1], aperture, subject_m, fval, melt)
    info['subject_m'] = subject_m
    lin, coc = render(lin, disp, fval, aperture, k_px, cat_eye=cat_eye)
    lin = lens_character(lin, aperture, lin.shape[1])
    out = (np.clip(lin_to_srgb(lin), 0, 1) * 255).astype(np.uint8)
    res = Image.fromarray(out)
    if s < 1:
        res = res.resize((W0, H0), Image.LANCZOS)
    info["max_coc_px"] = round(float(np.abs(coc).max()) / s, 1)
    return res, info


def is_phone(img):
    """EXIF hint: phone cameras have tiny real focal lengths / known makers."""
    try:
        ex = img.getexif()
        sub = ex.get_ifd(0x8769)
        make = str(ex.get(271, "")).strip().lower()
        fl = sub.get(37386)
        fl = float(fl) if fl else None
    except Exception:
        return None, ""
    phones = ("apple", "samsung", "google", "xiaomi", "oppo", "vivo", "huawei", "oneplus",
              "realme", "honor", "motorola", "nothing", "sony mobile")
    if any(p in make for p in phones) or (fl is not None and fl < 12):
        return True, make
    if make:
        return False, make
    return None, ""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--aperture", type=float, default=1.4)
    p.add_argument("--dof", choices=list(DOF_PRESETS), help="preset aperture")
    p.add_argument("--focus", default="auto", help="auto or x,y fractions")
    p.add_argument("--cat-eye", type=float, default=0.35)
    p.add_argument("--depth", default="model", choices=["model", "heuristic"])
    p.add_argument("--save-depth", default="")
    p.add_argument("--subject-m", type=float, default=4.0, help="distance to the focused subject, metres")
    p.add_argument("--melt", type=float, default=1.5, help="blur multiplier; 1.5 compensates depth-model range compression")
    a = p.parse_args()
    ap = DOF_PRESETS[a.dof] if a.dof else a.aperture
    img = Image.open(a.input).convert("RGB")
    out, info = apply_lens(img, ap, a.focus, a.depth, a.cat_eye, save_depth=a.save_depth or None,
                           subject_m=a.subject_m, melt=a.melt)
    out.save(a.output, quality=94)
    print(json.dumps(info))


if __name__ == "__main__":
    main()
