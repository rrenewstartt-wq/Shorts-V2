# Shorts-V2 v1.1 — 독립 바이럴 유머 쇼츠 스튜디오 하네스 헌장 (Standalone Studio Harness)

`Shorts-V2`는 단순 스크립트 생성기가 아니라 **9개 독립 본부(Divisions) · 20개 제작 셀(Craft Cells) · 5개 교차 심의 위원회(Councils) · 3개 TypeSafe Jev (`jev-latest`) 95+ 게이트 · 한국어 비직역·초월번역 린터 · YPP 변형적 콘텐츠 감사 · VoxCPM2 48kHz 실음성 클로닝 · 연속 30fps 무끊김 모션 QA · 독립 시청·청취 QA**로 운영되는 **완전 독립형 한국어 바이럴 유머 쇼츠 스튜디오 하네스**입니다.

---

## 1. Viewer North Star (시청자 북극성)

> **"시청자는 0.5초 만에 멈추고, 30초 안에 빵 터져서 댓글을 달고 싶어한다."**

### 즉시 REJECT (Hard Veto / `'보기 싫다'`)
1. **영문 밈 어색한 직역(Calque) / 건조한 번역투**:
   - ❌ `"가로 물 천국 vs 세로 물 지옥"` (`horizontal/vertical water` 직역 — 한국 시청자가 *"이게 무슨 말이야?"* 하고 즉시 이탈!)
   - ✅ `"흙탕물 천국 vs 샤워기 지옥"` (상황을 한국 시청자가 0.5초 만에 직관적으로 이해하는 초월번역)
   - ❌ `"그는 ~"`, `"당신은 ~"`, `"그것은 ~"`, `"한 남성이..."`, `"이 영상은..."`, 번역 누락된 영문 구절
2. **상투적 오프닝 / 끌기 / TTS 불가 기호**: `"안녕하세요"`, `"오늘은..."`, `"구독과 좋아요"`, `narration_text` 내부의 `ㅋㅋ`·`ㅎㅎ`·`;;`·`[지문]`·URL → 즉시 탈락 (`ㅋㅋ`는 `subtitle_text` / 말풍선에만 사용)
3. **영상 끊김(프리즈 스터터) & 무편집 원본 방치 & 에이전시 클립**:
   - `tpad` 컷별 정지화면 삽입 금지 — 2막 연속 30fps 모션 합성(`live_motion_pct >= 85%`, `max_static_streak_sec <= 1.6s`) 강제
   - 5.5초 이상 무변형 롱테이크, `ViralHog`·`Jukin`·`Newsflare` 등 라이선스 에이전시 워터마크 → 즉시 탈락
4. **시각 결함 / 원본 외국어 자막 블러 누수 / 임시 음성 출하**:
   - 폰트 두부 깨짐(`□`), 자막 겹침, 원본 영어 자막이 단 1프레임이라도 블러 밖으로 삐져나옴(`vq_zero_foreign_text_leak < 0.80`), 실전 배포 시 `dry_run` 임시 오디오 사용(`--require-real-voice`) → 즉시 탈락

---

## 2. 9개 독립 본부 · 20개 제작 셀

| 본부 ID | 한국어 본부명 | 제작 셀 (20) | 필수 산출물 |
|---|---|---|---|
| `01_sourcing_radar` | 해외 바이럴 소싱본부 | `reddit_velocity_scout`, `agency_rights_firewall` | `candidate.json`, `source.mp4` |
| `02_beat_forensics` | 클립 비트·반전 해부본부 | `keyframe_beat_mapper`, `foreign_text_blur_scout` | `keyframes/` (전 구간 영문 자막 Y축 좌표 전수 스캔) |
| `03_hook_lab` | 0.5초 후킹·배너랩 (**Gate 1A**) | `banner_copy_duel`, `opening_3sec_hook_lab` | `harness/hooks_candidates.json`, `jev_audit/hook_gate_latest.json` |
| `04_comedy_script` | 한국식 드립·해설 대본본부 (**Gate 1B**) | `korean_drip_writer`, `inner_thought_colorist`, `ypp_transform_architect` | `episode.json`, `jev_audit/script_gate_latest.json` |
| `05_ypp_compliance` | YPP 독창성·저작권 감사본부 | `ypp_reused_content_auditor`, `attribution_credit_checker` | `ypp_report.json`, `ypp_report.md` |
| `06_voxcpm2_voice` | VoxCPM2 보이스 클로닝본부 | `voxcpm2_style_director`, `shorts_lufs_mastering` | `voice_manifest.json`, `audio/beat_*.wav` (48kHz `-14 LUFS`) |
| `07_visual_direction` | `@해치웠나` 시각연출·합성본부 | `pillow_overlay_craft`, `freeze_zoom_compositor`, `procedural_comedy_sfx` | `*_short.mp4`, `render_manifest.json`, `subtitles.srt`, `qa_frames.png` |
| `08_independent_qa` | 독립 시청·멀티모달 QA본부 (**Gate 2**) | `watch_and_listen_inspector`, `jev_video_parity_lab` | `harness/qa_watch_listen.json`, `jev_audit/video_gate_latest.json` |
| `09_release_desk` | 업로드·배포 패키지본부 | `youtube_packaging_desk`, `drive_publish_courier` | `upload_pack.md`, `release_receipt.json` |

---

## 3. 3대 TypeSafe Jev (`jev-latest`) 95+ 게이트 + 결정적 린트·YPP·모션 게이트

모든 질문 정의·루브릭·가중치·임계값은 [jev_questions.py](src/shorts_v2/harness/jev_questions.py), 한국어 비직역·TTS 결정적 린터는 [korean_lint.py](src/shorts_v2/harness/korean_lint.py)에 투명하게 보관됩니다(**판단은 Jev+린터, 결정은 코드**).

1. **Gate 1A — Hook Lab (`jev-hook`)**:
   * 경쟁 2줄 배너 + 3초 오프닝 훅 **5개 이상**을 바이럴 벤치마크([references/viral_shorts_corpus.json](references/viral_shorts_corpus.json))와 **순서 교차(A/B + B/A) H2H** 대결 + `lint_korean_text` 비직역 검증.
   * 통과 조건: `hook_jev_95_score >= 95.0` AND `"보고 싶다"` (`winner_want_to_watch_prob >= 0.76`, `winner_zero_cliche_prob >= 0.78`, `h2h_prefer_click_pct >= 70.0`, 린트 이슈 0건).
2. **Gate 1B — Comedy Script 5-Scorer (`jev-score`)**:
   * 5개 전문 스코어러(후킹·배너 / 재미·호기심 / 구어체 리듬·속마음·한국어 직관성 / YPP 변형 독창성 / 대중 시청 판정) + `sc_korean_native_intuition >= 0.80` + 결정적 `lint_korean_script(plan)` 하드 비토 + 순서 교차 H2H.
   * 통과 조건: `script_jev_95_score >= 95.0` AND `"보고 싶다"`, `raw_grand_score >= 82.0`, `native_intuition_prob >= 0.80`, `localization_lint_issues == 0`, `min(scorer_parity) >= 90.0`, `h2h >= 75.0`.
   * 탈락 시 직역·번역투 린트 이슈를 `rewrite_priorities` 최상단에 배치해 대본팀이 즉시 리라이트 루프를 수행합니다.
3. **YPP Compliance Gate (`audit`)**:
   * 해설 오디오 커버리지 ≥65%, 유효 한국어 ≥95자, 시각 연출 ≥2개, 무변형 원본 연속 ≤5.5초, 원본 덕킹, 에이전시 차단 및 크레딧 검증 (≥80점).
4. **VoxCPM2 실음성 클로닝 (`06_voxcpm2_voice`)**:
   * `openbmb/VoxCPM2` 48kHz 본인 목소리 클로닝(`load_voxcpm2_cpu_low_ram()`으로 8GB RAM CPU 환경에서도 ~9.8초 로드 · <6GB RSS · `build_prompt_cache` 재사용, 또는 GPU/HTTP 서버).
   * `sanitize_korean_tts_text()` 이중 안전망 + `-14 LUFS` 마스터링 + `beat_*.wav` 실제 청취 검증.
5. **연속 30fps 합성 + Gate 2 멀티모달 시각 패리티 (`jev-video`)**:
   * `ShortsComposer` 2막 연속 멀티트랙 합성(`framerate=fps=30:interp_start=0:interp_end=255:scene=100`, 컷별 `tpad` 금지).
   * 렌더링된 6컷 QA 시트(`qa_frames.png`)를 TypeSafe 이미지 에셋(`TypeSafe-Danger-Zone-Images: true`)으로 평가 + `vq_zero_foreign_text_leak >= 0.80` + 라이브 `final_mp4_sha256` 바인딩.
   * 통과 조건: `video_parity_95_score >= 95.0`, `watch_desire >= 72.0`, `zero_glitches >= 70.0`, `zero_foreign_text_prob >= 0.80`, `transformative_fx >= 70.0`, 전 축 패리티 ≥90.0.

---

## 4. 5개 교차 심의 위원회 & 독립 QA 거버넌스 법칙 (`council.py`)

* `C1_sourcing_rights_lock` → `C2_hook_banner_lock` → `C3_script_ypp_lock` → `C4_voice_visual_lock` → `C5_watch_listen_ship`
* **독립 QA 에이전트 강제**: `08_independent_qa`의 `agent_id`는 반드시 `04_comedy_script` 및 `07_visual_direction`과 **서로 다른 ID**여야 합니다.
* **연속 30fps 무끊김 모션 게이트 (`measure_live_motion_metrics`)**: `live_motion_pct >= 85.0%` 및 `max_static_streak_sec <= 1.6s` 필수.
* **라이브 `episode.json` 비직역 재감사 (`gate:korean_localization_lint`)**: Gate 1B 이후 수동 수정으로 직역/번역투가 끼어들어도 `C3`·`C5`가 즉시 출하 차단.
* **실음성 클로닝 잠금 (`gate:real_voice_cloning`)**: `--require-real-voice` 또는 `--strict-jev` 시 `dry_run` 오디오 즉시 차단 (`voxcpm2_local` / `voxcpm2_http` / `pre_recorded`만 승인).
* **단조 증가 타임스탬프 & 라이브 SHA-256 무결성**: `final_mp4.mtime <= 08_independent_qa.inspected_at <= C5_watch_listen_ship.signed_at` 및 MP4 SHA-256 100% 일치 필수.

---

## 5. 스튜디오 하네스 실행 명령어

```bash
# 전체 독립 하네스 원스톱 데모 검증 (9본부 + 3게이트 + 독립 QA + 5위원회)
python3 studio_harness.py full-demo --offline-eval

# 실전 에피소드 단계별 운영
python3 studio_harness.py init workspace/episodes/<ep>
python3 studio_harness.py status workspace/episodes/<ep>
python3 studio_harness.py jev-hook workspace/episodes/<ep>            # Gate 1A (라이브 Jev + 비직역 린트)
python3 studio_harness.py jev-score workspace/episodes/<ep>           # Gate 1B (5-Scorer + 한국어 직관성 + 비직역 린트)
python3 studio_harness.py jev-video workspace/episodes/<ep>           # Gate 2 (멀티모달 + 외국어 자막 무누수)
python3 studio_harness.py watch-qa workspace/episodes/<ep> --agent-id qa_independent_01
python3 studio_harness.py council workspace/episodes/<ep> --require-real-voice --strict-jev
python3 studio_harness.py publish-drive workspace/episodes/<ep>
```
