#!/usr/bin/env python3
import argparse
import multiprocessing as mp
import os
import shutil
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from PIL import Image

ROOT = Path("~/projects/vcs-decomp").expanduser()
ORIG_DIR = ROOT / "tmp" / "tex_staged" / "candidates"
OUT_DIR = ROOT / "tmp" / "batch_full" / "outputs"

DEFAULT_TEX_DIRS = [
    Path("~/.config/PCSX2/textures/SLUS-21590").expanduser(),
    Path("~/.var/app/net.pcsx2.PCSX2/config/PCSX2/textures/SLUS-21590").expanduser(),
]

_BY_SIZE = {}
_REPL_DIR = None
_MAX_MAD = 6.0
_USE_DDS = False
_BC7ENC = ""
_FORCE = False


def find_tex_dir(override: str) -> Path:
    if override:
        return Path(override).expanduser()
    for p in DEFAULT_TEX_DIRS:
        if (p / "dumps").is_dir():
            return p
    raise SystemExit("Could not find PCSX2 SLUS-21590/dumps directory.")


def find_bc7enc(override: str) -> str:
    if override:
        p = Path(override).expanduser()
        if p.is_file():
            return str(p)
        raise SystemExit(f"bc7enc binary not found at {p}")
    for cand in (
        Path("~/.local/bin/bc7enc").expanduser(),
        Path("/tmp/bc7enc_rdo/build/bc7enc"),
    ):
        if cand.is_file():
            return str(cand)
    found = shutil.which("bc7enc")
    if found:
        return found
    raise SystemExit("bc7enc binary not found. Pass --bc7enc /path/to/bc7enc or copy it to ~/.local/bin/bc7enc.")


def classify_exclusion(orig_path: Path) -> str | None:
    return None  # all filters disabled


def _load_candidate(out_path: Path):
    orig_path = ORIG_DIR / out_path.name
    if not orig_path.exists():
        return ("missing", out_path, None, None, None)
    reason = classify_exclusion(orig_path)
    if reason:
        return ("excluded", reason, None, None, None)
    with Image.open(orig_path) as im:
        rgb = im.convert("RGB")
        thumb = rgb.resize((16, 16), Image.BILINEAR).tobytes()
        return ("ok", out_path, rgb.size, rgb.tobytes(), thumb)


def apply_pcsx2_alpha_scale(remastered: Image.Image, dump_im: Image.Image) -> Image.Image:
    if dump_im.mode != "RGBA":
        return remastered.convert("RGB")
    d_lo, d_hi = dump_im.getchannel("A").getextrema()
    rgba = remastered.convert("RGBA")
    if d_hi <= 128:
        if d_lo == d_hi:
            rgba.putalpha(Image.new("L", rgba.size, d_hi))
        else:
            rgba.putalpha(rgba.getchannel("A").point(lambda v: min(128, (v + 1) // 2)))
    return rgba


def _cleanup_targets(stem: str) -> bool:
    removed = False
    for ext in (".png", ".dds"):
        p = _REPL_DIR / f"{stem}{ext}"
        if p.exists():
            p.unlink()
            removed = True
    return removed


def _match_dump(dpath: Path) -> str:
    stem = dpath.stem
    target = _REPL_DIR / (f"{stem}.dds" if _USE_DDS else f"{stem}.png")
    other = _REPL_DIR / (f"{stem}.png" if _USE_DDS else f"{stem}.dds")

    with Image.open(dpath) as dim:
        cands = _BY_SIZE.get(dim.size)
        if not cands:
            return "removed" if _cleanup_targets(stem) else "skipped"

        d_rgb = dim.convert("RGB")
        d_thumb = d_rgb.resize((16, 16), Image.BILINEAR).tobytes()
        best = min(
            cands,
            key=lambda item: sum(abs(a - b) for a, b in zip(d_thumb, item[2]))
        )
        d_full = d_rgb.tobytes()
        mad = sum(abs(a - b) for a, b in zip(d_full, best[1])) / len(d_full)
        if mad > _MAX_MAD:
            return "removed" if _cleanup_targets(stem) else "skipped"

        if other.exists():
            other.unlink()

        if target.exists() and not _FORCE and target.stat().st_mtime >= best[0].stat().st_mtime:
            return "cached"

        with Image.open(best[0]) as rem:
            scaled = apply_pcsx2_alpha_scale(rem, dim)
            if _USE_DDS:
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_png = Path(tmpdir) / f"{stem}.png"
                    scaled.save(tmp_png)
                    subprocess.run(
                        [_BC7ENC, "-o", str(tmp_png), str(target)],
                        cwd=tmpdir,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        check=True,
                    )
            else:
                scaled.save(target)
        return "written"


def main():
    global _BY_SIZE, _REPL_DIR, _MAX_MAD, _USE_DDS, _BC7ENC, _FORCE

    ap = argparse.ArgumentParser()
    ap.add_argument("--tex-dir", default="")
    ap.add_argument("--max-mad", type=float, default=6.0)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--dds", action="store_true", help="Encode replacements directly to BC7 DDS via bc7enc")
    ap.add_argument("--bc7enc", default="", help="Path to bc7enc binary")
    ap.add_argument("--force", action="store_true", help="Re-encode even if target already exists and is newer")
    args = ap.parse_args()

    tex_dir = find_tex_dir(args.tex_dir)
    dumps_dir = tex_dir / "dumps"
    _REPL_DIR = tex_dir / "replacements"
    _REPL_DIR.mkdir(parents=True, exist_ok=True)
    _MAX_MAD = args.max_mad
    _USE_DDS = args.dds
    _FORCE = args.force
    if _USE_DDS:
        _BC7ENC = find_bc7enc(args.bc7enc)

    out_files = sorted(OUT_DIR.glob("*.png"))
    ctx = mp.get_context("fork")

    by_size = defaultdict(list)
    excl_counts = defaultdict(int)
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as pool:
        for status, payload, size, full_bytes, thumb in pool.map(_load_candidate, out_files, chunksize=16):
            if status == "ok":
                by_size[size].append((payload, full_bytes, thumb))
            elif status == "excluded":
                excl_counts[payload] += 1

    _BY_SIZE = dict(by_size)
    dump_files = sorted(p for p in dumps_dir.rglob("*.png") if "mip" not in p.stem.lower())

    written = 0
    cached = 0
    removed = 0
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as pool:
        for res in pool.map(_match_dump, dump_files, chunksize=16):
            if res == "written":
                written += 1
            elif res == "cached":
                cached += 1
            elif res == "removed":
                removed += 1

    fmt = "BC7 DDS" if _USE_DDS else "PNG"
    print(f"Excluded {sum(excl_counts.values())} textures {dict(excl_counts)} (removed {removed} from replacements).")
    print(f"Matched {written + cached} {fmt} replacements ({written} newly encoded, {cached} already up-to-date) in {_REPL_DIR}")


if __name__ == "__main__":
    main()
