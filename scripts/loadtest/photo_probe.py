"""T-04 photo probe (NFR-PERF: photo analysis <= 10 s on 4G / Wi-Fi), end to end.

Runs in its own container (service photo-probe of docker-compose.loadtest.yml, NET_ADMIN)
and shapes that container's eth0 with tc netem, egress only (the upload; the JSON answer
is small). Profiles (questions.md [T-04] 4g-profile):

    unshaped   no shaping ("Wi-Fi / unshaped")
    4g         2 Mbit/s, 100 ms delay (about 100 ms RTT): the project default
    slow4g     750 kbit/s, 150 ms delay (Lighthouse "Slow 4G" upload): info only

Photo sets, re-encoded the way the app sends them (scan.tsx: expo-image-picker quality 0.7,
no resize), i.e. JPEG quality 70 at the source resolution:

    eval       ai-service/eval/photos (1280 px, already downscaled): a lower bound
    fullres    ai-service/eval/photos_fullres (real phone photos). When that folder is
               empty, the eval photos upscaled to 4032 px on the longest side, labelled
               "upscaled (underestimate)": upscaled detail compresses better than real.

Each photo: POST /meals/recognitions timed from the start of the request to the full
answer, sequentially, one load account; then DELETE of the recognition (not timed).
This calls the real Gemini API through ai-service: it is billed.

    photo_probe.py run --profile 4g --set fullres
    photo_probe.py selftest --profile 4g    # not billed: 1 MB of random bytes -> 422
    photo_probe.py summary                  # table of every run in results/<date>-photo/

Results: scripts/loadtest/results/<date>-photo/<set>-<profile>.csv plus summary.json.
"""

import argparse
import csv
import io
import json
import math
import os
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import requests
from PIL import Image

API = "/api/v1"
HOST = os.environ.get("LOGIN_HOST", "http://backend:8000").rstrip("/")
EMAIL = os.environ.get("PROBE_EMAIL", "load-001@example.com")
PASSWORD = os.environ.get("LOAD_PASSWORD", "load12345")
EVAL_DIR = Path(os.environ.get("EVAL_DIR", "/mnt/eval"))
RESULTS = Path(os.environ.get("RESULTS_DIR", "/mnt/loadtest/results"))
APP_JPEG_QUALITY = 70  # expo-image-picker quality 0.7
UPSCALE_LONG_SIDE = 4032  # a 12 MP phone camera (4032 x 3024)
MIN_FULLRES_SIDE = 2000  # a camera original is larger; the eval set is 1280 px
PHOTOS = 20
LIMIT_S = 10.0  # NFR-PERF
REQUEST_TIMEOUT_S = 60


@dataclass(frozen=True)
class Profile:
    name: str
    rate_kbit: int | None
    delay_ms: int | None


PROFILES = {
    "unshaped": Profile("unshaped", None, None),
    "4g": Profile("4g", 2000, 100),
    "slow4g": Profile("slow4g", 750, 150),
}


# ---------------------------------------------------------------- shaping


def shape(profile: Profile) -> str:
    subprocess.run(["tc", "qdisc", "del", "dev", "eth0", "root"], capture_output=True)
    if profile.rate_kbit is not None:
        subprocess.run(
            [
                "tc", "qdisc", "add", "dev", "eth0", "root", "netem",
                "rate", f"{profile.rate_kbit}kbit", "delay", f"{profile.delay_ms}ms",
            ],
            check=True,
        )  # fmt: skip
    shown = subprocess.run(
        ["tc", "qdisc", "show", "dev", "eth0"], capture_output=True, text=True, check=True
    )
    return shown.stdout.strip()


# ---------------------------------------------------------------- photos


@dataclass(frozen=True)
class Photo:
    name: str
    width: int
    height: int
    data: bytes


def _encode(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, format="JPEG", quality=APP_JPEG_QUALITY)
    return out.getvalue()


def photos(photo_set: str) -> tuple[str, list[Photo]]:
    """The set's label and its first PHOTOS photos, re-encoded like the app."""
    fullres = sorted(p for p in (EVAL_DIR / "photos_fullres").glob("*") if p.is_file())
    if photo_set == "fullres" and fullres:
        label, sources, upscale = "fullres (phone originals)", fullres, False
    else:
        sources = sorted(p for p in (EVAL_DIR / "photos").glob("*.jpg"))
        upscale = photo_set == "fullres"
        label = "fullres upscaled (underestimate)" if upscale else "eval (lower bound)"
    result = []
    for path in sources[:PHOTOS]:
        with Image.open(path) as image:
            image.load()
            if upscale:
                factor = UPSCALE_LONG_SIDE / max(image.size)
                size = (round(image.width * factor), round(image.height * factor))
                image = image.resize(size, Image.Resampling.LANCZOS)
            result.append(Photo(path.name, image.width, image.height, _encode(image)))
    if not result:
        raise SystemExit(f"no photos in {EVAL_DIR}")
    if not upscale and photo_set == "fullres":
        small = [p.name for p in result if max(p.width, p.height) < MIN_FULLRES_SIDE]
        if small:  # e.g. copies of the 1280 px eval set: refused before any billed call
            raise SystemExit(
                f"photos_fullres holds {len(small)} photo(s) under {MIN_FULLRES_SIDE} px on the "
                f"longest side ({', '.join(small[:3])}...): put the camera originals there"
            )
    return label, result


# ---------------------------------------------------------------- API


def login(session: requests.Session) -> None:
    response = session.post(
        f"{HOST}{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30
    )
    response.raise_for_status()
    session.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


def upload(session: requests.Session, name: str, data: bytes) -> tuple[int, float, dict]:
    started = time.perf_counter()
    response = session.post(
        f"{HOST}{API}/meals/recognitions",
        files={"photo": (name, data, "image/jpeg")},
        data={"meal_type": "lunch"},
        timeout=REQUEST_TIMEOUT_S,
    )
    body = response.content  # the full answer is read before the clock stops
    elapsed = time.perf_counter() - started
    return response.status_code, elapsed, json.loads(body) if body else {}


def nearest_rank(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


# ---------------------------------------------------------------- commands


def out_dir() -> Path:
    path = RESULTS / f"{date.today().isoformat()}-photo"
    path.mkdir(parents=True, exist_ok=True)
    return path


def run(profile: Profile, photo_set: str) -> int:
    label, batch = photos(photo_set)
    session = requests.Session()
    login(session)  # before shaping: not measured
    qdisc = shape(profile)
    print(f"{photo_set} [{label}] on {profile.name}: {qdisc}")
    path = out_dir() / f"{photo_set}-{profile.name}.csv"
    rows = []
    try:
        for photo in batch:
            status, elapsed, body = upload(session, photo.name, photo.data)
            transfer = (
                len(photo.data) * 8 / (profile.rate_kbit * 1000) if profile.rate_kbit else None
            )
            discarded = None
            if status == 201:
                deleted = session.delete(
                    f"{HOST}{API}/meals/recognitions/{body['id']}", timeout=REQUEST_TIMEOUT_S
                )
                discarded = deleted.status_code
            rows.append(
                {
                    "set": photo_set,
                    "set_label": label,
                    "profile": profile.name,
                    "file": photo.name,
                    "width": photo.width,
                    "height": photo.height,
                    "bytes": len(photo.data),
                    "status": status,
                    "total_s": round(elapsed, 3),
                    "transfer_s": round(transfer, 3) if transfer is not None else "",
                    "items": len(body.get("recognised_items", [])) if status == 201 else "",
                    "delete_status": discarded or "",
                }
            )
            print(
                f"  {photo.name:<40} {len(photo.data) / 1e6:6.2f} MB  {status}  {elapsed:6.2f} s"
                f"  delete {discarded}"
            )
    finally:
        shape(PROFILES["unshaped"])
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"-> {path}")
    return 0


def selftest(profile: Profile) -> int:
    """Not billed: a 1 MB non-image upload is refused (422) after the whole body is read."""
    session = requests.Session()
    login(session)
    print(shape(profile))
    try:
        size = 1_000_000
        status, small, _ = upload(session, "noise.jpg", os.urandom(1000))
        status_big, big, _ = upload(session, "noise.jpg", os.urandom(size))
    finally:
        shape(PROFILES["unshaped"])
    expected = size * 8 / (profile.rate_kbit * 1000) if profile.rate_kbit else 0
    print(f"1 kB: {status} in {small:.2f} s (about one request RTT plus server time)")
    print(f"1 MB: {status_big} in {big:.2f} s; at the profile rate {expected:.2f} s expected")
    return 0 if status == status_big == 422 else 1


def summary() -> int:
    folder = out_dir()
    runs = {}
    for path in sorted(folder.glob("*-*.csv")):
        with path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows:
            runs[path.stem] = rows
    unshaped_median = {
        rows[0]["set"]: statistics.median(float(r["total_s"]) for r in rows if r["status"] == "201")
        for rows in runs.values()
        if rows[0]["profile"] == "unshaped" and any(r["status"] == "201" for r in rows)
    }
    table = []
    for key, rows in runs.items():
        ok = [r for r in rows if r["status"] == "201"]
        times = [float(r["total_s"]) for r in ok]
        sizes = [int(r["bytes"]) for r in rows]
        transfers = [float(r["transfer_s"]) for r in ok if r["transfer_s"]]
        median = statistics.median(times) if times else None
        base = unshaped_median.get(rows[0]["set"])
        share = (
            (median - base) / median
            if median and base and rows[0]["profile"] != "unshaped"
            else None
        )
        entry = {
            "run": key,
            "set": rows[0]["set_label"],
            "profile": rows[0]["profile"],
            "photos": len(rows),
            "answered": len(ok),
            "size_median_mb": round(statistics.median(sizes) / 1e6, 2),
            "size_max_mb": round(max(sizes) / 1e6, 2),
            "median_s": round(median, 2) if median else None,
            "p95_s": round(nearest_rank(times, 95), 2) if times else None,
            "max_s": round(max(times), 2) if times else None,
            "upload_share": round(share, 2) if share is not None else None,
            "transfer_median_s": round(statistics.median(transfers), 2) if transfers else None,
            "pass": bool(times) and len(ok) == len(rows) and nearest_rank(times, 95) <= LIMIT_S,
        }
        table.append(entry)
        print(
            f"{key:<18} {entry['set']:<34} n={entry['answered']}/{entry['photos']}"
            f"  size {entry['size_median_mb']} MB (max {entry['size_max_mb']})"
            f"  median/p95/max {entry['median_s']}/{entry['p95_s']}/{entry['max_s']} s"
            f"  upload share {entry['upload_share']}  size*8/rate {entry['transfer_median_s']} s"
            f"  {'PASS' if entry['pass'] else 'FAIL'}"
        )
    (folder / "summary.json").write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T-04 photo probe")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--profile", choices=PROFILES, required=True)
    r.add_argument("--set", choices=("eval", "fullres"), required=True, dest="photo_set")
    s = sub.add_parser("selftest")
    s.add_argument("--profile", choices=PROFILES, default="4g")
    sub.add_parser("summary")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run(PROFILES[args.profile], args.photo_set)
    if args.command == "selftest":
        return selftest(PROFILES[args.profile])
    return summary()


if __name__ == "__main__":
    sys.exit(main())
