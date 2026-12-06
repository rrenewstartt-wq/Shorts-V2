# Shorts-V2 v1.0 — 독립 바이럴 유머 쇼츠 스튜디오 하네스 헌장 (Standalone Studio Harness)

`Shorts-V2`는 단순 스크립트 생성기가 아니라 **9개 독립 본부(Divisions) · 20개 제작 셀(Craft Cells) · 5개 교차 심의 위원회(Councils) · 3개 TypeSafe Jev (`jev-latest`) 95+ 게이트 · YPP 변형적 콘텐츠 감사 · VoxCPM2 보이스 클로닝 · 독립 시청·청취 QA**로 운영되는 **완전 독립형 한국어 바이럴 유머 쇼츠 스튜디오 하네스**입니다.

---

## 1. Viewer North Star (시청자 북극성)

> **"시청자는 0.5초 만에 멈추고, 30초 안에 빵 터져서 댓글을 달고 싶어한다."**

### 즉시 REJECT (Hard Veto / `'보기 싫다'`)
1. **단순 영문 직역 / 건조한 다큐 중계**: `"한 남성이 문을 엽니다"`, `"이 영상은..."` → 즉시 탈락
2. **상투적 오프닝 / 끌기**: `"안녕하세요"`, `"오늘은..."`, `"구독과 좋아요 부탁드립니다"` → 즉시 탈락
3. **무편집 원본 방치 & 에이전시 클립**: 5.5초 이상 무변형 롱테이크, `ViralHog`·`Jukin`·`Newsflare` 등 라이선스 에이전시 워터마크 → 즉시 탈락
4. **시각 결함 / YPP 미달**: 폰트 두부 깨짐(`□`), 자막 겹침, 해설 커버리지 65% 미만, 원작자 출처 누락 → 즉시 탈락

---

## 2. 9개 독립 본부 · 20개 제작 셀

| 본부 ID | 한국어 본부명 | 제작 셀 (20) | 필수 산출물 |
|---|---|---|---|
| `01_sourcing_radar` | 해외 바이럴 소싱본부 | `reddit_velocity_scout`, `agency_rights_firewall` | `candidate.json`, `source.mp4` |
| `02_beat_forensics` | 클립 비트·반전 해부본부 | `keyframe_beat_mapper`, `foreign_text_blur_scout` | `keyframes/` |
| `03_hook_lab` | 0.5초 후킹·배너랩 (**Gate 1A**) | `banner_copy_duel`, `opening_3sec_hook_lab` | `harness/hooks_candidates.json`, `jev_audit/hook_gate_latest.json` |
| `04_comedy_script` | 한국식 드립·해설 대본본부 (**Gate 1B**) | `korean_drip_writer`, `inner_thought_colorist`, `ypp_transform_architect` | `episode.json`, `jev_audit/script_gate_latest.json` |
| `05_ypp_compliance` | YPP 독창성·저작권 감사본부 | `ypp_reused_content_auditor`, `attribution_credit_checker` | `ypp_report.json`, `ypp_report.md` |
| `06_voxcpm2_voice` | VoxCPM2 보이스 클로닝본부 | `voxcpm2_style_director`, `shorts_lufs_mastering` | `voice_manifest.json`, `audio/beat_*.wav` |
| `07_visual_direction` | `@해치웠나` 시각연출·합성본부 | `pillow_overlay_craft`, `freeze_zoom_compositor`, `procedural_comedy_sfx` | `*_short.mp4`, `render_manifest.json`, `subtitles.srt`, `qa_frames.png` |
| `08_independent_qa` | 독립 시청·멀티모달 QA본부 (**Gate 2**) | `watch_and_listen_inspector`, `jev_video_parity_lab` | `harness/qa_watch_listen.json`, `jev_audit/video_gate_latest.json` |
| `09_release_desk` | 업로드·배포 패키지본부 | `youtube_packaging_desk`, `drive_publish_courier` | `upload_pack.md`, `release_receipt.json` |

---

## 3. 3대 TypeSafe Jev (`jev-latest`) 95+ 게이트 + YPP 하드 게이트

모든 질문 정의·루브릭·가중치·임계값은 [jev_questions.py](src/shorts_v2/harness/jev_questions.py) 한 곳에 투명하게 보관됩니다(**판단은 Jev, 결정은 코드**).

1. **Gate 1A — Hook Lab (`jev-hook`)**:
   * 경쟁 2줄 배너 + 3초 오프닝 훅 **5개 이상**을 바이럴 벤치마크([references/viral_shorts_corpus.json](references/viral_shorts_corpus.json))와 **순서 교차(A/B + B/A) H2H** 대결.
   * 통과 조건: `hook_jev_95_score >= 95.0` AND `"보고 싶다"` (`winner_want_to_watch_prob >= 0.76`, `winner_zero_cliche_prob >= 0.78`, `h2h_prefer_click_pct >= 70.0`).
2. **Gate 1B — Comedy Script 5-Scorer (`jev-score`)**:
   * 5개 전문 스코어러(후킹·배너 / 재미·호기심 / 구어체 리듬·속마음 / YPP 변형 독창성 / 대중 시청 판정) + 직접 `"보고 싶다 / 보기 싫다"` Noul + 순서 교차 H2H.
   * 통과 조건: `script_jev_95_score >= 95.0` AND `"보고 싶다"`, `raw_grand_score >= 82.0`, `min(scorer_parity) >= 90.0`, `h2h >= 75.0`.
   * 탈락 시 최하위 항목을 `rewrite_priorities`로 정렬해 대본팀이 즉시 리라이트 루프를 수행합니다.
3. **YPP Compliance Gate (`audit`)**:
   * 해설 오디오 커버리지 ≥65%, 유효 한국어 ≥95자, 시각 연출 ≥2개, 무변형 원본 연속 ≤5.5초, 원본 덕킹, 에이전시 차단 및 크레딧 검증 (≥80점).
4. **Gate 2 — Multimodal Video Parity (`jev-video`)**:
   * 렌더링된 6컷 QA 시트(`qa_frames.png`)를 TypeSafe 이미지 에셋(`TypeSafe-Danger-Zone-Images: true`)으로 직접 평가 + 라이브 `final_mp4_sha256` 바인딩.
   * 통과 조건: `video_parity_95_score >= 95.0`, `watch_desire >= 72.0`, `zero_glitches >= 70.0`, `transformative_fx >= 70.0`, 전 축 패리티 ≥90.0.

---

## 4. 5개 교차 심의 위원회 & 독립 QA 거버넌스 법칙 (`council.py`)

* `C1_sourcing_rights_lock` → `C2_hook_banner_lock` → `C3_script_ypp_lock` → `C4_voice_visual_lock` → `C5_watch_listen_ship`
* **독립 QA 에이전트 강제**: `08_independent_qa`의 `agent_id`는 반드시 `04_comedy_script` 및 `07_visual_direction`과 **서로 다른 ID**여야 합니다.
* **단조 증가 타임스탬프**: `final_mp4.mtime <= 08_independent_qa.inspected_at <= C5_watch_listen_ship.signed_at` (재렌더 후 구버전 QA 재사용 차단).
* **라이브 SHA-256 무결성**: 디스크의 최종 MP4 해시가 `08_independent_qa`, Gate 2, `C5` 기록과 100% 일치해야 출하 승인(`ship_ready: true`).
* **정직한 평가 모드 구분**: 실전 출하 검증 시 `--strict-jev` 플래그는 `heuristic_dry_run` 결과를 차단하고 라이브 `jev_live` 평가만 통과시킵니다.

---

## 5. 스튜디오 하네스 실행 명령어

```bash
# 전체 독립 하네스 원스톱 데모 검증 (9본부 + 3게이트 + 독립 QA + 5위원회)
python3 studio_harness.py full-demo --offline-eval

# 실전 에피소드 단계별 운영
python3 studio_harness.py init workspace/episodes/<ep>
python3 studio_harness.py status workspace/episodes/<ep>
python3 studio_harness.py jev-hook workspace/episodes/<ep>            # Gate 1A (라이브 Jev)
python3 studio_harness.py jev-score workspace/episodes/<ep>           # Gate 1B (라이브 Jev)
python3 studio_harness.py jev-video workspace/episodes/<ep>           # Gate 2 (멀티모달 라이브 Jev)
python3 studio_harness.py watch-qa workspace/episodes/<ep> --agent-id qa_independent_01
python3 studio_harness.py council workspace/episodes/<ep> --strict-jev
python3 studio_harness.py publish-drive workspace/episodes/<ep>
```
