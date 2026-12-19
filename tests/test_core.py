import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_photo_organizer.core import (  # noqa: E402
    PhotoInfo, apply_plan, cluster_events, find_duplicates, generate_reports,
    place_label, plan_organization, scan_folder, select_best_cuts, summarise,
)

try:
    from PIL import Image, ImageDraw
except Exception:  # pragma: no cover
    Image = None


def make_image(path: Path, kind: str, mtime: datetime) -> None:
    if Image is not None:
        img = Image.new("RGB", (320, 240), (128, 128, 128))
        draw = ImageDraw.Draw(img)
        if kind == "sharp":
            for x in range(0, 320, 16):
                for y in range(0, 240, 16):
                    if (x // 16 + y // 16) % 2:
                        draw.rectangle([x, y, x + 15, y + 15], fill=(0, 0, 0))
        elif kind == "bright":
            draw.rectangle([0, 0, 320, 240], fill=(250, 250, 250))
        img.save(path, quality=92)
    else:
        path.write_bytes((kind * 200).encode())
    ts = mtime.timestamp()
    os.utime(path, (ts, ts))


@unittest.skipIf(Image is None, "Pillow needed for synthetic images")
class PhotoOrganizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "src"
        self.dest = self.tmp / "out"
        (self.src / "nested").mkdir(parents=True)
        make_image(self.src / "a.jpg", "sharp", datetime(2026, 5, 1, 9, 0))
        make_image(self.src / "b.jpg", "plain", datetime(2026, 5, 1, 9, 30))
        shutil.copy2(self.src / "a.jpg", self.src / "nested" / "a-copy.jpg")
        make_image(self.src / "c.jpg", "bright", datetime(2026, 5, 2, 18, 0))
        (self.src / "note.txt").write_text("ignore me", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_scan_recursive_and_dates(self):
        photos = scan_folder(self.src)
        self.assertEqual(len(photos), 4)
        self.assertEqual({p.day for p in photos}, {"2026-05-01", "2026-05-02"})
        self.assertTrue(all(p.sha256 for p in photos))

    def test_clustering_by_time_gap(self):
        photos = scan_folder(self.src)
        events = cluster_events(photos, gap_hours=3)
        self.assertEqual(len(events), 2)
        self.assertEqual([len(e) for e in events], [3, 1])

    def test_duplicate_detection_and_savings(self):
        photos = scan_folder(self.src)
        result = find_duplicates(photos)
        self.assertEqual(len(result["exact_groups"]), 1)
        self.assertEqual(len(result["exact_extra"]), 1)
        self.assertGreater(result["reclaimable_bytes"], 0)

    def test_best_cuts_exclude_exact_duplicates(self):
        photos = scan_folder(self.src)
        best = select_best_cuts(photos, per_event=1, gap_hours=3)
        self.assertEqual(len(best), 2)
        self.assertEqual(len({p.sha256 for p in best}), 2)

    def test_plan_dry_run_then_apply_copy_keeps_originals(self):
        photos = scan_folder(self.src)
        plan = plan_organization(photos, self.dest, best_per_event=1)
        apply_plan(plan, mode="copy", dry_run=True)
        self.assertFalse(self.dest.exists())
        apply_plan(plan, mode="copy", dry_run=False)
        self.assertTrue((self.src / "a.jpg").exists())
        self.assertTrue((self.dest / "2026-05-01").is_dir())
        self.assertTrue(list((self.dest / "_duplicates").rglob("*.jpg")))
        self.assertTrue(list((self.dest / "_best_cuts").rglob("*.jpg")))
        summary = summarise(photos, plan)
        self.assertEqual(summary["photo_count"], 4)
        self.assertEqual(summary["best_cuts"], 2)

    def test_reports(self):
        photos = scan_folder(self.src)
        plan = plan_organization(photos, self.dest, best_per_event=1)
        apply_plan(plan, mode="copy", dry_run=False)
        reports = generate_reports(photos, self.dest, plan=plan)
        for path in reports.values():
            self.assertTrue(path.exists(), path)
        self.assertIn("여행 사진 일정표", reports["html"].read_text(encoding="utf-8"))
        self.assertIn("2026-05-01", reports["markdown"].read_text(encoding="utf-8"))
        self.assertIn("taken_at", reports["csv"].read_text(encoding="utf-8-sig"))

    def test_place_label_and_mapping(self):
        photo = PhotoInfo(
            path=Path("x.jpg"), size=1, modified_at=datetime(2026, 5, 1),
            taken_at=datetime(2026, 5, 1), latitude=37.5665, longitude=126.9780,
        )
        self.assertEqual(place_label(photo), "GPS_37.57_126.98")
        self.assertEqual(place_label(photo, {"37.6,127.0": "서울"}), "서울")
        photo.latitude = None
        self.assertEqual(place_label(photo), "위치없음")


if __name__ == "__main__":
    unittest.main()
