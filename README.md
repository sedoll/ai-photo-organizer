# AI 사진 정리 (AI Photo Organizer)

여행 사진이 수천 장 쌓였을 때, 날짜별로 폴더를 나누고 중복과 베스트컷을 찾아
여행 일정표까지 만들어 주는 오프라인 프로그램입니다. 사진은 외부 서버로
보내지 않으며, 기본값은 **복사**라 원본이 그대로 유지됩니다.

## 할 수 있는 일

- 하위 폴더까지 사진 스캔 (JPG, JPEG, PNG, WebP, BMP, GIF, TIFF, HEIC/HEIF 시도)
- EXIF 촬영 날짜와 GPS 읽기 (Pillow 설치 시). 없으면 파일 수정 시간 사용
- `YYYY-MM-DD` 날짜 폴더로 정리, 원하면 날짜 아래 GPS 위치 폴더 추가
- 시간 간격(기본 3시간)으로 이벤트를 나눠 베스트컷 선정
  - 선명도, 밝기, 해상도, 파일 크기를 이용한 투명한 휴리스틱 점수
  - 클라우드 AI의 미적 판단이 아닙니다
- 정확히 같은 중복(SHA-256) 탐지, `_duplicates` 검토 폴더로 분리
- 비슷한 사진 그룹 보고 (자동 삭제하지 않음)
- 중복을 지웠을 때 확보 가능한 용량 계산
- `_best_cuts` 폴더에 베스트컷 복사
- `itinerary.html`, `itinerary.md`, `photos.csv` 여행 일정표 생성
  - HTML에는 작은 썸네일이 포함될 수 있습니다 (기본 최대 300장)
- GUI와 CLI 모두 미리보기(dry-run)가 기본

## 가장 쉬운 사용법 (Windows)

1. Python 3.10 이상을 설치합니다. 설치 화면에서 **Add python.exe to PATH**를 체크하세요.
2. 이 폴더에서 명령 프롬프트 또는 PowerShell을 엽니다.
3. EXIF/GPS와 썸네일을 쓰려면 Pillow를 설치합니다 (권장).

```powershell
py -m pip install -r requirements-optional.txt
```

4. GUI를 실행합니다.

```powershell
py app.py
```

5. 원본 폴더와 결과 폴더를 고르고 **미리보기**를 누릅니다.
6. 개수와 중복 용량을 확인한 뒤 **정리 실행**을 누릅니다.

Pillow가 없어도 실행됩니다. 다만 EXIF 날짜/GPS, 이미지 크기, 비슷한 사진
탐지, 썸네일은 사용할 수 없고 파일 수정 시간과 정확한 중복 탐지만 사용합니다.

## CLI 사용법

미리보기 (아무 파일도 바꾸지 않음):

```powershell
py app.py "D:\여행사진" "D:\정리된사진"
```

실제로 복사해서 정리:

```powershell
py app.py "D:\여행사진" "D:\정리된사진" --apply
```

날짜 아래 GPS 위치 폴더까지 만들기:

```powershell
py app.py "D:\여행사진" "D:\정리된사진" --apply --by-location
```

이동 방식은 원본이 사라지므로 꼭 필요할 때만 쓰세요.

```powershell
py app.py "D:\여행사진" "D:\정리된사진" --apply --move
```

주요 옵션:

| 옵션 | 설명 |
| --- | --- |
| `--apply` | 실제로 실행. 없으면 미리보기 |
| `--move` | 복사 대신 이동 |
| `--by-location` | GPS 위치 폴더 추가 |
| `--best-per-event N` | 이벤트당 베스트컷 개수 (기본 3, 0이면 끔) |
| `--gap-hours N` | 새 이벤트로 나눌 시간 간격 (기본 3) |
| `--place-map 파일.json` | GPS 좌표를 장소 이름으로 바꾸기 |
| `--no-recursive` | 하위 폴더 제외 |
| `--no-thumbnails` | HTML 썸네일 제외 |

## 결과 폴더 구조

```text
정리된사진/
├─ 2026-05-01/
│  └─ IMG_0001.jpg
├─ 2026-05-02/
│  └─ IMG_0100.jpg
├─ _best_cuts/
│  └─ 2026-05-01/
├─ _duplicates/          # 정확히 같은 중복, 직접 확인 후 삭제 여부 결정
├─ itinerary.html        # 날짜·시간·장소별 일정표
├─ itinerary.md
└─ photos.csv
```

## GPS 장소 이름

외부 지도 API를 쓰지 않으므로 기본 폴더 이름은 `GPS_37.57_126.98`처럼
좌표 클러스터로 표시됩니다. 자주 가는 장소는 JSON 파일로 이름을 붙일 수
있습니다. `places.example.json`을 복사해 수정하세요.

```json
{
  "37.57,126.98": "서울",
  "35.18,129.08": "부산"
}
```

```powershell
py app.py "D:\여행사진" "D:\정리된사진" --apply --by-location --place-map places.json
```

좌표는 소수점 2자리, 1자리, 0자리 순으로 맞춰 봅니다.

## exe로 만들기 (선택)

PyInstaller를 쓰면 Python이 없는 PC에서도 실행할 수 있습니다.

```powershell
py -m pip install pyinstaller pillow
py -m PyInstaller --onefile --windowed --name AIPhotoOrganizer app.py
```

완성 파일은 `dist\AIPhotoOrganizer.exe`에 생깁니다.

## 테스트

```powershell
py -m unittest discover -s tests -v
```

## 주의와 한계

- 원본은 기본적으로 삭제하지 않습니다. `_duplicates`도 자동 삭제가 아니라
  검토용 폴더입니다.
- 베스트컷 점수는 선명도·밝기·해상도 휴리스틱입니다. 표정이나 구도를
  이해하는 클라우드 AI가 아닙니다.
- GPS 장소 이름은 오프라인이라 좌표로 표시됩니다. 이름은 매핑 파일로 붙이세요.
- HEIC/HEIF는 Pillow 기본 설치만으로 열리지 않을 수 있습니다. 이 경우
  파일 수정 시간 기준으로 정리되며, 필요하면 `pillow-heif` 같은 플러그인을
  별도로 검토하세요.
- 결과 폴더를 원본 폴더 안에 두면 스캔에서 결과 폴더를 제외합니다.
  그래도 별도 폴더 사용을 권장합니다.

## 라이선스

MIT License. 자세한 내용은 `LICENSE`를 보세요.
