"""Core logic for AI Photo Organizer.

No mandatory third-party dependency. If Pillow is installed it is used for
EXIF/GPS, dimensions, a simple average-hash and image-quality heuristics.
Without Pillow the program still works with file modification times and
exact (SHA-256) duplicate detection.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import json
import math
import os
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

try:  # Optional, but strongly recommended.
    from PIL import Image, ExifTags  # type: ignore
except Exception:  # pragma: no cover - exercised only without Pillow
    Image = None  # type: ignore
    ExifTags = None  # type: ignore

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif"}


@dataclass
class PhotoInfo:
    path: Path
    size: int
    modified_at: datetime
    taken_at: datetime
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    sha256: str = ""
    ahash: Optional[int] = None
    score: float = 0.0
    score_parts: dict = field(default_factory=dict)

    @property
    def day(self) -> str:
        return self.taken_at.strftime("%Y-%m-%d")

    @property
    def location_key(self) -> Optional[str]:
        if self.latitude is None or self.longitude is None:
            return None
        return f"{self.latitude:.2f},{self.longitude:.2f}"


@dataclass
class PlanEntry:
    source: Path
    destination: Path
    kind: str  # organized | duplicate | best_cut
    photo: PhotoInfo


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_exif_datetime(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "ignore")
    value = str(value).strip().strip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None


def _dms_to_decimal(values, ref) -> Optional[float]:
    try:
        degrees, minutes, seconds = [float(v) for v in values]
        result = degrees + minutes / 60.0 + seconds / 3600.0
        if str(ref).upper() in {"S", "W"}:
            result = -result
        return result
    except Exception:
        return None


def _read_with_pillow(path: Path, info: PhotoInfo) -> None:
    if Image is None:
        return
    try:
        with Image.open(path) as img:
            info.width, info.height = img.size
            # Average hash (perceptual-ish): robust to tiny re-encodes/resizes.
            try:
                small = img.convert("L").resize((8, 8))
                pixels = list(small.getdata())
                avg = sum(pixels) / len(pixels)
                bits = 0
                for pixel in pixels:
                    bits = (bits << 1) | (1 if pixel >= avg else 0)
                info.ahash = bits
            except Exception:
                pass
            info.score, info.score_parts = _score_image(img, info)
            try:
                exif = img.getexif()
            except Exception:
                exif = None
            if exif:
                # 36867 DateTimeOriginal, 36868 CreateDate, 306 DateTime
                for tag in (36867, 36868, 306):
                    parsed = _parse_exif_datetime(exif.get(tag))
                    if parsed:
                        info.taken_at = parsed
                        break
                gps = {}
                try:
                    gps = exif.get_ifd(34853) or {}
                except Exception:
                    raw = exif.get(34853)
                    if isinstance(raw, dict):
                        gps = raw
                if gps:
                    # GPS tags: 1 LatRef, 2 Lat, 3 LonRef, 4 Lon
                    info.latitude = _dms_to_decimal(gps.get(2), gps.get(1, "N"))
                    info.longitude = _dms_to_decimal(gps.get(4), gps.get(3, "E"))
    except Exception:
        # HEIC without a plugin, corrupt files, etc.: keep mtime fallback.
        return


def _score_image(img, info: PhotoInfo) -> tuple[float, dict]:
    """Heuristic 0..100 score: sharpness + brightness + resolution.

    This is intentionally transparent and offline. It is not a cloud-AI
    aesthetic judgement; it favours sharp, well-exposed, larger images.
    """
    try:
        gray = img.convert("L")
        gray.thumbnail((256, 256))
        w, h = gray.size
        pixels = list(gray.getdata())
        brightness = sum(pixels) / max(1, len(pixels))
        # Mean absolute horizontal/vertical gradient as a sharpness proxy.
        grad_total = 0
        grad_count = 0
        for y in range(h):
            row = y * w
            for x in range(w - 1):
                grad_total += abs(pixels[row + x + 1] - pixels[row + x])
                grad_count += 1
        for y in range(h - 1):
            row = y * w
            nxt = (y + 1) * w
            for x in range(w):
                grad_total += abs(pixels[nxt + x] - pixels[row + x])
                grad_count += 1
        gradient = grad_total / max(1, grad_count)
    except Exception:
        brightness, gradient = 128.0, 0.0
    sharpness_score = min(50.0, math.log1p(gradient) * 14.0)
    brightness_score = max(0.0, 25.0 - abs(brightness - 128.0) / 128.0 * 25.0)
    megapixels = ((info.width or 0) * (info.height or 0)) / 1_000_000.0
    resolution_score = min(20.0, math.log1p(megapixels) * 8.0) if megapixels else 0.0
    size_score = min(5.0, math.log1p(info.size / 1024.0) / 2.0)
    total = round(sharpness_score + brightness_score + resolution_score + size_score, 2)
    return total, {
        "sharpness": round(sharpness_score, 2),
        "brightness": round(brightness_score, 2),
        "resolution": round(resolution_score, 2),
        "file_size": round(size_score, 2),
        "mean_brightness": round(brightness, 1),
        "gradient": round(gradient, 2),
    }


def _fallback_score(info: PhotoInfo) -> None:
    # Without Pillow we only know file size; keep ordering stable/useful.
    info.score = round(min(100.0, math.log1p(info.size / 1024.0) * 10.0), 2)
    info.score_parts = {"file_size_only": info.score}


def scan_folder(root: str | Path, recursive: bool = True, exclude: str | Path | None = None) -> list[PhotoInfo]:
    root = Path(root).expanduser()
    if not root.exists():
        raise FileNotFoundError(f"폴더를 찾을 수 없습니다: {root}")
    exclude_resolved = Path(exclude).expanduser().resolve() if exclude else None
    candidates: Iterable[Path]
    if root.is_file():
        candidates = [root]
    elif recursive:
        candidates = root.rglob("*")
    else:
        candidates = root.glob("*")
    photos: list[PhotoInfo] = []
    for path in candidates:
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        if exclude_resolved:
            try:
                path.resolve().relative_to(exclude_resolved)
                continue
            except ValueError:
                pass
        stat = path.stat()
        modified = datetime.fromtimestamp(stat.st_mtime)
        info = PhotoInfo(path=path, size=stat.st_size, modified_at=modified, taken_at=modified)
        info.sha256 = _sha256(path)
        _read_with_pillow(path, info)
        if Image is None or (info.width is None and info.score == 0):
            _fallback_score(info)
        photos.append(info)
    photos.sort(key=lambda p: (p.taken_at, str(p.path).lower()))
    return photos


def cluster_events(photos: list[PhotoInfo], gap_hours: float = 3.0) -> list[list[PhotoInfo]]:
    """Split chronologically sorted photos when the time gap is large."""
    if not photos:
        return []
    ordered = sorted(photos, key=lambda p: (p.taken_at, str(p.path).lower()))
    events: list[list[PhotoInfo]] = [[ordered[0]]]
    gap = timedelta(hours=gap_hours)
    for photo in ordered[1:]:
        if photo.taken_at - events[-1][-1].taken_at > gap:
            events.append([photo])
        else:
            events[-1].append(photo)
    return events


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def find_duplicates(photos: list[PhotoInfo], near_threshold: int = 5) -> dict:
    """Return exact groups, near-duplicate groups and reclaimable bytes.

    Near-duplicates are reported for review only; planning treats only
    exact SHA-256 duplicates as duplicates, so similar burst shots are
    never silently removed from the organised set.
    """
    by_hash: dict[str, list[PhotoInfo]] = defaultdict(list)
    for photo in photos:
        if photo.sha256:
            by_hash[photo.sha256].append(photo)
    exact_groups = [sorted(g, key=lambda p: str(p.path)) for g in by_hash.values() if len(g) > 1]
    exact_extra = [p for group in exact_groups for p in group[1:]]
    reclaimable = sum(p.size for p in exact_extra)

    near_groups: list[list[PhotoInfo]] = []
    used: set[int] = set()
    hashed = [p for p in photos if p.ahash is not None]
    for i, photo in enumerate(hashed):
        if id(photo) in used:
            continue
        group = [photo]
        for other in hashed[i + 1:]:
            if other.sha256 == photo.sha256:
                continue
            if _hamming(photo.ahash or 0, other.ahash or 0) <= near_threshold:
                group.append(other)
        if len(group) > 1:
            near_groups.append(group)
            used.update(id(p) for p in group)
    return {
        "exact_groups": exact_groups,
        "exact_extra": exact_extra,
        "near_groups": near_groups,
        "reclaimable_bytes": reclaimable,
    }


def select_best_cuts(photos: list[PhotoInfo], per_event: int = 3, gap_hours: float = 3.0) -> list[PhotoInfo]:
    if per_event <= 0:
        return []
    # Do not let exact duplicates fill the best-cut slots.
    duplicates = set(id(p) for p in find_duplicates(photos)["exact_extra"])
    chosen: list[PhotoInfo] = []
    for event in cluster_events(photos, gap_hours=gap_hours):
        ranked = sorted(
            [p for p in event if id(p) not in duplicates],
            key=lambda p: (-p.score, p.taken_at, str(p.path).lower()),
        )
        chosen.extend(ranked[:per_event])
    return sorted(chosen, key=lambda p: (p.taken_at, str(p.path).lower()))


def load_place_map(path: str | Path | None) -> dict[str, str]:
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("장소 이름 파일은 JSON 객체여야 합니다. 예: {\"37.57,126.98\": \"서울\"}")
    return {str(k).strip(): str(v).strip() for k, v in data.items()}


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned or "unknown"


def place_label(photo: PhotoInfo, place_map: dict[str, str] | None = None) -> str:
    if photo.latitude is None or photo.longitude is None:
        return "위치없음"
    place_map = place_map or {}
    for precision in (2, 1, 0):
        key = f"{photo.latitude:.{precision}f},{photo.longitude:.{precision}f}"
        if key in place_map:
            return _safe_name(place_map[key])
    return f"GPS_{photo.latitude:.2f}_{photo.longitude:.2f}"


def _unique_destination(path: Path, reserved: set[Path]) -> Path:
    candidate = path
    counter = 1
    while candidate in reserved or candidate.exists():
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        counter += 1
    reserved.add(candidate)
    return candidate


def plan_organization(
    photos: list[PhotoInfo],
    destination: str | Path,
    by_location: bool = False,
    best_per_event: int = 3,
    gap_hours: float = 3.0,
    place_map: dict[str, str] | None = None,
) -> list[PlanEntry]:
    dest = Path(destination).expanduser()
    duplicate_ids = set(id(p) for p in find_duplicates(photos)["exact_extra"])
    best_ids = set(id(p) for p in select_best_cuts(photos, best_per_event, gap_hours))
    reserved: set[Path] = set()
    plan: list[PlanEntry] = []
    for photo in sorted(photos, key=lambda p: (p.taken_at, str(p.path).lower())):
        if id(photo) in duplicate_ids:
            target = dest / "_duplicates" / photo.day / photo.path.name
            plan.append(PlanEntry(photo.path, _unique_destination(target, reserved), "duplicate", photo))
            continue
        folder = dest / photo.day
        if by_location:
            folder = folder / place_label(photo, place_map)
        target = folder / photo.path.name
        plan.append(PlanEntry(photo.path, _unique_destination(target, reserved), "organized", photo))
        if id(photo) in best_ids:
            best_target = dest / "_best_cuts" / photo.day / photo.path.name
            plan.append(PlanEntry(photo.path, _unique_destination(best_target, reserved), "best_cut", photo))
    return plan


def apply_plan(plan: list[PlanEntry], mode: str = "copy", dry_run: bool = True) -> list[PlanEntry]:
    if mode not in {"copy", "move"}:
        raise ValueError("mode는 copy 또는 move여야 합니다.")
    if dry_run:
        return plan
    # For move mode, a photo may appear twice (organised + best cut).
    # Move the organised copy last so best cuts can still be copied first.
    ordered = sorted(plan, key=lambda e: 1 if (mode == "move" and e.kind == "organized") else 0)
    moved_sources: dict[Path, Path] = {}
    for entry in ordered:
        entry.destination.parent.mkdir(parents=True, exist_ok=True)
        source = moved_sources.get(entry.source, entry.source)
        if mode == "move" and entry.kind in {"organized", "duplicate"}:
            shutil.move(str(source), str(entry.destination))
            moved_sources[entry.source] = entry.destination
        else:
            shutil.copy2(source, entry.destination)
    return plan


def summarise(photos: list[PhotoInfo], plan: list[PlanEntry] | None = None, gap_hours: float = 3.0) -> dict:
    duplicates = find_duplicates(photos)
    return {
        "photo_count": len(photos),
        "total_bytes": sum(p.size for p in photos),
        "days": len({p.day for p in photos}),
        "events": len(cluster_events(photos, gap_hours)),
        "with_gps": sum(1 for p in photos if p.latitude is not None),
        "exact_duplicate_groups": len(duplicates["exact_groups"]),
        "exact_duplicate_files": len(duplicates["exact_extra"]),
        "near_duplicate_groups": len(duplicates["near_groups"]),
        "reclaimable_bytes": duplicates["reclaimable_bytes"],
        "planned_files": len(plan or []),
        "best_cuts": sum(1 for e in (plan or []) if e.kind == "best_cut"),
    }


def human_bytes(value: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{value} B"


def _thumbnail_data_uri(photo: PhotoInfo) -> str:
    if Image is None:
        return ""
    try:
        with Image.open(photo.path) as img:
            thumb = img.convert("RGB")
            thumb.thumbnail((180, 180))
            buffer = io.BytesIO()
            thumb.save(buffer, format="JPEG", quality=72)
            return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:
        return ""


def generate_reports(
    photos: list[PhotoInfo],
    destination: str | Path,
    plan: list[PlanEntry] | None = None,
    place_map: dict[str, str] | None = None,
    gap_hours: float = 3.0,
    embed_thumbnails: bool = True,
    thumbnail_limit: int = 300,
) -> dict[str, Path]:
    """Write itinerary.html/.md and photos.csv into destination."""
    dest = Path(destination).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    organised = {id(e.photo): e.destination for e in (plan or []) if e.kind == "organized"}
    duplicate_ids = set(id(p) for p in find_duplicates(photos)["exact_extra"])
    best_ids = set(id(p) for p in select_best_cuts(photos, 3, gap_hours))
    summary = summarise(photos, plan, gap_hours)

    csv_path = dest / "photos.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["taken_at", "day", "file", "organized_path", "location", "latitude", "longitude",
                         "width", "height", "size_bytes", "score", "is_exact_duplicate", "is_best_cut"])
        for p in photos:
            target = organised.get(id(p))
            writer.writerow([
                p.taken_at.isoformat(sep=" "), p.day, str(p.path),
                str(target.relative_to(dest)) if target else "",
                place_label(p, place_map),
                "" if p.latitude is None else f"{p.latitude:.6f}",
                "" if p.longitude is None else f"{p.longitude:.6f}",
                p.width or "", p.height or "", p.size, p.score,
                id(p) in duplicate_ids, id(p) in best_ids,
            ])

    md_lines = [
        "# 여행 사진 일정표",
        "",
        f"- 사진 {summary['photo_count']}장 · {human_bytes(summary['total_bytes'])} · {summary['days']}일 · 이벤트 {summary['events']}개",
        f"- 정확히 같은 중복 {summary['exact_duplicate_files']}장 · 검토 후 확보 가능 {human_bytes(summary['reclaimable_bytes'])}",
        "",
    ]
    current_day = None
    for event_index, event in enumerate(cluster_events(photos, gap_hours), 1):
        day = event[0].day
        if day != current_day:
            md_lines += [f"## {day}", ""]
            current_day = day
        locations = sorted({place_label(p, place_map) for p in event})
        md_lines.append(
            f"### 이벤트 {event_index} · {event[0].taken_at:%H:%M}–{event[-1].taken_at:%H:%M} · "
            f"{', '.join(locations)} · {len(event)}장"
        )
        for p in event:
            marks = []
            if id(p) in best_ids:
                marks.append("베스트컷")
            if id(p) in duplicate_ids:
                marks.append("중복")
            suffix = f" ({', '.join(marks)})" if marks else ""
            md_lines.append(f"- {p.taken_at:%H:%M:%S} `{p.path.name}` · 점수 {p.score}{suffix}")
        md_lines.append("")
    md_path = dest / "itinerary.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    cards = []
    thumb_count = 0
    current_day = None
    for event_index, event in enumerate(cluster_events(photos, gap_hours), 1):
        if event[0].day != current_day:
            current_day = event[0].day
            cards.append(f"<h2>{html.escape(current_day)}</h2>")
        locations = ", ".join(sorted({place_label(p, place_map) for p in event}))
        cards.append(
            f"<section><h3>이벤트 {event_index} · {event[0].taken_at:%H:%M}–{event[-1].taken_at:%H:%M} · "
            f"{html.escape(locations)} · {len(event)}장</h3><div class='grid'>"
        )
        for p in event:
            target = organised.get(id(p))
            href = target.relative_to(dest).as_posix() if target else p.path.as_uri()
            thumb = ""
            if embed_thumbnails and thumb_count < thumbnail_limit:
                thumb = _thumbnail_data_uri(p)
                if thumb:
                    thumb_count += 1
            img = f"<img src='{thumb}' alt=''>" if thumb else "<div class='noimg'>미리보기 없음</div>"
            marks = " · 베스트컷" if id(p) in best_ids else (" · 중복" if id(p) in duplicate_ids else "")
            cards.append(
                f"<figure><a href='{html.escape(href, quote=True)}'>{img}</a>"
                f"<figcaption>{p.taken_at:%H:%M:%S}<br>{html.escape(p.path.name)}<br>"
                f"점수 {p.score}{marks}</figcaption></figure>"
            )
        cards.append("</div></section>")
    html_doc = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>여행 사진 일정표</title>
<style>body{{font-family:system-ui,-apple-system,'Malgun Gothic',sans-serif;margin:24px;background:#f7f7f8;color:#222}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:14px}}
figure{{background:white;border:1px solid #ddd;border-radius:12px;padding:8px;margin:0}}
img,.noimg{{width:100%;height:140px;object-fit:cover;border-radius:8px;background:#eee;display:flex;align-items:center;justify-content:center}}
figcaption{{font-size:13px;margin-top:6px;word-break:break-all}}section{{margin-bottom:28px}}</style></head>
<body><h1>여행 사진 일정표</h1>
<p>사진 {summary['photo_count']}장 · {human_bytes(summary['total_bytes'])} · {summary['days']}일 · 이벤트 {summary['events']}개<br>
정확히 같은 중복 {summary['exact_duplicate_files']}장 · 검토 후 확보 가능 {human_bytes(summary['reclaimable_bytes'])}</p>
{''.join(cards)}
</body></html>"""
    html_path = dest / "itinerary.html"
    html_path.write_text(html_doc, encoding="utf-8")
    return {"html": html_path, "markdown": md_path, "csv": csv_path}
