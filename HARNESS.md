# Shorts-V2 v1.2 — 독립 바이럴 유머 쇼츠 스튜디오 하네스 헌장 (Standalone Studio Harness)

`Shorts-V2`는 단순 스크립트 생성기가 아니라 **9개 독립 본부(Divisions) · 20개 제작 셀(Craft Cells) · 5개 교차 심의 위원회(Councils) · 전 5단계 × 23개 개별 TypeSafe Jev (`jev-latest`) 다중 채점기 95+ 루프 · 한/일(ko+ja) 비직역·초월번역 린터 · YPP 변형적 콘텐츠 감사 · VoxCPM2 48kHz 실음성 클로닝 · 연속 30fps 무끊김 모션 QA · 독립 시청·청취 QA**로 운영되는 **완전 독립형 바이럴 유머 쇼츠 스튜디오 하네스**입니다.

---

## 1. Viewer North Star (시청자 북극성)

> **"시청자는 0.5초 만에 멈추고, 30초 안에 빵 터져서 댓글을 달고 싶어한다. 전 5단계가 LIVE Jev 95점 이상 + '보고 싶다' 판정을 받을 때까지 계속 뜯어고친다."**

### 즉시 REJECT (Hard Veto / `'보기 싫다'`)
1. **영문 밈 어색한 직역(Calque) / 건조한 번역투 / 한·일 상투어**:
   - ❌ 한국어: `"가로 물 천국 vs 세로 물 지옥"`, `"그는 ~"`, `"당신은 ~"`, `"그것은 ~"`, `"한 남성이..."`, `"안녕하세요"`, `"구독과 좋아요"`
   - ❌ 일본어: `"こんにちは"`, `"チャンネル登録"`, `"この動画は"`, 미번역 영어 구절, TTS 대본 내 `www` / URL / `[지문]`
   - ✅ 초월번역: 한국어 `"흙탕물 천국 vs 샤워기 지옥"` / 일본어 `"風呂キャンセル界隈のレジェンド"` / `"強制有給確定"`
2. **TTS 불가 기호 & 발음 위험**:
   - `narration_text` 내부의 `ㅋㅋ`·`ㅎㅎ`·`www`·`;;`·`[지문]`·URL → 즉시 탈락 (채팅체는 `subtitle_text` / 말풍선에만 사용)
   - 일본어 VoxCPM2 발음 오독 위험 한자(`泥水`, `仮設`, `逆洗車` 등)는 `narration_text`에서 가나(`どろみず`, `かせつ`, `ぎゃくせんしゃ`)로 표기하고 화면 자막(`subtitle_text`)에만 정식 한자 표기
3. **영상 끊김(프리즈 스터터) & 무편집 원본 방치 & 에이전시 클립**:
   - `tpad` 컷별 정지화면 삽입 금지 — 2막 연속 30fps 모션 합성(`live_motion_pct >= 85%`, `max_static_streak_sec <= 1.6s`) 강제
   - 5.5초 이상 무변형 롱테이크, `ViralHog`·`Jukin`·`Newsflare` 등 라이선스 에이전시 워터마크 → 즉시 탈락
4. **시각 결함 / 원본 외국어 자막 블러 누수 / 임시 음성 출하**:
   - 폰트 두부 깨짐(`□`), 자막 겹침, 원본 영어 자막이 단 1프레임이라도 블러 밖으로 삐져나옴(`vq_zero_foreign_text_leak < 0.80`), 실전 배포 시 `dry_run` 임시 오디오 사용(`--require-real-voice` / Gate 1C) → 즉시 탈락

---

## 2. 전 5단계 × 23개 개별 TypeSafe Jev (`jev-latest`) 다중 채점기 & 무한 뜯어고치기 루프

모든 질문 정의·루브릭·가중치·임계값은 [jev_questions.py](src/shorts_v2/harness/jev_questions.py), 한/일 비직역·TTS 결정적 린터는 [korean_lint.py](src/shorts_v2/harness/korean_lint.py), 라운드 누적 기록(`jev_audit/iteration_log.json`)과 최종 성적표(`jev_audit/full_5stage_verdict.md`)는 [jev_gates.py](src/shorts_v2/harness/jev_gates.py)에 투명하게 보관됩니다(**판단은 Jev+린터, 결정은 코드**).

| 단계 | CLI 명령어 | 채점기 패널 (총 23개) | 95+ 통과 & `'보고 싶다'` 필수 조건 |
|---|---|---|---|
| **Stage 0 — 소재·반전·저작권** | `jev-source` | **4개**: `visual_twist_scorer`, `scroll_stop_visual_scorer`, `rights_safety_scorer`, `premise_watch_verdict_scorer` | `keyframes_sheet.jpg` 멀티모달 평가 `>= 95.0` & `'보고 싶다'`, `rights_safety >= 0.82`, 전 채점기 패리티 `>= 90` |
| **Stage 1A — 0.5초 후킹·배너랩** | `jev-hook` | **4개**: `scroll_stop_scorer`, `curiosity_gap_scorer`, `native_wit_scorer`, `hook_watch_verdict_scorer` + 순서 교차 H2H | 5개+ 후보 경쟁 우승안 `>= 95.0` & `'보고 싶다'`, 동일 언어 바이럴 H2H `>= 70%`, 로컬라이징 린트 0건 |
| **Stage 1B — 코미디·문화 대본** | `jev-score` | **6개**: `hook_banner_scorer`, `humor_curiosity_scorer`, `spoken_rhythm_scorer`, `cultural_trend_resonance_scorer`, `ypp_originality_scorer`, `mass_watch_verdict_scorer` + 순서 교차 H2H | `>= 95.0` & `'보고 싶다'`, `native_intuition >= 0.80`, `H2H >= 75%`, 전 6채점기 패리티 `>= 90`, 린트 0건 |
| **Stage 1C — 보이스·오디오 딜리버리** | `jev-voice` | **4개**: `comedic_tone_fit_scorer`, `shorts_audio_pacing_scorer`, `pronunciation_clarity_scorer`, `audio_watch_verdict_scorer` | 실음성(VoxCPM2 48kHz) 필수(`dry_run` 즉시 차단), 최장 비트 `<= 7.2s`, `>= 95.0` & `'보고 싶다'` |
| **Stage 2 — 멀티모달 완성 영상** | `jev-video` | **5개**: `visual_hook_packaging_scorer`, `telop_legibility_zero_defect_scorer`, `transformative_ypp_craft_scorer`, `motion_audio_polish_scorer`, `final_viewer_verdict_scorer` | `qa_frames.png` 멀티모달 `>= 95.0` & `'보고 싶다'`, `live_motion >= 85%`, `max_freeze <= 1.6s`, `zero_foreign_text >= 0.80`, 라이브 MP4 SHA-256 일치 |

### 라운드 반복 뜯어고치기 규칙 (`iteration_log.json` → `full_5stage_verdict.md`)
- 어떤 단계든 **`95.0` 미만**이거나 **`'보기 싫다'`**가 나오면, `fix_priorities` / `rewrite_priorities` 최하위 채점기부터 즉시 뜯어고친 뒤 해당 게이트를 재실행합니다(Round #1 → Round #2 → Round #3...).
- 5단계 **전체가 `>= 95.0` AND `'보고 싶다'`**를 받아야 최종 성적표(`jev_audit/full_5stage_verdict.md`)에 **`최종 시청자 판정: 보고 싶다`**가 발급됩니다.
- **절대 원칙**: `--offline-eval`(`heuristic_dry_run`) 점수는 CI 구조 테스트 전용이며 절대 실전 LIVE Jev(`jev-latest`) 점수로 위장하지 않습니다.

---

## 3. 9개 독립 본부 · 20개 제작 셀 · 5개 교차 심의 위원회

- `01_sourcing_radar` → `02_beat_forensics` (**Gate 0**) → `03_hook_lab` (**Gate 1A**) → `04_comedy_script` (**Gate 1B**) → `05_ypp_compliance` (**YPP 80+**) → `06_voxcpm2_voice` (**Gate 1C**) → `07_visual_direction` (**30fps 합성**) → `08_independent_qa` (**Gate 2 + 독립 시청·청취**) → `09_release_desk` (**Drive 배포**)
- `C1_sourcing_rights_lock` → `C2_hook_banner_lock` → `C3_script_ypp_lock` → `C4_voice_visual_lock` → `C5_watch_listen_ship`
- **독립 QA 에이전트 강제**: `08_independent_qa`의 `agent_id`는 반드시 `04_comedy_script` 및 `07_visual_direction`과 서로 다른 ID.
- **단조 증가 타임스탬프 & 라이브 SHA-256 무결성**: `final_mp4.mtime <= 08_independent_qa.inspected_at <= C5_watch_listen_ship.signed_at`.

---

## 4. 리전별 구글 드라이브 운영 (`config/default.yaml` / `config/jp.yaml`)

- **한국어판 (`허니잼유머`)**: `config/default.yaml` (`default_language: ko`, `references/viral_shorts_corpus.json`)
- **일본어판 (`허니잼유머(일본)` / `ハニージャム爆笑`)**: `config/jp.yaml` (`default_language: ja`, `references/viral_shorts_corpus_jp.json`, YPP 차별화 1.0초 콜드오픈 + 미드나잇 네이비/크림슨 버라이어티 팔레트 + Noto Sans CJK JP Bold + 코믹 선명 VoxCPM2 보이스)

---

## 5. 스튜디오 하네스 실행 명령어

```bash
# 전 5단계 × 23개 채점기 원스톱 실행 + 최종 '보고 싶다 / 보기 싫다' 판정
shorts-v2 harness jev-all workspace/episodes/<ep>
shorts-v2 --config config/jp.yaml harness jev-all workspace/episodes/<jp_ep>

# 단계별 개별 게이트 & 뜯어고치기 루프
shorts-v2 harness jev-source workspace/episodes/<ep>   # Gate 0  (소재·반전 4-Scorer)
shorts-v2 harness jev-hook workspace/episodes/<ep>     # Gate 1A (후킹·배너 4-Scorer + H2H)
shorts-v2 harness jev-score workspace/episodes/<ep>    # Gate 1B (코미디·문화 대본 6-Scorer + H2H)
shorts-v2 harness jev-voice workspace/episodes/<ep>    # Gate 1C (보이스 딜리버리 4-Scorer)
shorts-v2 harness jev-video workspace/episodes/<ep>    # Gate 2  (멀티모달 영상 5-Scorer + 30fps)
shorts-v2 harness watch-qa workspace/episodes/<ep> --agent-id qa_independent_01
shorts-v2 harness council workspace/episodes/<ep> --require-real-voice --strict-jev
shorts-v2 harness publish-drive workspace/episodes/<ep>
```
