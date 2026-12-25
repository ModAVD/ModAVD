#!/usr/bin/env python3
"""Offline, test-only raw post-scene color candidate validation; never SDK admission."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

# VkFormat values are format enumerations, not game profiles.
RGBA8 = {37, 43}
BGRA8 = {44, 50}
R16G16B16A16_SFLOAT = 97
B10G11R11_UFLOAT_PACK32 = 122

def unsigned_float(v, mantissa):
    v = v.astype(np.uint32, copy=False)
    exp = v >> mantissa
    frac = (v & ((1 << mantissa) - 1)).astype(np.float64) / (1 << mantissa)
    out = np.ldexp(1. + frac, exp.astype(np.int32) - 15)
    out = np.where(exp == 0, np.ldexp(frac, -14), out)
    out = np.where(exp == 31, np.where(frac == 0, np.inf, np.nan), out)
    return out

def decode(raw, fmt, w, h):
    if not 0 < w <= 4096 or not 0 < h <= 4096:
        raise ValueError("invalid extent")
    stride = 8 if fmt == R16G16B16A16_SFLOAT else 4
    if len(raw) != w * h * stride or len(raw) > 32 * 1024 * 1024:
        raise ValueError("length or budget mismatch")
    if fmt in RGBA8 | BGRA8:
        p = np.frombuffer(raw, np.uint8).reshape(h, w, 4)
        return p[..., [2, 1, 0] if fmt in BGRA8 else [0, 1, 2]].astype(np.float64) / 255.
    if fmt == R16G16B16A16_SFLOAT:
        return np.frombuffer(raw, '<f2').reshape(h, w, 4)[..., :3].astype(np.float64)
    if fmt == B10G11R11_UFLOAT_PACK32:
        p = np.frombuffer(raw, '<u4').reshape(h, w)
        return np.stack((unsigned_float(p & 0x7ff, 6),
                         unsigned_float((p >> 11) & 0x7ff, 6),
                         unsigned_float(p >> 22, 5)), axis=-1)
    raise ValueError("unsupported native format")

def inspect(raw, meta, depth_raw=None):
    factual = (meta.get("scope") == "post_scene_candidate_snapshot"
               and meta.get("gpu_fence_observed") is True
               and meta.get("same_native_submit") is True
               and meta.get("load_op") == 1 and meta.get("store_op") == 0
               and meta.get("scene_rgb_proven") is False
               and meta.get("presentation_bound") is False
               and meta.get("semantic_role") == "unknown")
    if not factual:
        raise ValueError("missing strict diagnostic provenance")
    fields = ("device_generation", "session_generation", "command_buffer_generation",
              "image_generation", "view_generation", "render_pass_generation",
              "queue_generation", "native_submit_serial", "capture_serial", "later_ordinal")
    if any(not isinstance(meta.get(k), int) or meta[k] <= 0 for k in fields):
        raise ValueError("missing identity")
    w, h, fmt = meta["width"], meta["height"], meta["source_format"]
    if meta.get("byte_length") != len(raw):
        raise ValueError("metadata byte length mismatch")
    rgb = decode(raw, fmt, w, h)
    finite = np.isfinite(rgb).all(axis=-1)
    data = rgb[finite]
    if data.size == 0:
        raise ValueError("no finite pixels")
    variance = np.var(data, axis=0)
    result = {
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "finite_pixel_fraction": float(finite.mean()),
        "channel_variance": variance.tolist(),
        "channel_min": np.min(data, axis=0).tolist(),
        "channel_max": np.max(data, axis=0).tolist(),
        "nonconstant_candidate": bool(finite.all() and np.max(variance) > 1e-10),
        "scene_rgb_proven": False, "presentation_bound": False,
        "sdk_authorized": False, "depth_pairing_verified": False,
    }
    if depth_raw is not None:
        if len(depth_raw) < w*h*4:
            raise ValueError("depth data too short")
        depth = np.frombuffer(depth_raw[:w*h*4], '<f4').reshape(h,w)
        if finite.all() and np.isfinite(depth).all() and w>1 and h>1:
            luma = np.einsum('hwc,c->hw', rgb, [0.2126,0.7152,0.0722])
            color_edge = np.hypot(np.diff(luma,axis=0)[:,:-1],np.diff(luma,axis=1)[:-1,:])
            depth_edge = np.hypot(np.diff(depth.astype(np.float64),axis=0)[:,:-1],np.diff(depth.astype(np.float64),axis=1)[:-1,:])
            if np.std(color_edge)>0 and np.std(depth_edge)>0:
                result["empirical_same_pixel_edge_correlation"] = float(np.corrcoef(color_edge.ravel(),depth_edge.ravel())[0,1])
            # Correlation is never proof of render dependency or semantic role.
    return result

def self_test():
    rgb = decode(bytes([0, 127, 255, 1]), 37, 1, 1)
    assert np.allclose(rgb[0,0], [0,127/255,1])
    bgr = decode(bytes([0,127,255,1]),44,1,1)
    assert np.allclose(bgr[0,0], [1,127/255,0])
    pack = (15 << 6) | ((16 << 6) << 11) | ((14 << 5) << 22)
    assert np.allclose(decode(int(pack).to_bytes(4,'little'),122,1,1)[0,0], [1,2,.5])
    assert unsigned_float(np.array([1],dtype=np.uint32),6)[0] == 2**-20
    assert np.isinf(unsigned_float(np.array([31<<6],dtype=np.uint32),6)[0])
    assert np.isnan(unsigned_float(np.array([(31<<6)|1],dtype=np.uint32),6)[0])
    assert np.allclose(decode(np.array([.5,1,2,1],dtype='<f2').tobytes(),97,1,1)[0,0],[.5,1,2])
    for raw, fmt, w,h in [(b"",37,1,1),(b"\0"*4,64,1,1),(b"",37,0,1)]:
        try: decode(raw,fmt,w,h)
        except ValueError: continue
        raise AssertionError("invalid case accepted")
    print("offline decoder tests PASS: 10 cases; no GPU result claimed")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("metadata",nargs="?",type=Path)
    p.add_argument("raw",nargs="?",type=Path)
    p.add_argument("--depth",type=Path)
    p.add_argument("--self-test",action="store_true")
    a = p.parse_args()
    if a.self_test:
        self_test(); return
    if not a.raw or not a.metadata: p.error("metadata and raw required")
    result = inspect(a.raw.read_bytes(),json.loads(a.metadata.read_text()),a.depth.read_bytes() if a.depth else None)
    print(json.dumps(result,indent=2,allow_nan=False))
    raise SystemExit(0 if result["nonconstant_candidate"] else 2)

if __name__ == "__main__": main()
