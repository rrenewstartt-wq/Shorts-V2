# Shorts-V2 — YPP-Safe 한국어 유머 쇼츠 자동화 스튜디오

해외 바이럴 유머 클립(Reddit)을 소싱하고, **`@해치웠나` 스타일 9:16 시각 포맷 + YPP 변형적 콘텐츠(Transformative) 기획·연출 + VoxCPM2 본인 목소리 복제 내레이션**을 엔드투엔드로 자동 제작하는 파이프라인입니다.

---

## 핵심 파이프라인 아키텍처

```text
[1. Reddit 소싱 & 리스크 필터]
  r/Unexpected, r/ContagiousLaughter, r/funny 등 스캔
  → 바이럴 속도(추천수·비율·댓글·길이) 스코어링
  → ViralHog / Jukin / Newsflare 등 에이전시 클립 자동 차단 + 원작자 허락 요청 DM 생성
        │
        ▼
[2. 한국어 코미디 기획 & 시각 연출 디렉터]
  클립 핵심 키프레임 8장 추출 → 멀티모달 LLM(또는 오프라인 템플릿)
  → 2줄 노랑/흰색 훅 배너 + 화자별 컬러 자막(해설/속마음/대사/반전/CTA)
  → 프리즈 프레임, 줌인, 화살표/원형 강조, 코믹 속마음 말풍선, 외국어 자막 블러 좌표 설계
        │
        ▼
[3. YPP 독창성·재사용 콘텐츠 검수 게이트 (0~100점)]
  해설 커버리지(≥65%), 서사 아크, 시각 변형(무편집 5.5초 제한),
  오디오 덕킹, 출처 표기 및 리스크 검사 → 미달 시 렌더링 자동 차단 + 개선안 리포트
        │
        ▼
[4. VoxCPM2 내 목소리 복제 (openbmb/VoxCPM2, 48kHz)]
  6~15초 내 목소리 녹음 1회 등록 → 비트별 감정·톤 스타일 제어(또는 Hi-Fi 결합 복제)
  → 무음 트리밍 + -14 LUFS 유튜브 쇼츠 방송 규격 마스터링
  (로컬 GPU / Mac MPS / 원격 GPU 서버·Colab HTTP / 사전 녹음 / Dry-Run 지원)
        │
        ▼
[5. 1080×1920 9:16 영상 합성 & 업로드 패키지 출력]
  오디오 기준 프레임 정확 싱크(프리즈 프레임 자동 연장) + 저작권 안전 자체 합성 SFX
  → 최종 MP4 + subtitles.srt + upload_pack.md + qa_frames.png(6컷 시각 검수 시트)
```

---

## 빠른 시작 (Quick Start)

### 1. 설치 (FFmpeg + Python 3.10+)
```bash
# Ubuntu / Debian
sudo apt-get install -y ffmpeg fonts-nanum fonts-nanum-extra

# 프로젝트 설치
pip install -e ".[dev]"

# GPU PC / Apple Silicon Mac에서 VoxCPM2 로컬 실행 시:
pip install -e ".[voxcpm]"
```

### 2. 오프라인 15초 동작 검증 (GPU/API 키 없이 테스트)
```bash
shorts-v2 demo
```
`workspace/demo_episode/` 안에 완성된 1080×1920 쇼츠 MP4, `qa_frames.png`, `ypp_report.md`, `upload_pack.md`가 생성됩니다.

### 3. 환경 변수 설정
```bash
cp .env.example .env
```
* **Reddit OAuth** (`REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`): [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps)에서 무료 `script` 앱을 생성해 입력하면 403 차단 없이 안정적으로 소싱됩니다.
* **멀티모달 LLM** (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`): OpenAI(`gpt-4o-mini`/`gpt-4.1`), Gemini OpenAI 호환 엔드포인트 등 지원.
* **채널 브랜딩** (`CHANNEL_NAME`, `CHANNEL_HANDLE`, `TAKEDOWN_CONTACT_EMAIL`): 설명란 출처·삭제 문의 푸터와 원작자 DM 템플릿에 자동 반영됩니다.

### 4. 내 목소리 등록 (VoxCPM2)
6~15초 분량의 깨끗한 한국어 녹음 파일(`my_voice.m4a` 또는 `.wav`)을 등록합니다. 자세한 녹음 팁은 [voices/README.md](voices/README.md)를 참고하세요.
```bash
shorts-v2 voice register --name default --audio ./my_voice.m4a --mode reference_style
```

### 5. 원격 GPU PC / Colab에서 VoxCPM2 띄우기 (선택)
본인 작업 PC에 GPU가 없다면 GPU PC나 Colab에서 아래 명령으로 음성 서버만 띄우고 `.env`에 `VOXCPM2_BACKEND=voxcpm2_http`, `VOXCPM2_SERVER_URL=http://<GPU서버>:8765`를 설정하세요.
```bash
bash scripts/setup_voxcpm2_gpu.sh --serve
```

---

## 일상 제작 워크플로우 (CLI)

### 원커맨드 자동 제작 (Reddit 상위 1위 클립 → 완성 쇼츠)
```bash
shorts-v2 run --subreddits Unexpected ContagiousLaughter funny --pick 0
```

### 단계별 수동 검수 제작 (대본을 직접 다듬고 싶을 때 추천!)
```bash
# 1) 해외 바이럴 유머 쇼츠 후보 탐색 + 상위 3개 다운로드
shorts-v2 source --top 15 --download 3

# (또는 직접 구한 클립 인제스트)
shorts-v2 ingest ./clip.mp4 --title "Wait for it..." --author some_user --subreddit Unexpected

# 2) 키프레임 분석 + 한국어 코미디 대본/연출안 생성
shorts-v2 plan workspace/episodes/<episode_id> --mode auto

# --> 여기서 workspace/episodes/<episode_id>/episode.json 의 대사/배너/연출을 자유롭게 수정!

# 3) YPP 독창성·재사용 콘텐츠 게이트 검수 (80점 이상 통과)
shorts-v2 audit workspace/episodes/<episode_id>

# 4) VoxCPM2 내 목소리 복제 합성
shorts-v2 voice synth workspace/episodes/<episode_id> --backend voxcpm2_local --profile default

# 5) 최종 1080x1920 쇼츠 + SRT + 업로드 패키지 + 6컷 QA 시트 렌더링
shorts-v2 render workspace/episodes/<episode_id>
```

---

## 독립 스튜디오 하네스 운영 (9본부 · 20셀 · 5위원회 · TypeSafe Jev 95+ 게이트)

자세한 헌장과 멀티에이전트 거버넌스 규정은 [HARNESS.md](HARNESS.md)를 참고하세요.

```bash
# 전체 독립 하네스 원스톱 데모 검증
python3 studio_harness.py full-demo --offline-eval

# 실전 에피소드 게이트·거버넌스 운영 (`TYPESAFE_API_KEY` 설정 시 라이브 `jev-latest` 호출)
python3 studio_harness.py init workspace/episodes/<episode_id>
python3 studio_harness.py jev-hook workspace/episodes/<episode_id>      # Gate 1A: 0.5초 후킹·배너 95+
python3 studio_harness.py jev-score workspace/episodes/<episode_id>     # Gate 1B: 5-Scorer 대본 95+
python3 studio_harness.py jev-video workspace/episodes/<episode_id>     # Gate 2: 멀티모달 시각 95+
python3 studio_harness.py watch-qa workspace/episodes/<episode_id> --agent-id qa_independent_01
python3 studio_harness.py council workspace/episodes/<episode_id> --strict-jev
python3 studio_harness.py publish-drive workspace/episodes/<episode_id>
```

---

## YPP(수익 창출) 안전 운영 체크리스트

1. **단순 번역 금지**: `episode.json`에 반드시 본인만의 관점(`original_angle`), 한국식 비유·속마음 드립, 시청자 질문 엔딩을 포함해 **전체 길이의 65% 이상을 한국어 해설**로 채우세요.
2. **시각적 변형 유지**: 원본 영상을 5초 이상 무편집 재생하지 말고 클라이맥스에 `freeze_frame` + `callout_arrow` / `callout_circle` / `thought_bubble` 연출을 넣으세요.
3. **에이전시 클립 차단**: `ViralHog`, `Jukin`, `Newsflare`, `Storyful` 등 에이전시 계정은 자동 차단되지만, 최종 업로드 전 영상 내부 워터마크도 `qa_frames.png`로 한 번 더 확인하세요.
4. **원작자 존중**: `upload_pack.md`에 자동 생성된 출처 표기·삭제 문의 이메일과 영문 사용 허락 DM 템플릿을 적극 활용하세요.

---

## 테스트 실행
```bash
pytest -v
```
