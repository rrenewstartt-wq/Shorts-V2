"""Comprehensive unit tests for Shorts-V2 v2.0 Structural, Global Sourcing, and Japanese QA Hardening."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf

from shorts_v2.config import AppConfig
from shorts_v2.harness.council import CouncilAuditor
from shorts_v2.harness.japanese_qa import (
    _extract_kana_diff_snippets,
    evaluate_japanese_native_qa,
)
from shorts_v2.harness.jev_gates import (
    compute_banner_sha256,
    compute_script_text_sha256,
    evaluate_hook_gate_1a,
    evaluate_script_gate_1b,
)
from shorts_v2.harness.jev_questions import JP_QA_THRESHOLDS
from shorts_v2.harness.korean_lint import lint_japanese_text, lint_script_localization
from shorts_v2.models import (
    Beat,
    BeatPhase,
    CreditInfo,
    EffectType,
    EpisodePlan,
    RedditCandidate,
    SpeakerRole,
    TopBanner,
    VisualEffect,
    YouTubeMetadata,
)
from shorts_v2.sourcing.global_communities import (
    GLOBAL_COMMUNITY_CATALOG,
    SourcingDiversityGuard,
)
from shorts_v2.sourcing.risk_guard import assess_candidate_risk
from shorts_v2.utils.text import wrap_korean_lines
from shorts_v2.voice.engine import (
    prepare_japanese_tts_text,
    sanitize_korean_tts_text,
    synthesize_episode_narration,
)
from shorts_v2.voice.postprocess import (
    detect_leading_breath_burst_sec,
    trim_leading_breath_burst_inplace,
)


def _make_candidate(
    cid: str,
    title: str,
    subreddit: str = "funny",
    author: str = "ordinary_user_42",
    platform: str = "Lemmy",
    source_region: str = "europe",
    source_community: str = "lemmy.world/c/animals",
    creator_tier: str = "ordinary_ugc",
    creator_followers: int | None = 85,
) -> RedditCandidate:
    return RedditCandidate(
        id=cid,
        title=title,
        subreddit=subreddit,
        author=author,
        permalink=f"https://example.org/post/{cid}",
        url=f"https://example.org/media/{cid}.mp4",
        platform=platform,
        source_region=source_region,
        source_community=source_community,
        creator_tier=creator_tier,
        creator_followers=creator_followers,
        duration_sec=14.0,
    )


def _sample_clean_jp_plan(episode_id: str = "ep_v2_clean_jp") -> EpisodePlan:
    return EpisodePlan(
        episode_id=episode_id,
        source_video_path="/tmp/sample.mp4",
        source_duration_sec=14.0,
        concept_summary="冬ベランダで小型犬が水たまりを避けようとして滑る爆笑ハプニング",
        original_angle="飼い主目線のテンポ良いツッコミ構成",
        top_banner=TopBanner(line1="真冬のベランダに出た小型犬", line2="1秒後に全力ダッシュで戻った理由"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=3.0,
                narration_text="真冬のベランダに出た小型犬、一歩目で完全に止まりました。",
                subtitle_text="真冬のベランダに出た小型犬\n一歩目でピタッと停止！",
                subtitle_chunks=["真冬のベランダに出た小型犬", "一歩目でピタッと停止！"],
                effects=[VisualEffect(type=EffectType.CALLOUT_ARROW, label="足元に注目！")],
            ),
            Beat(
                index=2,
                phase=BeatPhase.BUILDUP,
                role=SpeakerRole.INNER_THOUGHT,
                source_start=3.0,
                source_end=6.0,
                narration_text="「あれ、これ絶対冷たいやつじゃん…」って顔で飼い主をチラ見してます。",
                subtitle_text="「これ絶対冷たいやつ…」\n飼い主をチラ見",
                subtitle_chunks=["「これ絶対冷たいやつ…」", "飼い主をチラ見！"],
                effects=[VisualEffect(type=EffectType.THOUGHT_BUBBLE, label="ムリ無理ムリ")],
            ),
            Beat(
                index=3,
                phase=BeatPhase.CLIMAX,
                role=SpeakerRole.PUNCHLINE,
                source_start=6.0,
                source_end=10.0,
                narration_text="恐る恐る前足をつけた瞬間、猛スピードで室内にUターン！",
                subtitle_text="前足をつけた瞬間\n全力で室内にUターン!!",
                subtitle_chunks=["前足をつけた瞬間", "全力で室内にUターン!!"],
                effects=[VisualEffect(type=EffectType.FREEZE_FRAME, label="爆速Uターン")],
            ),
            Beat(
                index=4,
                phase=BeatPhase.TAKEAWAY,
                role=SpeakerRole.CTA,
                source_start=10.0,
                source_end=14.0,
                narration_text="寒い日のワンコって正直ですよね！おうちのペットは冬好き？コメントで教えて！",
                subtitle_text="おうちのペットは冬好き？\nコメントで教えて！",
                subtitle_chunks=["おうちのペットは冬好き？", "コメントで教えて！"],
                effects=[VisualEffect(type=EffectType.REACTION_BADGE, label="冬はこたつ派")],
            ),
        ],
        credit=CreditInfo(display_text="出典：海外コミュニティ"),
        youtube=YouTubeMetadata(
            title="真冬のベランダに出た小型犬が1秒で帰宅した理由 #shorts",
            description="ハニージャム爆笑オリジナルの日本語ツッコミ解説ショートです。",
            pinned_comment="おうちのペットは寒い日でも散歩に行きたがりますか？コメントで教えて！",
        ),
        candidate=_make_candidate(episode_id, "Tiny dog nope out of winter balcony", subreddit="rarepuppers"),
    )


def test_wrap_japanese_script_run_aware_no_katakana_split() -> None:
    """Japanese/CJK wrapping must never slice inside katakana words like アイロン or ASCII/digit tokens."""
    lines = wrap_korean_lines("勤務中に堂々とアイロンを傾ける瞬間", max_chars_per_line=10)
    assert len(lines) == 2
    assert all(not ln.endswith("アイロ") for ln in lines), f"Katakana split detected: {lines}"
    assert any("アイロン" in ln for ln in lines), f"Expected intact 'アイロン' in {lines}"

    num_lines = wrap_korean_lines("わずか100%確実に失敗する瞬間", max_chars_per_line=8)
    assert len(num_lines) == 2
    assert any("100%" in ln for ln in num_lines), f"Number/percent split detected: {num_lines}"


def test_hook_gate_syncs_edited_banner_and_council_detects_stale_sha(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Gate 1A injects live edited banner into stale hooks_candidates.json, and Council flags post-gate edits."""
    test_cfg.planning.default_language = "ja"
    ep_dir = tmp_path / "ep_sha_sync"
    (ep_dir / "harness").mkdir(parents=True, exist_ok=True)

    # Pre-seed stale hooks_candidates.json without the live edited banner
    (ep_dir / "harness" / "hooks_candidates.json").write_text(
        json.dumps(
            [
                {"id": "old_1", "line1": "古いバナー案1", "line2": "これでテスト", "opening_hook": "古い導入1"},
                {"id": "old_2", "line1": "古いバナー案2", "line2": "別のテスト", "opening_hook": "古い導入2"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    plan = _sample_clean_jp_plan("ep_sha_sync")
    (ep_dir / "episode.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    hook_rep = evaluate_hook_gate_1a(plan, ep_dir, test_cfg, offline_eval=True)
    assert hook_rep.banner_sha256 == compute_banner_sha256(plan.top_banner.line1, plan.top_banner.line2)
    synced = json.loads((ep_dir / "harness" / "hooks_candidates.json").read_text(encoding="utf-8"))
    assert any(
        c["line1"] == plan.top_banner.line1 and c["line2"] == plan.top_banner.line2 for c in synced
    )

    script_rep = evaluate_script_gate_1b(plan, ep_dir, test_cfg, offline_eval=True)
    assert script_rep.script_text_sha256 == compute_script_text_sha256(plan)

    # Now mutate episode.json AFTER Gate 1A/1B without re-running gates -> Council MUST flag SHA mismatch
    mutated = plan.model_copy(deep=True)
    mutated.top_banner.line1 = "あとから勝手に書き換えたバナー"
    mutated.beats[0].narration_text = "あとから勝手に書き換えたナレーションです！"
    (ep_dir / "episode.json").write_text(mutated.model_dump_json(indent=2), encoding="utf-8")

    c_rep = CouncilAuditor(test_cfg).audit(ep_dir, strict_jev=False)
    hook_finding = next(f for f in c_rep.findings if f.scope == "gate:gate_1a_hook")
    script_finding = next(f for f in c_rep.findings if f.scope == "gate:gate_1b_script")
    assert hook_finding.passed is False
    assert "banner_sha_ok=False" in hook_finding.detail
    assert script_finding.passed is False
    assert "script_sha_ok=False" in script_finding.detail


def test_leading_breath_burst_detection_and_auto_trim(tmp_path: Path) -> None:
    """Isolated 0.22s breath/filler burst + silence valley before speech is detected and cleanly trimmed."""
    sr = 48000
    t_burst = np.linspace(0.0, 0.22, int(sr * 0.22), endpoint=False)
    burst = (0.18 * np.sin(2.0 * math.pi * 240.0 * t_burst)).astype(np.float32)
    valley = np.zeros(int(sr * 0.24), dtype=np.float32)
    t_speech = np.linspace(0.0, 1.40, int(sr * 1.40), endpoint=False)
    speech = (0.35 * np.sin(2.0 * math.pi * 380.0 * t_speech)).astype(np.float32)

    wav = np.concatenate([burst, valley, speech])
    wav_path = tmp_path / "burst_sample.wav"
    sf.write(str(wav_path), wav, sr, subtype="PCM_16")

    detected = detect_leading_breath_burst_sec(wav_path)
    assert detected >= 0.20, f"Expected isolated burst >= 0.20s, got {detected}"

    trimmed_offset, new_dur = trim_leading_breath_burst_inplace(wav_path)
    assert trimmed_offset >= 0.35, f"Expected burst+valley trim >= 0.35s, got {trimmed_offset}"
    assert new_dur >= 1.2
    assert detect_leading_breath_burst_sec(wav_path) == 0.0

    # Clean WAV starting immediately with sustained speech should NOT be trimmed
    clean_path = tmp_path / "clean_speech.wav"
    sf.write(str(clean_path), speech, sr, subtype="PCM_16")
    assert detect_leading_breath_burst_sec(clean_path) == 0.0
    clean_offset, _ = trim_leading_breath_burst_inplace(clean_path)
    assert clean_offset == 0.0


def test_japanese_tts_reading_override_preserves_kanji_in_plan(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Homograph dictionary and Beat.tts_reading_override decouple natural kanji from VoxCPM2 phonetics."""
    raw = "真冬のベランダで小型犬が水浴びして真っ二つ！怖くても蝶を守って両手バンザイ、証拠隠滅の最後は二往復！"
    tts_ready = prepare_japanese_tts_text(raw)
    for kana in (
        "まふゆ",
        "こがたけん",
        "みずあび",
        "まっぷたつ",
        "こわくても",
        "ちょうちょう",
        "りょうてバンザイ",
        "しょうこいんめつ",
        "さいごわ",
        "におうふく",
    ):
        assert kana in tts_ready, f"Expected '{kana}' in '{tts_ready}'"

    # sanitize_korean_tts_text auto-invokes prepare_japanese_tts_text on Japanese input
    assert "まふゆ" in sanitize_korean_tts_text("真冬のベランダ")

    # Beat.tts_reading_override takes precedence without mutating natural kanji in plan
    plan = _sample_clean_jp_plan("ep_tts_override")
    plan.beats[0].tts_reading_override = "まふゆのベランダにでたこがたけん、いっぽめでとまりました。"
    ep_dir = tmp_path / "ep_tts_override"
    ep_dir.mkdir(parents=True, exist_ok=True)
    manifest = synthesize_episode_narration(plan, ep_dir, test_cfg, backend_override="dry_run")
    assert len(manifest.segments) == len(plan.beats)
    assert plan.beats[0].narration_text.startswith("真冬のベランダ")
    assert manifest.segments[0]["text"] == plan.beats[0].narration_text
    assert manifest.segments[0]["tts_input_text"] == plan.beats[0].tts_reading_override


def test_risk_guard_blocks_mega_creators_broadcasts_agencies_and_council_enforces(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Copyright firewall hard-blocks mega-influencers, pro broadcasts/sports, and licensing agencies."""
    mega = _make_candidate(
        "mega_1",
        "MrBeast $100,000 challenge goes wrong",
        subreddit="funny",
        author="MrBeast",
        creator_followers=250_000_000,
    )
    r_mega = assess_candidate_risk(mega)
    assert r_mega.approved is False
    assert r_mega.rights_category == "mega_creator"
    assert r_mega.matched_mega_creators

    high_follower = _make_candidate(
        "mega_2",
        "Random street prank clip",
        subreddit="funny",
        author="street_prank_big_star",
        creator_followers=550_000,
    )
    r_fol = assess_candidate_risk(high_follower)
    assert r_fol.approved is False
    assert r_fol.rights_category == "mega_creator"

    studio_handle = _make_candidate(
        "mega_3",
        "Daily viral fail compilation",
        subreddit="funny",
        author="ViralClipsOfficialTV",
        creator_followers=None,
    )
    assert assess_candidate_risk(studio_handle).approved is False

    broadcast = _make_candidate(
        "bcast_1",
        "Incredible PSA Squash rally collapse on ESPN",
        subreddit="sports",
        author="squash_highlights",
        creator_followers=None,
    )
    r_bcast = assess_candidate_risk(broadcast)
    assert r_bcast.approved is False
    assert r_bcast.rights_category == "broadcast_sports_news"
    assert r_bcast.matched_broadcasters

    agency = _make_candidate(
        "agency_1",
        "Funny cat jump licensed via ViralHog",
        subreddit="aww",
        author="clip_reposter",
        creator_followers=None,
    )
    r_agency = assess_candidate_risk(agency)
    assert r_agency.approved is False
    assert r_agency.rights_category == "licensing_agency"

    ugc = _make_candidate(
        "ugc_1",
        "My dog refused to walk in the rain today",
        subreddit="rarepuppers",
        author="tanaka_shiba_owner",
        platform="Lemmy",
        source_region="east_asia_jp",
        creator_tier="ordinary_ugc",
        creator_followers=120,
    )
    r_ugc = assess_candidate_risk(ugc)
    assert r_ugc.approved is True
    assert r_ugc.rights_category == "ordinary_ugc"

    # CouncilAuditor must block mega-creator candidate in C1_sourcing_rights
    ep_dir = tmp_path / "ep_mega_blocked"
    ep_dir.mkdir(parents=True, exist_ok=True)
    plan = _sample_clean_jp_plan("ep_mega_blocked")
    plan.candidate = mega
    (ep_dir / "episode.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    c_rep = CouncilAuditor(test_cfg).audit(ep_dir, strict_jev=False)
    rg_finding = next(f for f in c_rep.findings if f.scope == "gate:sourcing_rights_guard")
    c1_finding = next(f for f in c_rep.findings if f.scope == "council:C1_sourcing_rights_lock")
    assert rg_finding.passed is False
    assert c1_finding.passed is False


def test_sourcing_diversity_guard_flags_single_platform_concentration(tmp_path: Path) -> None:
    """SourcingDiversityGuard flags >35% platform concentration and recommends diverse regions/platforms."""
    assert len({src.region for src in GLOBAL_COMMUNITY_CATALOG}) >= 5
    assert len({src.platform for src in GLOBAL_COMMUNITY_CATALOG}) >= 3

    ws = tmp_path / "episodes"
    for i in range(1, 7):
        ep = ws / f"ep{i:02d}_test"
        ep.mkdir(parents=True, exist_ok=True)
        plan = _sample_clean_jp_plan(f"ep{i:02d}_test")
        plan.candidate = _make_candidate(
            f"ep{i:02d}_test",
            f"Sample clip {i}",
            subreddit="funny",
            author=f"user_{i}",
            platform="Imgur",
            source_region="north_america",
        )
        (ep / "episode.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    guard = SourcingDiversityGuard(
        max_platform_share=0.35, max_region_share=0.45, max_consecutive_same_platform=2
    )
    rep = guard.audit_workspace(ws)
    assert rep.total_episodes == 6
    assert rep.passed is False
    assert any("Imgur" in v for v in rep.violations)
    assert "Imgur" not in rep.recommended_next_platforms[:2]
    assert "europe" in rep.recommended_next_regions or "east_asia_jp" in rep.recommended_next_regions


def test_japanese_lint_v2_catches_real_15ep_defects() -> None:
    """Hardened Japanese lint catches calques, particle errors, double-すぎ, redundant w, emojis, kana leaks, and clichés."""
    bad_samples = [
        ("彼女まで崩壊するんです！", "translationese"),
        ("会議室じゅうが大爆笑に崩壊！！", "translationese"),
        ("勤務中で堂々とアイロンを傾ける", "translationese"),
        ("目玉だけそっと横目で確認する神表情", "translationese"),
        ("ヘアピンみたいに定住されちゃいました", "translationese"),
        ("ここまで露骨に病むワンコ初めて見ました", "translationese"),
        ("優しすぎてマジで天使すぎます！", "translationese"),
        ("これは笑いましたw", "translationese"),
        ("まさかの大惨事で爆笑w", "translationese"),
    ]
    for sample, expected_cat in bad_samples:
        rep = lint_japanese_text(sample, location="test")
        assert not rep.passed, f"Expected lint failure on: {sample}"
        assert any(i.category == expected_cat for i in rep.issues), f"Missing {expected_cat} on {sample}: {rep.issues}"

    # Rendered emoji tofu hazard (NotoSansCJK renders non-BMP emojis as tofu boxes)
    em_rep = lint_japanese_text("衝撃の瞬間😱", location="top_banner", check_rendered_emoji=True)
    assert any(i.category == "broken_glyph" for i in em_rep.issues)

    # TTS kana workaround leaked into viewer-facing narration_text
    kana_rep = lint_japanese_text("まふゆのベランダでみずあび", location="beat_01.narration", check_tts_artifacts=True)
    assert any(i.category == "tts_kana_workaround_leak" for i in kana_rep.issues)

    # Episode-wide cliché fatigue (神〇〇 >= 3, 〇〇コース >= 2, monotonous endings >= 4/5)
    plan = _sample_clean_jp_plan("ep_cliche_spam")
    plan.beats[0].narration_text = "まさに神回ですね！"
    plan.beats[1].narration_text = "これは神対応で始末書コースですね！"
    plan.beats[2].narration_text = "神展開すぎて有給コースですね！"
    plan.beats[3].narration_text = "完全に優勝ですね！"
    plan.beats.append(
        Beat(
            index=5,
            phase=BeatPhase.TAKEAWAY,
            role=SpeakerRole.CTA,
            source_start=12.0,
            source_end=14.0,
            narration_text="コメントで教えてくださいですね！",
            subtitle_text="コメント欄へ！",
        )
    )
    ep_rep = lint_script_localization(plan, language="ja")
    cliche_issues = [i for i in ep_rep.issues if i.category == "cliche"]
    assert len(cliche_issues) >= 3, f"Expected >=3 cliché issues, got: {cliche_issues}"


def test_japanese_qa_v2_kana_diff_and_council_strict_asr_enforcement(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Verify tightened JP QA thresholds, exact kana diff snippets, and strict ASR enforcement in Council."""
    assert JP_QA_THRESHOLDS["min_line_score"] >= 62.0
    assert JP_QA_THRESHOLDS["max_line_bad_prob"] <= 0.42
    assert JP_QA_THRESHOLDS["min_asr_similarity"] >= 0.80
    assert JP_QA_THRESHOLDS["min_avg_asr_similarity"] >= 0.86

    diffs = _extract_kana_diff_snippets(
        "怖くても蝶を傷つけずにそっと動かした",
        "500点も超気付けずにそっと動かした",
    )
    assert diffs, "Expected exact mismatch diff snippet for 怖くても/500点も"
    assert any("500" in d or "怖" in d for d in diffs)

    # Offline clean JP plan passes evaluate_japanese_native_qa with v2.0 strict calque check
    from PIL import Image

    test_cfg.planning.default_language = "ja"
    ep_dir = tmp_path / "ep_jp_v2"
    ep_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1128, 1320), (13, 17, 32)).save(ep_dir / "qa_frames.png", format="PNG")
    plan = _sample_clean_jp_plan("ep_jp_v2")
    (ep_dir / "episode.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    ok_rep = evaluate_japanese_native_qa(plan, ep_dir, cfg=test_cfg, offline_eval=True, verify_audio_asr=False)
    assert ok_rep.passed_95 is True
    assert "jpq_calque_and_particle_strict" in ok_rep.question_scores
    md = (ep_dir / "jev_audit" / "jp_native_qa_latest.md").read_text(encoding="utf-8")
    assert "도입잡음(s)" in md
    assert "오독 구간 diff" in md

    # CouncilAuditor under strict_jev MUST block a live JP report whose asr_verified is False!
    fake_no_asr = ok_rep.model_copy(
        update={"evaluation_mode": "jev_live", "asr_verified": False, "screen_verified": True}
    )
    (ep_dir / "jev_audit" / "jp_native_qa_latest.json").write_text(
        fake_no_asr.model_dump_json(indent=2), encoding="utf-8"
    )
    c_rep = CouncilAuditor(test_cfg).audit(ep_dir, strict_jev=True)
    jp_finding = next(f for f in c_rep.findings if f.scope == "gate:jp_native_qa")
    assert jp_finding.passed is False
    assert "ASR=False/ok=False" in jp_finding.detail
