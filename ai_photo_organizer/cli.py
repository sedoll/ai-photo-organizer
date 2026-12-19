from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import (
    apply_plan, generate_reports, human_bytes, load_place_map,
    plan_organization, scan_folder, summarise,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-photo-organizer",
        description="여행 사진을 날짜·장소별로 정리하고 중복과 베스트컷을 찾습니다. 기본값은 미리보기(dry-run)입니다.",
    )
    parser.add_argument("source", help="사진이 들어 있는 원본 폴더")
    parser.add_argument("destination", help="정리 결과를 넣을 폴더")
    parser.add_argument("--apply", action="store_true", help="실제로 복사/이동합니다. 없으면 미리보기만 합니다.")
    parser.add_argument("--move", action="store_true", help="복사 대신 이동합니다. 원본이 사라지므로 주의하세요.")
    parser.add_argument("--by-location", action="store_true", help="날짜 폴더 아래 GPS 위치 폴더를 만듭니다.")
    parser.add_argument("--best-per-event", type=int, default=3, help="이벤트마다 베스트컷 개수 (기본 3, 0이면 끔)")
    parser.add_argument("--gap-hours", type=float, default=3.0, help="새 이벤트로 나눌 시간 간격 (기본 3시간)")
    parser.add_argument("--place-map", help='GPS 좌표를 장소 이름으로 바꾸는 JSON 파일. 예: {"37.57,126.98":"서울"}')
    parser.add_argument("--no-recursive", action="store_true", help="하위 폴더를 포함하지 않습니다.")
    parser.add_argument("--no-thumbnails", action="store_true", help="HTML 보고서에 썸네일을 넣지 않습니다.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source, destination = Path(args.source), Path(args.destination)
    try:
        place_map = load_place_map(args.place_map)
        photos = scan_folder(source, recursive=not args.no_recursive, exclude=destination)
        plan = plan_organization(
            photos, destination, by_location=args.by_location,
            best_per_event=args.best_per_event, gap_hours=args.gap_hours, place_map=place_map,
        )
        summary = summarise(photos, plan, args.gap_hours)
    except Exception as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    print(f"사진: {summary['photo_count']}장 ({human_bytes(summary['total_bytes'])})")
    print(f"날짜: {summary['days']}일 · 이벤트: {summary['events']}개 · GPS 있는 사진: {summary['with_gps']}장")
    print(f"정확히 같은 중복: {summary['exact_duplicate_files']}장 "
          f"(검토 후 확보 가능 {human_bytes(summary['reclaimable_bytes'])})")
    print(f"비슷한 사진 그룹: {summary['near_duplicate_groups']}개 (보고만 하고 자동 삭제하지 않음)")
    print(f"베스트컷: {summary['best_cuts']}장 · 만들 파일: {summary['planned_files']}개")

    if not args.apply:
        print("\n미리보기입니다. 아무 파일도 복사/이동하지 않았습니다.")
        print("실제로 정리하려면 같은 명령에 --apply 를 붙이세요.")
        for entry in plan[:20]:
            print(f"  [{entry.kind}] {entry.source.name} -> {entry.destination}")
        if len(plan) > 20:
            print(f"  ... 외 {len(plan) - 20}개")
        return 0

    mode = "move" if args.move else "copy"
    apply_plan(plan, mode=mode, dry_run=False)
    reports = generate_reports(
        photos, destination, plan=plan, place_map=place_map,
        gap_hours=args.gap_hours, embed_thumbnails=not args.no_thumbnails,
    )
    print(f"\n완료: {mode} 방식으로 정리했습니다.")
    print(f"일정표: {reports['html']}")
    print(f"목록 CSV: {reports['csv']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
