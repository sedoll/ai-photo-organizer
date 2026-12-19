from __future__ import annotations

from pathlib import Path

from .core import (
    apply_plan, generate_reports, human_bytes, load_place_map,
    plan_organization, scan_folder, summarise,
)


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:  # pragma: no cover
        print(f"GUI를 열 수 없습니다: {exc}\nCLI를 사용하세요: python -m ai_photo_organizer --help")
        return 2

    root = tk.Tk()
    root.title("AI 사진 정리")
    root.geometry("760x560")
    root.minsize(640, 480)

    source = tk.StringVar()
    destination = tk.StringVar()
    place_map_path = tk.StringVar()
    by_location = tk.BooleanVar(value=False)
    mode = tk.StringVar(value="copy")
    best_per_event = tk.IntVar(value=3)
    gap_hours = tk.DoubleVar(value=3.0)
    state: dict = {}

    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    def row(r: int, label: str, var: tk.StringVar, browse) -> None:
        ttk.Label(frame, text=label).grid(row=r, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=var).grid(row=r, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(frame, text="찾아보기", command=browse).grid(row=r, column=2, pady=5)

    def pick_dir(var: tk.StringVar) -> None:
        chosen = filedialog.askdirectory()
        if chosen:
            var.set(chosen)

    def pick_file() -> None:
        chosen = filedialog.askopenfilename(filetypes=[("JSON", "*.json"), ("모든 파일", "*.*")])
        if chosen:
            place_map_path.set(chosen)

    row(0, "원본 폴더", source, lambda: pick_dir(source))
    row(1, "결과 폴더", destination, lambda: pick_dir(destination))
    row(2, "장소 이름 파일(선택)", place_map_path, pick_file)

    options = ttk.LabelFrame(frame, text="옵션", padding=10)
    options.grid(row=3, column=0, columnspan=3, sticky="ew", pady=10)
    ttk.Checkbutton(options, text="날짜 아래 GPS 위치 폴더도 만들기", variable=by_location).grid(row=0, column=0, sticky="w")
    ttk.Label(options, text="이벤트당 베스트컷").grid(row=0, column=1, padx=(24, 4))
    ttk.Spinbox(options, from_=0, to=20, width=5, textvariable=best_per_event).grid(row=0, column=2)
    ttk.Label(options, text="이벤트 시간 간격(시간)").grid(row=1, column=1, padx=(24, 4), pady=6)
    ttk.Spinbox(options, from_=0.5, to=24, increment=0.5, width=5, textvariable=gap_hours).grid(row=1, column=2, pady=6)
    ttk.Radiobutton(options, text="복사 (원본 유지, 권장)", variable=mode, value="copy").grid(row=1, column=0, sticky="w", pady=6)
    ttk.Radiobutton(options, text="이동 (원본 사라짐)", variable=mode, value="move").grid(row=2, column=0, sticky="w")

    log = tk.Text(frame, height=16, wrap="word")
    log.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=8)
    frame.rowconfigure(4, weight=1)
    log.insert("end", "1) 원본/결과 폴더를 고르세요.\n2) [미리보기]로 개수와 중복 용량을 확인하세요.\n"
                      "3) 괜찮으면 [정리 실행]을 누르세요. 기본값은 복사라 원본이 유지됩니다.\n")

    def write(text: str) -> None:
        log.insert("end", text + "\n")
        log.see("end")
        root.update_idletasks()

    def build_plan():
        if not source.get() or not destination.get():
            raise ValueError("원본 폴더와 결과 폴더를 모두 골라 주세요.")
        place_map = load_place_map(place_map_path.get() or None)
        photos = scan_folder(source.get(), exclude=destination.get())
        plan = plan_organization(
            photos, destination.get(), by_location=by_location.get(),
            best_per_event=best_per_event.get(), gap_hours=gap_hours.get(), place_map=place_map,
        )
        return photos, plan, place_map

    def preview() -> None:
        try:
            photos, plan, place_map = build_plan()
            state.update(photos=photos, plan=plan, place_map=place_map)
            s = summarise(photos, plan, gap_hours.get())
            write(f"\n미리보기: 사진 {s['photo_count']}장 ({human_bytes(s['total_bytes'])}), "
                  f"{s['days']}일, 이벤트 {s['events']}개, GPS {s['with_gps']}장")
            write(f"정확히 같은 중복 {s['exact_duplicate_files']}장 · 검토 후 확보 가능 "
                  f"{human_bytes(s['reclaimable_bytes'])} · 베스트컷 {s['best_cuts']}장")
            write("아직 아무 파일도 복사/이동하지 않았습니다.")
        except Exception as exc:
            messagebox.showerror("오류", str(exc))

    def run() -> None:
        try:
            photos, plan, place_map = build_plan()  # always rebuild from current options
            if mode.get() == "move" and not messagebox.askyesno(
                "이동 확인", "이동하면 원본 폴더에서 사진이 사라집니다. 계속할까요?"
            ):
                return
            apply_plan(plan, mode=mode.get(), dry_run=False)
            reports = generate_reports(photos, destination.get(), plan=plan,
                                       place_map=place_map, gap_hours=gap_hours.get())
            write(f"\n완료했습니다. 일정표: {reports['html']}")
            messagebox.showinfo("완료", f"정리가 끝났습니다.\n일정표: {reports['html']}")
        except Exception as exc:
            messagebox.showerror("오류", str(exc))

    buttons = ttk.Frame(frame)
    buttons.grid(row=5, column=0, columnspan=3, sticky="e")
    ttk.Button(buttons, text="미리보기", command=preview).pack(side="left", padx=4)
    ttk.Button(buttons, text="정리 실행", command=run).pack(side="left", padx=4)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
