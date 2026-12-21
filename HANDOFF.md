# Shorts-V2 Production Handoff (새 채팅창 이어받기 가이드)

> 마지막 동기화: 2026-12-17 · 레포: `rrenewstartt-wq/Shorts-V2` (`main`)

---

## 1. 필수 운영 규칙 (사용자 확정 원칙 — 반드시 준수)

1. **한·일 1:1 동시 제작 기본값 (Paired KR + JP)**
   - 별도 지시가 없으면 모든 신규 에피소드는 **한국어판(`epNN_<slug>`, `config/default.yaml`)** + **일본어판(`epNN_jp_<slug>`, `config/jp.yaml`)** 세트로 함께 제작.
   - 한국어판 채널: **허니잼유머** (`#000000` + `#FFE600`, 출처: `출처: 해외 커뮤니티`)
   - 일본어판 채널: **ハニージャム爆笑** (`#0D1120` + `#FF4D6D`, `Noto Sans CJK JP Bold`, 출처: `出典：海外SNS`)
   - 직역 금지: 한국어 유머를 일본어로 번역하지 말고 일본 문화/예능 톤으로 독립 창작.
2. **동일 장면 반복 0% & 자연 길이 (`>= 30초` 규칙 영구 폐지)**
   - 과거의 "최소 30초 이상" 규칙은 **사용자가 공식 폐지**함.
   - **동일 장면 반복 절대 금지 (`0.0%` repeat)** — 원본 클립을 억지로 2~3회 반복해 늘리지 말고 `14~28초` 자연 길이로 1회 완결 구성 (`MP4_duration <= act1_span * 1.95`).
3. **전 세계 커뮤니티 일반 UGC 소싱 & 저작권 리스크 차단**
   - 메가 인플루언서·대형 크리에이터(`> 10만 팔로워`)·MCN·방송사·프로스포츠·라이선싱 에이전시(ViralHog, Jukin, LADBible, Newsflare, FailArmy 등) **절대 소싱 금지**.
   - 한 사이트/미국 편중 금지 — 전 세계 여러 커뮤니티(Reddit, Imgur, Lemmy, Bluesky, 유럽/아시아/남미/오세아니아 커뮤니티)에서 **진짜 웃긴 일반인 UGC**만 선별(`SourcingDiversityGuard` 적용, 동일 플랫폼 연속 최대 2편).
4. **일본어 3중 원어민 검수 강화 (`jp-qa` v2.0)**
   - 사용자가 일본어를 모르므로, 모든 일본어판은 **대본(번역투/조사/클리셰/한글누수/이모지) · 내레이션(실음성 Whisper ASR 대조 + `tts_reading_override`) · 화면 텔롭 픽셀** 3면 검수를 통과해야 출하.
5. **⚠️ 하드 재시도 상한 & 근사치 패스 정책 (사용자 확정)**
   - **어느 게이트든(`jev-hook`, `jev-script`, `jev-voice`, `jev-video`, `jp-qa`) 최대 3~5라운드 상한을 엄수**할 것.
   - **합격점 근사치 패스(사용자 승인)**: 실제 시청·청취 독립 QA(`watch-qa`)에서 오디오·화면 결함이 0건일 때, Jev/Whisper 동음이의어 지터 등 근사치 미세 미달(예: 94.8 vs 95.0, 동음이의어 오인식) 때문에 무의미한 재시도를 반복하지 않고 패스한다. 단, 실제 발음 뭉개짐·화면 가림 등 진짜 결함은 반드시 수정한다.
6. **음성 클로닝 (`openbmb/VoxCPM2` 48kHz) & 실전 제작 노하우**
   - 실제 VoxCPM2 48kHz 클로닝 사용 (`hifi_combined` 밝은 톤 앵커 방식: `workspace/synth_jp_anchor.py`, `workspace/synth_kr_anchor.py` 활용 시 비트 간 저음/속삭임 드랍 방지, `atempo` 왜곡 제거, RMS 편차 0.3~0.9 dB 유지).
   - 일본어 발음 보정은 시청자용 `narration_text`를 훼손하지 말고 `beat.tts_reading_override`에 자연스러운 한자+가나 혼합으로 분리 작성. 구어 내레이션 내 `草` 금지, 복합어(`あとずさりします` 등) 내부 쉼표 삽입 금지.
   - 4:5 하단 피사체 클립(`src_ny >= 0.75`): `video_filter_override` 320px 상향 시프트(`crop=1080:1110:0:320,pad=1080:1430:0:0:color=<bg>,...`)로 하단 자막 베일 가림 방지.
7. **업로드 전략 & 예약 공개 (사용자 확정)**
   - 기본 공개 방식: `private` + `publishAt` 예약 공개.
   - 기본 주기/시간: 매일 **19:00 KST/JST (`+09:00`)** 한·일 1:1 동시 예약 공개.

---

## 2. Google Drive 폴더 & 에피소드 완료 현황 (EP01~EP24 완료 → 다음은 **EP25**부터!)

- **한국어판 루트 (`허니잼유머`)**: `1HgK5g0Qylm37Zoqeve09dgKQwZYMWDJe`
- **일본어판 루트 (`허니잼유머(일본)`)**: `1hOUNwnLzAZjdQ2ucXp15ruBKWPCHSFeQ`
- **사용자 보이스 샘플**: 드라이브 내 `User Voice Sample` (새 VM에서 음성 클로닝 필요 시 드라이브에서 검색/다운로드해 `profiles/default`에 등록)

### 최근 전 세계 커뮤니티 엄선 9쌍 (EP16~EP24 · 한·일 18편 전부 반복 0% & 출하 완료)

| EP | 플랫폼 | 주제 (일반 UGC) | 한국어판 Drive 폴더 (`허니잼유머`) | 일본어판 Drive 폴더 (`허니잼유머(일본)`) |
|---|---|---|---|---|
| **EP16** | Reddit | 철조망 넘어 밥그릇 넘기다 대참사 | `1UxJ2WPpNlWSHZOB0qr0ypyeaxgGGojVd` | `13Th9yMVWObvt4EyQfy3v_mTpf5C1m-KE` |
| **EP17** | Reddit | 복싱 경기 펀치 한 방에 가발 날아감 | `1Ua6TNtUhjmGDYFfYp7fw5m89QwoIPZdw` | `1E0UK-22z-vhT2dLRPls2yPKHK3bDbQJq` |
| **EP18** | Imgur | 보복운전 커피 투척 역풍 참교육 | `10hXLsTNIH6TxNAVwKgQtIbgAuGUEuuRZ` | `1SRND5L-hhHxeu1Is8b4P_nECKEYaxMqq` |
| **EP19** | Reddit | 선크림 대신 가구 광택제 뿌린 다리 | `1x6D-TWOEgwtmh7jqj2rlzM9ZbukL7fmn` | `1HbcGhAhb303vY9dJjTT3m3mG8j4WUKWF` |
| **EP20** | Reddit | 강 건너기 바이크 골인 2m 앞 잠수 | `186sybPUiulbj9cs8uPPeNc9sZAbpQKm_` | `1zAIbpDboXNLh2QTEZCXDqRg8dgYDYuPy` |
| **EP21** | Imgur | 지하철 벤치 1초 공중제비 & 뒷자리 아저씨 눈빛 | `1KhPJ6E_lZoVrQ_OL4OomY1NfqKnEPpyi` | `1QxG1WF_2yxwyfocBZyOr2fCKmvbXuizG` |
| **EP22** | Reddit | 불기둥 솟은 고기 후후 안 불고 통째로 한입 | `1uPw8NHYmLmNgco0C7gkf7cKnHUq4QwUz` | `1VRMOD6KRi7uSVSDzs-aaAXrKPNkKRoa-` |
| **EP23** | Reddit | 자는 아기 옆에서 꼬리 모터 안 꺼지는 닥스훈트 | `1JiGYiQN4LuQeAHhYEi-oyfMfWPu7pJY8` | `10OMmvwVTscCyQpG_dpk7QCV-rAb8F0kq` |
| **EP24** | Imgur | 사료 한 포대 쏟아줬더니 한 입도 안 먹고 정색한 뚱냥이 | `1JklDwRzJxUjQiZyqyMtcqSxlUuhK-8PC` | `1NEtgOXjdRUrAcXPuLLHFMFlyHK6cS9xW` |

> `EP01`~`EP24` (KR + JP, 총 48편) 전부 위 두 드라이브 폴더에 중복 폴더 0건으로 출하 완료. **신규 제작 시 `EP25`부터 번호를 이어서 부여할 것.**

---

## 3. 한·일 듀얼 채널 YouTube Shorts 자동 업로드 시스템 (`shorts-v2 youtube`)

- **모듈 위치**: `src/shorts_v2/youtube/` (`oauth.py`, `metadata.py`, `ledger.py`, `drive_queue.py`, `uploader.py`) + 원클릭 실행 스크립트 `scripts/youtube_daily_run.sh`
- **연동 완료 채널 (교차 업로드 차단 가드 잠금)**:
  - **한국판 (`KR`)**: **허니잼유머** (`@허니잼유머`, `UCg63k4tBVcbt4a4BoOxmoGQ`)
  - **일본어판 (`JP`)**: **ハニ笑** (`@ハニ笑`, `UCLHCbYQufHce5PSB6EPtKPw`)
- **확정 업로드 주기 & 쿼터 설계**:
  - **각 채널 하루 2편씩 (`07:30` & `19:00`, `+09:00 KST/JST`)** = 일 총 4편 (`6,400 / 10,000` YouTube API 일일 한도 내 안정 운영)
  - **`private` + `publishAt` 예약 공개** 강제, 예약 영상 고정 댓글은 `pending_publish`로 큐잉 후 공개 5분 뒤(`07:35`, `19:05`) `post-pending-comments`로 자동 등록
- **Google Drive 동기화 멱등 장부 (`youtube_upload_ledger.json`)**:
  - Drive 파일 ID: `1BQm9szv9M8iN9tXBaXkJWkF7jPdFUnKA` (KR 루트 폴더 내 단일 인플레이스 동기화, `pull_ledger_from_drive` / `sync_ledger_to_drive`)
  - **2026-12-21 기준 업로드 현황 (`EP01~EP24` 48/48 전원 `UPLOADED`!)**:
    - 한국판(`허니잼유머`): `EP01~EP18` 공개 완료 + **`EP19~EP24`**(`12/21 19:00` ~ `12/24 07:30`) 전원 예약 완료 → 다음 빈 슬롯 **`12/24 19:00` (`EP25`부터)**
    - 일본어판(`ハニ笑`): `EP01~EP15` 공개 완료 + **`EP16~EP24`**(`12/21 19:00` ~ `12/25 19:00`) 전원 예약 완료 → 다음 빈 슬롯 **`12/26 07:30` (`EP25`부터)**
- **24/7 무인 클라우드 완전 자동화 (₩0원 · 외부 LLM API 키 0개 · YouTube/Drive OAuth 전용)**:
  - **자동 제작 + 예약 워크플로우**: `.github/workflows/auto-produce-and-upload.yml` (`매일 11:00 & 15:00 KST`, `shorts-v2 auto-produce --count 1 --max-buffer-days 5 --upload-youtube`) — 버퍼가 5일 미만일 때 GitHub Actions 서버 내부 **무료 로컬 Vision LLM (`Ollama gemma3:4b`, ₩0)** 으로 Arctic Shift Reddit / Imgur / Lemmy 일반 UGC 소싱 → 2×2 비전 스크리닝 → 한·일 독립 대본 & YPP 정제 → Ollama RAM 해제 → Drive `_voice_anchors`(`1y6_LaPtHP3MJv8eKo1q7pTG7WDtx-r1p`) 기반 VoxCPM2 48kHz 실음성 → 1080×1920 렌더링 → 독립 Vision-Audio QA → Google Drive OAuth 출하 → YouTube OAuth `07:30`/`19:00` 예약 업로드까지 완전 무인 실행.
  - **업로드 & 고정 댓글 워크플로우**: `.github/workflows/youtube-auto-upload.yml` (`17:30` 대기열 업로드, `07:35`/`19:05` 공개 후 고정 댓글 자동 등록).
- **필요 GitHub Secrets (5종 OAuth 전용 — 외부 LLM API 키 불필요!)**:
  - YouTube OAuth 4종(등록 완료): `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_KR_REFRESH_TOKEN`, `YOUTUBE_JP_REFRESH_TOKEN`
  - Google Drive OAuth(등록 완료): `GDRIVE_CLIENT_ID`, `GDRIVE_CLIENT_SECRET`, `GDRIVE_REFRESH_TOKEN`
  - 선택: `TYPESAFE_API_KEY` (추가 시 GitHub Actions에서도 5단계 live Jev 95+ 게이트 작동)
- **주요 CLI 명령어**:
  - `bash scripts/auto_produce_daily.sh 1 5.0` — 신규 한·일 1쌍 자동 제작 + Drive 출하 + YouTube 예약
  - `bash scripts/youtube_daily_run.sh status` — 인증 상태 & Drive 동기화 대기열 확인
  - `bash scripts/youtube_daily_run.sh upload` — 다음 2 KR + 2 JP (`07:30,19:00`) 예약 업로드 + Drive 장부 동기화
  - `bash scripts/youtube_daily_run.sh comments` — 공개 전환 완료 영상 고정 댓글 자동 게시 + Drive 장부 동기화

---

## 4. 새 채팅창 환경 체크리스트
1. 레포 위치: `/home/antigravity/rrenewstartt-wq/Shorts-V2`
2. 의존성·테스트 확인: `pip install -e .` / `pytest -q` (현재 **51 passed**)
3. 드라이브·업로드 대기열 확인: `shorts-v2 youtube status --verify-channels`
4. 보이스 프로파일·앵커 자동 복구: `_voice_anchors` (`1y6_LaPtHP3MJv8eKo1q7pTG7WDtx-r1p`)에서 자동 다운로드 지원.
