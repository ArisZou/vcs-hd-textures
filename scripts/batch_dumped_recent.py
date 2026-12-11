#!/usr/bin/env python3
import argparse
import base64
import io
import json
import multiprocessing as mp
import os
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from PIL import Image

ROOT = Path("~/projects/vcs-decomp").expanduser()
ORIG_DIR = ROOT / "tmp" / "tex_staged" / "candidates"
BATCH_DIR = ROOT / "tmp" / "batch_full"
OUT_DIR = BATCH_DIR / "outputs"
DUMPS_DIR = Path("~/.config/PCSX2/textures/SLUS-21590/dumps").expanduser()
JSONL_OUT = BATCH_DIR / "dumped_recent.jsonl"
JOB_FILE = BATCH_DIR / "dumped_recent_job.json"
EST_EUR_INCL_VAT = 0.0274

_BY_SIZE = {}
_MAX_MAD = 6.0


def load_env():
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def detect_model(override: str) -> str:
    if override:
        return override
    fb = ROOT / "scripts" / "full_batch.py"
    if fb.exists():
        m = re.search(r'["\'](models/gemini-[^"\']+)["\']', fb.read_text(errors="ignore"))
        if m:
            return m.group(1)
    return "models/gemini-nano-banana-3"


def classify_exclusion(orig_path: Path) -> str | None:
    return None  # all filters disabled


def load_prebuilt_requests() -> dict[str, str]:
    reqs = {}
    for jf in sorted(BATCH_DIR.rglob("*.jsonl")):
        low = jf.name.lower()
        if any(skip in low for skip in ("dumped_recent", "response", "result", "output")):
            continue
        with jf.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if "key" in obj and "request" in obj:
                    stem = Path(str(obj["key"])).stem
                    reqs[stem] = line
    return reqs


def _load_orig(orig: Path):
    with Image.open(orig) as im:
        rgb = im.convert("RGB")
        thumb = rgb.resize((16, 16), Image.BILINEAR).tobytes()
        return (orig, rgb.size, rgb.tobytes(), thumb)


def _match_dump(dp: Path):
    mtime = dp.stat().st_mtime
    with Image.open(dp) as dim:
        cands = _BY_SIZE.get(dim.size)
        if not cands:
            return None
        drgb = dim.convert("RGB")
        dthumb = drgb.resize((16, 16), Image.BILINEAR).tobytes()
        best = min(cands, key=lambda c: sum(abs(a - b) for a, b in zip(dthumb, c[2])))
        dfull = drgb.tobytes()
        mad = sum(abs(a - b) for a, b in zip(dfull, best[1])) / len(dfull)
        if mad <= _MAX_MAD:
            return (best[0], mtime, dim.size[0] * dim.size[1])
    return None


def cmd_prepare(args):
    global _BY_SIZE, _MAX_MAD
    _MAX_MAD = args.max_mad

    reqs = load_prebuilt_requests()
    if not reqs:
        raise SystemExit(f"No pre-built JSONL chunks found under {BATCH_DIR}")

    ctx = mp.get_context("fork")
    orig_files = sorted(ORIG_DIR.glob("*.png"))
    by_size = defaultdict(list)

    with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as pool:
        for orig, size, full_bytes, thumb in pool.map(_load_orig, orig_files, chunksize=32):
            by_size[size].append((orig, full_bytes, thumb))

    _BY_SIZE = dict(by_size)
    dumps = sorted(p for p in DUMPS_DIR.rglob("*.png") if "mip" not in p.stem.lower())

    matched_info = {}
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=ctx) as pool:
        for res in pool.map(_match_dump, dumps, chunksize=32):
            if not res:
                continue
            p, mtime, area = res
            prev = matched_info.get(p)
            if prev is None or mtime > prev[0]:
                matched_info[p] = (mtime, area)

    eligible = []
    already_done = 0
    missing_req = 0
    excl = defaultdict(int)

    for orig, (mtime, area) in matched_info.items():
        if (OUT_DIR / orig.name).exists():
            already_done += 1
            continue
        reason = classify_exclusion(orig)
        if reason:
            excl[reason] += 1
            continue
        if orig.stem not in reqs:
            missing_req += 1
            continue
        eligible.append((orig, mtime, area))

    if args.sort == "recent":
        eligible.sort(key=lambda t: (t[1], t[2]), reverse=True)
    else:
        eligible.sort(key=lambda t: (t[2], t[1]), reverse=True)

    selected = eligible[: args.limit] if args.limit > 0 else eligible
    with JSONL_OUT.open("w", encoding="utf-8") as out:
        for orig, _, _ in selected:
            out.write(reqs[orig.stem] + "\n")

    print(f"Total base PCSX2 dumps:  {len(dumps)}")
    print(f"Matched PCSX2 dumps:     {len(matched_info)}")
    print(f"Already in outputs/:     {already_done}")
    print(f"Excluded by filters:     {sum(excl.values())} {dict(excl)}")
    if missing_req:
        print(f"Not in batch chunks:     {missing_req}")
    print(f"Eligible net-new total:  {len(eligible)}")
    print(f"Selected ({args.sort}):        {len(selected)} -> {JSONL_OUT}")
    print(f"Est. cost (incl. VAT):   ~€{len(selected) * EST_EUR_INCL_VAT:.2f} (from Chunk 0 rate)")


def cmd_submit(args):
    if not JSONL_OUT.exists():
        raise SystemExit(f"Run 'prepare' first; {JSONL_OUT} not found.")
    count = sum(1 for _ in JSONL_OUT.open("r", encoding="utf-8"))
    if count == 0:
        raise SystemExit("dumped_recent.jsonl is empty.")

    load_env()
    from google import genai
    from google.genai import types

    model = detect_model(args.model)
    client = genai.Client()
    print(f"Uploading {JSONL_OUT.name} ({count} requests) for {model}...")
    uploaded = client.files.upload(
        file=str(JSONL_OUT),
        config=types.UploadFileConfig(display_name="vcs-dumped-recent", mime_type="jsonl"),
    )
    job = client.batches.create(
        model=model,
        src=uploaded.name,
        config={"display_name": "vcs-dumped-recent"},
    )
    JOB_FILE.write_text(json.dumps({"job_name": job.name, "model": model, "count": count}, indent=2))
    print(f"Submitted batch job: {job.name}")
    print(f"State: {job.state}")


def cmd_collect(args):
    if not JOB_FILE.exists():
        raise SystemExit(f"No job record at {JOB_FILE}. Run 'submit' first.")
    load_env()
    from google import genai

    meta = json.loads(JOB_FILE.read_text())
    client = genai.Client()
    job = client.batches.get(name=meta["job_name"])
    state = str(job.state)
    print(f"Job:   {job.name}")
    print(f"State: {state}")

    if "SUCCEEDED" not in state:
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    raw = client.files.download(file=job.dest.file_name).decode("utf-8", errors="ignore")
    saved = 0
    failed = 0

    for line in raw.splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        stem = Path(str(obj.get("key", ""))).stem
        if not stem:
            continue
        img_bytes = None
        for cand in obj.get("response", {}).get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    img_bytes = base64.b64decode(inline["data"])
                    break
            if img_bytes:
                break
        if not img_bytes:
            failed += 1
            continue

        orig_path = ORIG_DIR / f"{stem}.png"
        with Image.open(io.BytesIO(img_bytes)) as rem:
            if orig_path.exists():
                with Image.open(orig_path) as orig:
                    target_size = (orig.size[0] * 4, orig.size[1] * 4)
                    out_im = rem.convert("RGB").resize(target_size, Image.LANCZOS)
                    if orig.mode in ("RGBA", "LA") or "transparency" in orig.info:
                        alpha = orig.convert("RGBA").getchannel("A")
                        if alpha.getextrema()[0] < 255:
                            out_im = out_im.convert("RGBA")
                            out_im.putalpha(alpha.resize(target_size, Image.LANCZOS))
            else:
                out_im = rem.convert("RGBA")
            out_im.save(OUT_DIR / f"{stem}.png")
            saved += 1

    print(f"Saved {saved} new remastered textures into {OUT_DIR} ({failed} failed/empty).")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("--sort", choices=("recent", "size"), default="recent")
    p_prep.add_argument("--limit", type=int, default=320)
    p_prep.add_argument("--max-mad", type=float, default=6.0)
    p_prep.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    p_prep.set_defaults(func=cmd_prepare)

    p_sub = sub.add_parser("submit")
    p_sub.add_argument("--model", default="")
    p_sub.set_defaults(func=cmd_submit)

    p_col = sub.add_parser("collect")
    p_col.set_defaults(func=cmd_collect)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
