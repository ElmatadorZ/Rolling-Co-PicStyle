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
        so.intra_op_num_threads = os.cpu_count() or 2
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
    d = guided_filter(g, d.astype(np.float32), 2, 5e-5)   # pixel-level alignment to image edges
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


def _touches_edge(m, top=False):
    e = max(1, m.shape[0] // 20)
    t = m[-e:].any() or m[:, :e].any() or m[:, -e:].any()
    return t or (top and m[:e].any())


def ground_residual(small):
    """Height above the ground/background trend (row-wise low percentile, smoothed)."""
    h = small.shape[0]
    rowbg = np.percentile(small, 20, axis=1).astype(np.float32)
    rowbg = cv2.GaussianBlur(rowbg[:, None], (0, 0), max(1.0, h / 40))[:, 0]
    return small - rowbg[:, None]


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
    # low percentile, not median: a wide handlebar can fill >50 % of a row
    resid = ground_residual(small)
    obj = resid > 0.04
    # background level just around the subject
    ring = np.zeros_like(obj)
    ring[max(0, sy - h // 4):sy, max(0, sx - w // 10):sx + w // 10] = True
    bgv = small[ring & ~obj]
    bg = float(np.median(bgv)) if bgv.size else 0.0
    lo = (fv + bg) / 2
    # the subject is (locally) flat in depth; a steep ramp is the side of a different, nearer object
    gy, gx = np.gradient(cv2.GaussianBlur(small, (0, 0), 1.0))
    flat = np.hypot(gx, gy) < 0.010
    cand = obj & flat & (small > lo) & (small < fv + 0.06)
    nearpart = obj & flat & (small >= fv + 0.06) & (small < fv + 0.25)
    n2, lab2 = cv2.connectedComponents(nearpart.astype(np.uint8), connectivity=8)
    for k in range(1, n2):                       # interior mounted parts join the subject;
        part = lab2 == k                         # edge-touching ones are foreground occluders
        if not _touches_edge(part):
            cand |= part
    cand = cand.astype(np.uint8)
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


def flatten_near_objects(disp, fval, subject, core=0.15, keep=0.3):
    """A real object is thin compared with its distance, but monocular depth exaggerates the
    curvature of close objects (a thigh reads as a steep ramp). Foreground occluders — near objects
    whose nearest part runs off the left/right/bottom edge (leg, leaves, fence) — get their internal
    depth spread compressed toward their near surface, so they blur as one piece like a real lens.
    Interior objects (mounted parts, subject) are never touched."""
    H, W = disp.shape
    sc = 640 / max(H, W)
    small = cv2.resize(disp, (int(W * sc), int(H * sc)), interpolation=cv2.INTER_AREA)
    subj = cv2.resize(subject, small.shape[::-1], interpolation=cv2.INTER_AREA) > 0.3
    obj = ground_residual(small) > 0.04                    # objects, never the ground plane
    seeds = (small > fval + core) & ~subj & obj
    n, lab = cv2.connectedComponents(seeds.astype(np.uint8), connectivity=8)
    region = np.zeros(small.shape, bool)
    grow = np.ones((7, 7), np.uint8)
    for k in range(1, n):
        comp = lab == k
        if comp.sum() < 30 or not _touches_edge(comp) or comp[: max(1, small.shape[0] // 20)].any():
            continue
        region |= cv2.dilate(comp.astype(np.uint8), grow).astype(bool) & obj & ~subj
    if not region.any() or region.mean() > 0.35:
        return disp, 0.0
    top = np.percentile(small[region], 90)
    flat = np.where(region, top - (top - small) * keep, small).astype(np.float32)
    m = cv2.GaussianBlur(region.astype(np.float32), (0, 0), 1.0)
    flat_full = cv2.resize(flat, (W, H), interpolation=cv2.INTER_LINEAR)
    m_full = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
    out = disp * (1 - m_full) + np.maximum(disp, flat_full) * m_full
    return out.astype(np.float32), float(region.mean())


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


def _down(x, f):
    if f == 1:
        return x
    return cv2.resize(x, (x.shape[1] // f, x.shape[0] // f), interpolation=cv2.INTER_AREA)


def _up(x, W, H):
    return cv2.resize(x, (W, H), interpolation=cv2.INTER_LINEAR)


def _gauss_lowres(x, sigma, W, H):
    """Large Gaussian computed at reduced resolution (identical look, ~f^2 faster)."""
    f = int(max(1, min(8, sigma // 4)))
    return _up(cv2.GaussianBlur(_down(x, f), (0, 0), max(sigma / f, 0.5)), W, H)


DEPTH_NOISE = 0.035
HOLE_CAP = 0.12


def denoise_depth(disp):
    """Edge-preserving flattening inside objects: smooth small depth wobble, keep real jumps."""
    H, W = disp.shape
    sc = 640 / max(H, W)
    small = cv2.resize(disp, (int(W * sc), int(H * sc)), interpolation=cv2.INTER_AREA)
    sm = small.copy()
    for _ in range(3):
        sm = cv2.bilateralFilter(sm, 9, 0.06, 6)
    delta = cv2.resize(sm - small, (W, H), interpolation=cv2.INTER_LINEAR)
    return np.clip(disp + delta, 0, 1).astype(np.float32)


def enclosed_holes(disp, fval, W, H):
    """Areas enclosed by the subject plane (wheel interiors, frame triangles)."""
    sc = 640 / max(H, W)
    small = cv2.resize(disp, (int(W * sc), int(H * sc)), interpolation=cv2.INTER_AREA)
    near = (np.abs(small - fval) < 0.12).astype(np.uint8)
    near = cv2.morphologyEx(near, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    ff = np.zeros((near.shape[0] + 2, near.shape[1] + 2), np.uint8)
    inv = (1 - near).astype(np.uint8)
    for y in range(inv.shape[0]):                          # flood the outside from every border
        for x in (0, inv.shape[1] - 1):
            if inv[y, x] and not ff[y + 1, x + 1]:
                cv2.floodFill(inv, ff, (x, y), 2)
    for x in range(inv.shape[1]):
        for y in (0, inv.shape[0] - 1):
            if inv[y, x] and not ff[y + 1, x + 1]:
                cv2.floodFill(inv, ff, (x, y), 2)
    holes = (inv == 1).astype(np.float32)                  # enclosed, not reachable from outside
    return cv2.resize(holes, (W, H), interpolation=cv2.INTER_LINEAR)


def render(lin, disp, fval, aperture, k_px, cat_eye=0.35, highlight=3.0, holes=None):
    H, W = disp.shape
    coc = (disp - fval) * k_px                              # px, + = in front of focus, - = behind
    # in-focus zone can never be narrower than what the depth model can resolve: monocular depth
    # wobbles ~±0.035 inside one rigid object; treating that as distance makes one bike half-blurred
    acc = max(0.75, DEPTH_NOISE * k_px)
    coc = (np.sign(coc) * np.maximum(np.abs(coc) - acc, 0)).astype(np.float32)
    # isolated pixels with an in-between blur show as dark specks on edges -> remove outliers
    coc = cv2.medianBlur(coc.astype(np.float32), 5)
    if holes is not None:
        # seen through a gap in the subject (spokes, frame triangle) = usually just behind it; the
        # depth model averages thin spokes with the scene and over-states that distance. Cap it, so
        # spokes stay legible over a softly melted background, as with a real lens.
        cap = max(2.5, HOLE_CAP * float(np.abs(coc).max()))
        coc = np.where((holes > 0.5) & (coc < 0), np.maximum(coc, -cap), coc).astype(np.float32)
    rmax = float(np.abs(coc).max())
    if rmax < 1.0:
        return lin, coc

    # geometric radius levels (x1.6): blur steps below ~1.6x are not visible
    lv = [0.0]
    r = 1.5
    while r < rmax * 1.02:
        lv.append(r)
        r *= 1.6
    if lv[-1] < rmax * 0.9:
        lv.append(rmax)
    C = np.array([-v for v in reversed(lv[1:])] + lv, np.float32)     # far ... 0 ... near
    idx = np.clip(np.searchsorted(C, coc), 1, len(C) - 1)
    lo_c, hi_c = C[idx - 1], C[idx]
    t = np.clip((coc - lo_c) / np.maximum(hi_c - lo_c, 1e-6), 0, 1).astype(np.float32)

    L = luminance(lin)
    lin_b = lin * (1 + highlight * np.clip((L - 0.72) / 0.28, 0, 1) ** 2)[..., None]

    # contaminated pixels on the BACKGROUND side of a strong depth step carry the sharp subject's
    # colour; blurring them smears a ghost into the bokeh -> holes. Foreground (coc > 0) is never
    # holed: a near object must spread over what is behind it, as with a real lens.
    ac = np.abs(coc)
    win = np.ones((2 * max(2, W // 500) + 1,) * 2, np.uint8)
    lo_, hi_ = cv2.erode(ac, win), cv2.dilate(ac, win)
    keep = ~(((hi_ - lo_) > 6) & (ac > lo_ + 1.0) & (coc < 0))

    # disocclusion fill (what is behind in-focus / near objects), low-res
    wfar = np.clip(-coc / rmax, 0, 1) + 0.02
    sig = max(rmax * 0.6, 2)
    canvas = _gauss_lowres(lin_b * wfar[..., None], sig, W, H) / \
        np.maximum(_gauss_lowres(wfar, sig, W, H), 1e-4)[..., None]

    geo = {}

    def geometry(f):
        if f not in geo:
            h, w = H // f, W // f
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            th = np.arctan2(yy - h / 2, xx - w / 2)
            rn = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
            zone = np.clip((rn - 0.35) / 0.55, 0, 1) * cat_eye
            wts = [np.clip(np.cos(2 * (th - p)), 0, 1) ** 2 for p in (0, np.pi / 4, np.pi / 2, 3 * np.pi / 4)]
            ws = sum(wts)
            geo[f] = (zone[..., None], [(w_ / np.maximum(ws, 1e-4))[..., None] for w_ in wts])
        return geo[f]

    present = np.zeros(len(C), bool)
    present[np.unique(idx)] = True
    present[np.unique(idx - 1)] = True

    # Back-to-front. Background layers (blurred, smooth) composite on a half-res canvas; the canvas
    # goes full-res only when the first sharp layer arrives. Saves most full-res array work.
    half = (_down(idx.astype(np.float32), 2).round().astype(np.int64),
            _down(t, 2), _down(keep.astype(np.float32), 2))
    canvas = _down(canvas, 2)
    full = False
    for i in np.where(present)[0]:
        r = abs(float(C[i]))
        f = 1 if r < 4 else 2 if r < 10 else 4 if r < 24 else 8     # kernel radius stays <= ~12 px
        if f == 1 and not full:
            canvas, full = _up(canvas, W, H), True
        ii, tt, kk = (idx, t, keep) if full else half
        m = (np.where(ii == i, tt, 0) + np.where(ii - 1 == i, 1 - tt, 0)).astype(np.float32) * kk
        if not m.any():
            continue
        src = lin if r < 2 else lin_b
        if not full:
            src = _down(src, 2)
            f = max(1, f // 2)
        if r < 0.75:
            canvas = src * m[..., None] + canvas * (1 - m[..., None])
            continue
        rs = r / (f * (1 if full else 2))
        stack = _down(np.dstack([src * m[..., None], m]), f)
        out = conv(stack, disc_kernel(rs))
        if cat_eye > 0 and rs >= 3:
            zone, wts = geometry(f * (1 if full else 2))
            ell = sum(conv(stack, disc_kernel(rs, squash=0.62, angle=p)) * w_
                      for p, w_ in zip((0, np.pi / 4, np.pi / 2, 3 * np.pi / 4), wts))
            out = out * (1 - zone) + ell * zone
        if f > 1:
            out = _up(out, canvas.shape[1], canvas.shape[0])
        a = np.clip(out[..., 3], 0, 1)
        col = out[..., :3] / np.maximum(out[..., 3:4], 1e-4)
        canvas = col * a[..., None] + canvas * (1 - a[..., None])
    if not full:
        canvas = _up(canvas, W, H)

    x = canvas  # highlight shoulder: bokeh balls stay bright without flat clipping
    canvas = np.where(x > 0.8, 0.8 + 0.2 * (1 - np.exp(-(x - 0.8) / 0.2)), x)
    return canvas.astype(np.float32), coc


def lens_character(lin, aperture, W):
    """Wide-open spherical-aberration glow + optical vignetting (blurs at low res)."""
    H = lin.shape[0]
    k = (1.4 / aperture) ** 1.5
    g = _gauss_lowres(lin, 0.010 * W, W, H)
    hl = _gauss_lowres(np.clip(lin - 0.65, 0, None), 0.025 * W, W, H)
    out = lin * (1 - 0.07 * k) + g * 0.07 * k + hl * np.array([0.16, 0.11, 0.06], np.float32) * k
    yy, xx = np.ogrid[0:H, 0:W]
    rho2 = ((((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2).astype(np.float32)
    vig = 1 - 0.40 * k * rho2 ** 1.2
    return out * np.clip(vig, 0.3, 1)[..., None]


# ---------------------------------------------------------------- cache
# Deterministic pipeline => a cached result is byte-identical to recomputing it.
# Keys include the image pixels, every parameter and a hash of THIS file, so any code change
# invalidates old entries automatically. Two levels: depth (reused when focus/distance change)
# and final lens render (reused when only grade/watermark change).
_CODE_HASH = hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest()[:16]
CACHE_KEEP = 60                      # newest files kept per level


def cache_dir(kind):
    root = os.environ.get("ROLLING_CACHE", os.path.join(os.path.expanduser("~"), ".cache", "rolling"))
    d = os.path.join(root, kind)
    os.makedirs(d, exist_ok=True)
    return d


def _key(*parts):
    h = hashlib.sha256(_CODE_HASH.encode())
    for p in parts:
        h.update(p if isinstance(p, bytes) else repr(p).encode())
    return h.hexdigest()[:32]


def _prune(d):
    fs = sorted((os.path.join(d, f) for f in os.listdir(d)), key=os.path.getmtime, reverse=True)
    for f in fs[CACHE_KEEP * 2:]:
        try:
            os.remove(f)
        except OSError:
            pass


def _atomic_save(path, writer):
    tmp = path + ".part"
    writer(tmp)
    os.replace(tmp, path)


def apply_lens(img, aperture=1.4, focus="auto", depth_mode="model", cat_eye=0.35,
               work_long=2400, save_depth=None, subject_m=4.0, melt=1.5, use_cache=True):
    """img: PIL RGB. Returns (PIL RGB, info dict)."""
    if cv2 is None:
        raise RuntimeError("opencv-python is required for the lens engine")
    W0, H0 = img.size
    pix = hashlib.sha256(img.tobytes()).hexdigest()
    params = (aperture, focus, depth_mode, cat_eye, work_long, subject_m, melt)
    rkey = _key("render", pix, (W0, H0), params)
    if use_cache:
        rd = cache_dir("render")
        rp = os.path.join(rd, rkey + ".png")
        if os.path.isfile(rp) and os.path.isfile(rp + ".json"):
            info = json.load(open(rp + ".json"))
            info["cache"] = "hit"
            return Image.open(rp).convert("RGB"), info

    s = min(1.0, work_long / max(W0, H0))
    work = img.resize((int(W0 * s), int(H0 * s)), Image.LANCZOS) if s < 1 else img
    rgb = np.asarray(work).astype(np.float32) / 255.0
    info = {"aperture": aperture, "cache": "miss"}
    dkey = _key("depth", pix, (W0, H0), depth_mode, work_long)
    dp = os.path.join(cache_dir("depth"), dkey + ".npy") if use_cache else None
    if dp and os.path.isfile(dp) and os.path.isfile(dp + ".json"):
        disp = np.load(dp)
        info["depth"] = json.load(open(dp + ".json"))["depth"]
        info["cache"] = "depth"
    else:
        try:
            if depth_mode == "heuristic":
                raise RuntimeError("heuristic requested")
            disp = estimate_disparity(rgb)
            info["depth"] = "depth-anything-v2-small"
        except Exception as e:  # network blocked, onnxruntime missing, …
            disp = heuristic_disparity(rgb)
            info["depth"] = f"heuristic ({str(e)[:60]})"
        disp = refine_depth(disp, rgb)
        if dp and not info["depth"].startswith("heuristic"):   # never cache a fallback
            _atomic_save(dp, lambda t: np.save(open(t, "wb"), disp))
            json.dump({"depth": info["depth"]}, open(dp + ".json", "w"))
            _prune(os.path.dirname(dp))
    disp = denoise_depth(disp)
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
    disp, near_area = flatten_near_objects(disp, fval, sm)
    info["subject_area"] = round(area, 3)
    info["near_area"] = round(near_area, 3)
    info.update(focus=[round(fx, 3), round(fy, 3)], focus_disp=round(fval, 3))

    lin = srgb_to_lin(rgb)
    k_px = coc_scale(lin.shape[1], aperture, subject_m, fval, melt)
    info['subject_m'] = subject_m
    H, W = disp.shape
    holes = enclosed_holes(disp, fval, W, H)
    info["holes"] = round(float(holes.mean()), 3)
    lin, coc = render(lin, disp, fval, aperture, k_px, cat_eye=cat_eye, holes=holes)
    lin = lens_character(lin, aperture, lin.shape[1])
    out = (np.clip(lin_to_srgb(lin), 0, 1) * 255).astype(np.uint8)
    res = Image.fromarray(out)
    if s < 1:
        res = res.resize((W0, H0), Image.LANCZOS)
    info["max_coc_px"] = round(float(np.abs(coc).max()) / s, 1)
    if use_cache and not info["depth"].startswith("heuristic"):
        _atomic_save(rp, lambda t: res.save(t, format="PNG", compress_level=1))
        json.dump({k: v for k, v in info.items() if k != "cache"}, open(rp + ".json", "w"))
        _prune(rd)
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
