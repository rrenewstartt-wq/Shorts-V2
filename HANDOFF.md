# Shorts-V2 Production Handoff (새 채팅창 이어받기 가이드)

> 마지막 동기화: 2026-12-16 · 레포: `rrenewstartt-wq/Shorts-V2` (`main`)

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
   - 한 사이트/미국 편중 금지 — 전 세계 여러 커뮤니티(Reddit, Imgur, Lemmy, Bluesky, 유럽/아시아/남미/오세아니아 커뮤니티)에서 **진짜 웃긴 일반인 UGC**만 선별(`SourcingDiversityGuard` 적용).
4. **일본어 3중 원어민 검수 강화 (`jp-qa` v2.0)**
   - 사용자가 일본어를 모르므로, 모든 일본어판은 **대본(번역투/조사/클리셰/한글누수/이모지) · 내레이션(실음성 Whisper ASR 대조 + `tts_reading_override`) · 화면 텔롭 픽셀** 3면 검수를 통과해야 출하.
5. **⚠️ 하드 재시도 상한 (토큰·시간 낭비 원천 차단 — 최우선 준수)**
   - **어느 게이트든(`jev-hook`, `jev-script`, `jev-voice`, `jev-video`, `jp-qa`) 최대 3~5라운드 상한을 엄수**할 것.
   - 절대로 0.1~1점 차이 때문에 10회 이상 무한 재시도하지 말 것. 5라운드 내에 통과하지 못하면 **즉시 중단하고 원인·현재 점수·선택지를 사용자에게 짧게 보고**하고 결정 받을 것.
6. **음성 클로닝 (`openbmb/VoxCPM2` 48kHz)**
   - 실제 VoxCPM2 48kHz 클로닝 사용 (단, CPU 배치 시 메모리 관리 주의, 2비트 단위 처리 + 체크포인트 저장).
   - 일본어 발음 보정은 시청자용 `narration_text`를 히라가나로 망가뜨리지 말고 `beat.tts_reading_override`에 분리 작성.
7. **업로드 전략 메모 (사용자 참고 완료)**
   - 예약 공개 권장 시간대: 출근(07:30~08:30), 점심(12:00~13:00), 퇴근/저녁(18:30~21:00 KST/JST).

---

## 2. Google Drive 폴더 & 에피소드 완료 현황 (EP01~EP21 완료 → 다음은 **EP22**부터!)

- **한국어판 루트 (`허니잼유머`)**: `1HgK5g0Qylm37Zoqeve09dgKQwZYMWDJe`
- **일본어판 루트 (`허니잼유머(일본)`)**: `1hOUNwnLzAZjdQ2ucXp15ruBKWPCHSFeQ`
- **사용자 보이스 샘플**: 드라이브 내 `User Voice Sample` (새 VM에서 음성 클로닝 필요 시 드라이브에서 검색/다운로드해 `profiles/default`에 등록)

### 최근 전 세계 커뮤니티 엄선 6쌍 (EP16~EP21 · 한·일 12편 전부 반복 0% & 출하 완료)

| EP | 주제 (일반 UGC) | 한국어판 Drive 폴더 (`허니잼유머`) | 일본어판 Drive 폴더 (`허니잼유머(일본)`) |
|---|---|---|---|
| **EP16** | 철조망 넘어 밥그릇 넘기다 대참사 | `1UxJ2WPpNlWSHZOB0qr0ypyeaxgGGojVd` | `13Th9yMVWObvt4EyQfy3v_mTpf5C1m-KE` |
| **EP17** | 복싱 경기 펀치 한 방에 가발 날아감 | `1Ua6TNtUhjmGDYFfYp7fw5m89QwoIPZdw` | `1E0UK-22z-vhT2dLRPls2yPKHK3bDbQJq` |
| **EP18** | 보복운전 커피 투척 역풍 참교육 | `10hXLsTNIH6TxNAVwKgQtIbgAuGUEuuRZ` | `1SRND5L-hhHxeu1Is8b4P_nECKEYaxMqq` |
| **EP19** | 선크림 대신 가구 광택제 뿌린 다리 | `1x6D-TWOEgwtmh7jqj2rlzM9ZbukL7fmn` | `1HbcGhAhb303vY9dJjTT3m3mG8j4WUKWF` |
| **EP20** | 강 건너기 바이크 골인 2m 앞 잠수 | `186sybPUiulbj9cs8uPPeNc9sZAbpQKm_` | `1zAIbpDboXNLh2QTEZCXDqRg8dgYDYuPy` |
| **EP21** | 지하철 벤치 1초 공중제비 & 뒷자리 아저씨 눈빛 | `1KhPJ6E_lZoVrQ_OL4OomY1NfqKnEPpyi` | `1QxG1WF_2yxwyfocBZyOr2fCKmvbXuizG` |

> `EP01`~`EP15` (KR + JP) 역시 위 두 드라이브 폴더에 전부 업로드되어 있음(중복 폴더 0건 검증 완료). **신규 제작 시 `EP22`부터 번호를 이어서 부여할 것.**

---

## 3. 새 채팅창 환경 체크리스트
1. 레포 위치: `/home/antigravity/rrenewstartt-wq/Shorts-V2`
2. 의존성 확인: `pip install -e .` / `pytest -q` (현재 38 passed)
3. 드라이브 확인: `gdrive readonly ls 1HgK5g0Qylm37Zoqeve09dgKQwZYMWDJe` & `gdrive readonly ls 1hOUNwnLzAZjdQ2ucXp15ruBKWPCHSFeQ`
4. 보이스 프로파일 확인: `workspace/`는 `.gitignore` 대상이므로 새 VM에서는 드라이브의 사용자 음성 샘플을 받아 보이스 프로파일을 1회 초기화한 뒤 작업 시작.
