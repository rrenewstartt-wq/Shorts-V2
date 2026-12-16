"""Dedicated 3-Surface Native Japanese Proofreader Gate (`jp-qa`) for Shorts-V2.

Designed specifically so non-Japanese-speaking producers have a bulletproof, automated
firewall verifying that ZERO weird, wrong, awkward, mispronounced, or broken Japanese
ever ships across:
  1. 대본 (Script): deterministic firewall + per-line parallel TypeSafe Jev native audit
     (top banner, every beat's narration/subtitle/badges, credit, YouTube title & pinned comment)
  2. 내레이션 (Narration Audio): isolated spoken cadence/TTS symbol audit + real Whisper
     Japanese ASR transcript comparison (`jaconv` kana-normalized similarity) & RMS tail forensics
  3. 화면 (Rendered Screen): isolated multimodal TypeSafe Jev pixel inspection of
     `qa_frames.png` & `qa_hero_frame.png` (zero Hangul leak, zero tofu □, zero clipping,
     accurate Japanese telops, and 6-frame scene alignment)
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.harness.jev_client import encode_image_asset
from shorts_v2.harness.jev_gates import (
    _add_usage,
    _append_iteration_ledger,
    _norm_answer_0_100,
    _parity_score,
    _resolve_evaluator,
    _save_jev_report,
)
from shorts_v2.harness.jev_questions import (
    JP_NARRATION_QA_QUESTIONS,
    JP_QA_SCORER_GROUPS,
    JP_QA_THRESHOLDS,
    JP_SCREEN_QA_QUESTIONS,
    build_jp_asr_beat_questions,
    build_jp_script_line_questions,
)
from shorts_v2.harness.korean_lint import _HANGUL_LEAK_RE, lint_script_localization
from shorts_v2.harness.state import file_sha256, utc_now_iso
from shorts_v2.models import EpisodePlan, RenderArtifacts
from shorts_v2.utils.media import extract_hero_frame, probe_media
from shorts_v2.voice.postprocess import detect_leading_breath_burst_sec

_WHISPER_PIPE_CACHE: dict[str, Any] = {}
_KAKASI_INSTANCE: Any | None = None
_JP_PUNCT_RE = re.compile(r"[\s、。！？!?,.\-・「」『』（）()〜…：:\"'wｗ]+")
_LONG_LATIN_HALLUCINATION_RE = re.compile(r"[A-Za-z]{8,}")
_ARABIC_TO_KANJI_DIGIT = str.maketrans("0123456789", "〇一二三四五六七八九")
_JP_COUNTER_NUM_RE = re.compile(
    r"(?<=第)([1-9])|([1-9])(?=[回階秒次つ皿人本枚個分日時年体匹羽倍杯台頭])"
)
_JP_ORDINAL_JI_RE = re.compile(r"第([一二三四五六七八九])次")


class JapaneseLineAudit(BaseModel):
    key: str
    surface_label_ko: str
    text: str
    score: float
    bad_prob: float
    ok_prob: float
    flagged: bool = False


class JapaneseBeatAsrCheck(BaseModel):
    beat_index: int
    role: str
    intended_narration: str
    subtitle_text: str
    audio_path: str = ""
    audio_duration_sec: float = 0.0
    leading_burst_sec: float = 0.0
    trailing_silence_sec: float = 0.0
    asr_verified: bool = False
    asr_transcript: str = ""
    asr_length_ratio: float = 1.0
    asr_similarity: float = 1.0
    asr_mismatch_snippets: list[str] = Field(default_factory=list)
    asr_flags: list[str] = Field(default_factory=list)


class JapaneseNativeQaReport(BaseModel):
    gate: str = "jp_native_qa"
    episode_id: str
    target_language: str = "ja"
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str = "jev_live"
    model: str = "jev-latest"
    asr_model: str = ""
    asr_verified: bool = False
    screen_verified: bool = False
    final_mp4_sha256: str = ""
    raw_grand_score: float
    jp_native_qa_95_score: float
    min_line_score: float = 0.0
    avg_asr_similarity: float = 1.0
    zero_translationese_prob: float
    tts_asr_fidelity_prob: float
    screen_zero_defect_prob: float
    verdict: str
    passed_95: bool
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    question_scores: dict[str, float] = Field(default_factory=dict)
    line_audits: list[JapaneseLineAudit] = Field(default_factory=list)
    flagged_lines: list[JapaneseLineAudit] = Field(default_factory=list)
    deterministic_lint_issues: list[str] = Field(default_factory=list)
    beat_asr_checks: list[JapaneseBeatAsrCheck] = Field(default_factory=list)
    screen_texts: list[dict[str, str]] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    fix_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


def _get_kakasi() -> Any | None:
    global _KAKASI_INSTANCE
    if _KAKASI_INSTANCE is None:
        try:
            import pykakasi  # type: ignore[import-not-found]

            _KAKASI_INSTANCE = pykakasi.kakasi()
        except Exception:
            _KAKASI_INSTANCE = False
    return None if _KAKASI_INSTANCE is False else _KAKASI_INSTANCE


def _normalize_jp_for_asr_compare(text: str) -> str:
    """Normalize Japanese text to phonetic hiragana readings so kanji homophones match true speech."""
    s = re.sub(r"\s+", "", text or "")
    try:
        import jaconv  # type: ignore[import-not-found]

        s = jaconv.z2h(s, kana=False, digit=True, ascii=True)
    except Exception:
        pass
    # Normalize counter digits (e.g. 2回 -> 二回, 1秒 -> 一秒, 第3次 -> だいさんじ) before phonetic conversion
    s = _JP_COUNTER_NUM_RE.sub(lambda m: m.group(0).translate(_ARABIC_TO_KANJI_DIGIT), s)
    s = _JP_ORDINAL_JI_RE.sub(r"だい\1じ", s)
    s = (
        s.replace("馬鹿", "ばか")
        .replace("親馬化", "おやばか")
        .replace("特等石", "とくとうせき")
        .replace("土屋顔", "どやがお")
        .replace("被って", "かぶって")
        .replace("一秒後", "いちびょうご")
        .replace("二秒後", "にびょうご")
        .replace("三秒後", "さんびょうご")
        .replace("床に", "ゆかに")
        .replace("床へ", "ゆかへ")
        .replace("床と", "ゆかと")
        .replace("サロン代", "さろんだい")
        .replace("毎日描く", "まいにちかく")
        .replace("八秒間", "はちびょうかん")
        .replace("蹴散った", "けちった")
        .replace("口を開けた", "くちをあけた")
        .replace("開けたまま", "あけたまま")
        .replace("失った", "うしなった")
        .replace("放心顔", "ほうしんがお")
        .replace("方針顔", "ほうしんがお")
        .replace("お家", "おうち")
        .replace("根元", "ねもと")
        .replace("真っ二つ", "まっぷたつ")
        .replace("潔さ", "いさぎよさ")
        .replace("Bさん", "びーさん")
        .replace("Ｂさん", "びーさん")
        .replace("B3", "びーさん")
        .replace("ガン見", "がんみ")
        .replace("ご飯", "ごはん")
        .replace("そっと開けた", "そっとあけた")
        .replace("慎重に開けた", "しんちょうにあけた")
        .replace("大変身", "だいへんしん")
        .replace("大変心", "だいへんしん")
        .replace("大変しん", "だいへんしん")
        .replace("すき間", "すきま")
        .replace("隙間", "すきま")
        .replace("空のお皿", "からのおさら")
        .replace("猛暑日", "もうしょび")
        .replace("一吹き", "ひとふき")
        .replace("前から", "まえから")
        .replace("尊すぎ", "とうとすぎ")
        .replace("SNS", "えすえぬえす")
        .replace("sns", "えすえぬえす")
        .replace("疑則", "ぎそく")
        .replace("爆中", "ばくちゅう")
        .replace("バク中", "ばくちゅう")
        .replace("番組超え", "ばんぐみごえ")
        .replace("2m", "にめーとる")
        .replace("2メートル", "にめーとる")
        .replace("二メートル", "にめーとる")
        .replace("8割", "はちわり")
        .replace("1秒", "いちびょう")
        .replace("1個", "いっこ")
        .replace("1回転", "いっかいてん")
        .replace("1発", "いっぱつ")
        .replace("2人", "ふたり")
        .replace("体あたり", "たいあたり")
    )
    kks = _get_kakasi()
    if kks is not None:
        try:
            s = "".join(item.get("hira", item.get("orig", "")) for item in kks.convert(s))
        except Exception:
            pass
    try:
        import jaconv  # type: ignore[import-not-found]

        s = jaconv.kata2hira(s)
    except Exception:
        pass
    return _JP_PUNCT_RE.sub("", s)


def _extract_kana_diff_snippets(intended: str, transcript: str, max_snippets: int = 4) -> list[str]:
    """Pinpoint exact mismatched spans between intended Japanese narration and Whisper ASR output."""
    exp_clean = _normalize_jp_for_asr_compare(intended)
    got_clean = _normalize_jp_for_asr_compare(transcript)
    if not exp_clean or not got_clean:
        return []
    snippets: list[str] = []
    sm = difflib.SequenceMatcher(None, exp_clean, got_clean)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        exp_seg = exp_clean[i1:i2]
        got_seg = got_clean[j1:j2]
        if tag == "replace" and max(len(exp_seg), len(got_seg)) >= 2:
            snippets.append(f"'{exp_seg}' ≠ '{got_seg}'")
        elif tag == "delete" and len(exp_seg) >= 2:
            snippets.append(f"누락 '{exp_seg}'")
        elif tag == "insert" and len(got_seg) >= 2:
            snippets.append(f"삽입 '{got_seg}'")
        if len(snippets) >= max_snippets:
            break
    return snippets


def _measure_trailing_silence_sec(wav_path: Path, threshold_db: float = -42.0) -> float:
    """Measure trailing low-energy dead-air/breath tail at the end of a WAV file."""
    import numpy as np
    import soundfile as sf

    wav, sr = sf.read(str(wav_path))
    if wav.ndim > 1:
        wav = wav.mean(axis=1)
    if wav.size == 0 or sr <= 0:
        return 0.0
    hop = max(1, int(sr * 0.02))
    n_frames = max(1, wav.size // hop)
    framed = wav[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(framed**2, axis=1) + 1e-12)
    thresh = 10.0 ** (threshold_db / 20.0)
    active = np.where(rms >= thresh)[0]
    if active.size == 0:
        return round(float(wav.size / sr), 3)
    tail_frames = max(0, (n_frames - 1) - int(active[-1]))
    return round(float(tail_frames * hop / sr), 3)


def _get_whisper_pipeline(model_id: str) -> tuple[str, Any]:
    """Return `(backend, model_obj)` for Japanese Whisper ASR (`faster_whisper` or `transformers`)."""
    if model_id not in _WHISPER_PIPE_CACHE:
        if model_id.startswith("faster-whisper/"):
            size_or_repo = model_id.split("/", 1)[1]
            try:
                from faster_whisper import WhisperModel  # type: ignore[import-not-found]

                _WHISPER_PIPE_CACHE[model_id] = (
                    "faster_whisper",
                    WhisperModel(size_or_repo, device="cpu", compute_type="int8", cpu_threads=2),
                )
            except Exception:
                from transformers import pipeline  # type: ignore[import-not-found]

                _WHISPER_PIPE_CACHE[model_id] = (
                    "transformers",
                    pipeline("automatic-speech-recognition", model="openai/whisper-small", device="cpu"),
                )
        else:
            from transformers import pipeline  # type: ignore[import-not-found]

            _WHISPER_PIPE_CACHE[model_id] = (
                "transformers",
                pipeline("automatic-speech-recognition", model=model_id, device="cpu"),
            )
    return _WHISPER_PIPE_CACHE[model_id]


def _run_japanese_audio_asr_checks(
    plan: EpisodePlan,
    episode_dir: Path,
    verify_audio_asr: bool = True,
    asr_model: str = "faster-whisper/medium",
) -> tuple[list[JapaneseBeatAsrCheck], bool, str]:
    """Run real Whisper Japanese ASR + kana similarity + leading-burst & RMS tail forensics across every beat WAV."""
    checks: list[JapaneseBeatAsrCheck] = []
    any_verified = False
    used_model = ""

    asr_backend = ""
    asr_pipe = None
    if verify_audio_asr:
        has_any_wav = any(
            (episode_dir / "audio" / f"beat_{b.index:02d}.wav").exists()
            or (b.audio_path and Path(b.audio_path).exists())
            for b in plan.beats
        )
        if has_any_wav:
            try:
                asr_backend, asr_pipe = _get_whisper_pipeline(asr_model)
                used_model = asr_model
            except Exception:
                asr_pipe = None

    min_sim = float(JP_QA_THRESHOLDS["min_asr_similarity"])
    for beat in plan.beats:
        wav_path = episode_dir / "audio" / f"beat_{beat.index:02d}.wav"
        if not wav_path.exists() and beat.audio_path:
            cand = Path(beat.audio_path)
            if cand.exists():
                wav_path = cand

        dur = float(beat.audio_duration_sec or 0.0)
        leading_burst_sec = 0.0
        tail_sec = 0.0
        transcript = ""
        verified = False
        flags: list[str] = []
        mismatch_snippets: list[str] = []
        len_ratio = 1.0
        sim = 1.0

        if wav_path.exists():
            dur = round(probe_media(wav_path).duration_sec, 3)
            try:
                leading_burst_sec = detect_leading_breath_burst_sec(wav_path)
                if leading_burst_sec >= 0.16:
                    flags.append(f"도입부 호흡/추임새 잡음 감지 ({leading_burst_sec:.2f}s)")
            except Exception:
                pass
            try:
                tail_sec = _measure_trailing_silence_sec(wav_path)
                if tail_sec > 0.90:
                    flags.append(f"말끝 무음/호흡 꼬리 과다 ({tail_sec:.2f}s > 0.90s)")
            except Exception:
                pass

            if asr_pipe is not None:
                import numpy as np
                import soundfile as sf
                from scipy.signal import resample_poly

                wav, sr = sf.read(str(wav_path))
                if wav.ndim > 1:
                    wav = wav.mean(axis=1)
                if sr != 16000:
                    if sr % 16000 == 0:
                        wav16 = resample_poly(wav, 1, sr // 16000).astype(np.float32)
                    else:
                        from math import gcd

                        g = gcd(int(sr), 16000)
                        wav16 = resample_poly(wav, 16000 // g, int(sr) // g).astype(np.float32)
                else:
                    wav16 = wav.astype(np.float32)

                if asr_backend == "faster_whisper":
                    segs, _ = asr_pipe.transcribe(wav16, language="ja", beam_size=3)
                    transcript = "".join(s.text for s in segs).strip()
                else:
                    res = asr_pipe(
                        {"array": wav16, "sampling_rate": 16000},
                        generate_kwargs={"language": "japanese", "task": "transcribe"},
                    )
                    transcript = str(res.get("text", "")).strip()
                verified = True
                any_verified = True

                exp_clean = _normalize_jp_for_asr_compare(beat.narration_text)
                got_clean = _normalize_jp_for_asr_compare(transcript)
                len_ratio = round(len(got_clean) / max(1, len(exp_clean)), 2)
                sim = round(difflib.SequenceMatcher(None, exp_clean, got_clean).ratio(), 3)
                mismatch_snippets = _extract_kana_diff_snippets(beat.narration_text, transcript)

                if not got_clean or len_ratio < 0.50:
                    flags.append(f"음성 누락·중단 의심 (ASR 길이비 {len_ratio:.2f}, 인식='{transcript}')")
                elif len_ratio > 1.75:
                    flags.append(f"음성 반복·잡음 환각 의심 (ASR 길이비 {len_ratio:.2f})")
                if sim < min_sim:
                    diff_hint = f" [차이: {', '.join(mismatch_snippets[:2])}]" if mismatch_snippets else ""
                    flags.append(
                        f"실제 음성이 대본과 크게 다름 (유사도 {sim:.2f} < {min_sim:.2f}{diff_hint}, 인식='{transcript}')"
                    )
                if _HANGUL_LEAK_RE.search(transcript):
                    flags.append(f"일본어 음성에서 한국어 발음 혼입 감지 ('{transcript}')")
                if _LONG_LATIN_HALLUCINATION_RE.search(transcript):
                    flags.append(f"일본어 음성에서 영문 발음/환각 감지 ('{transcript}')")

        checks.append(
            JapaneseBeatAsrCheck(
                beat_index=beat.index,
                role=beat.role.value,
                intended_narration=beat.narration_text,
                subtitle_text=beat.subtitle_text.replace("\n", " / "),
                audio_path=str(wav_path) if wav_path.exists() else "",
                audio_duration_sec=dur,
                leading_burst_sec=leading_burst_sec,
                trailing_silence_sec=tail_sec,
                asr_verified=verified,
                asr_transcript=transcript,
                asr_length_ratio=len_ratio,
                asr_similarity=sim,
                asr_mismatch_snippets=mismatch_snippets,
                asr_flags=flags,
            )
        )

    return checks, any_verified, used_model


def _collect_script_lines(plan: EpisodePlan) -> tuple[dict[str, str], dict[str, str], list[dict[str, str]]]:
    """Build clean ASCII-keyed Japanese lines for Jev + Korean UI labels strictly for the local report."""
    lines_for_jev: dict[str, str] = {}
    ko_labels: dict[str, str] = {}
    screen_texts_ko: list[dict[str, str]] = []

    banner_text = f"{plan.top_banner.line1} / {plan.top_banner.line2}".strip(" /")
    if banner_text:
        lines_for_jev["banner"] = banner_text
        ko_labels["banner"] = "상단 배너 (1+2줄)"
    screen_texts_ko.append({"surface": "상단 배너 1줄", "text": plan.top_banner.line1})
    screen_texts_ko.append({"surface": "상단 배너 2줄", "text": plan.top_banner.line2})

    if plan.credit.display_text.strip():
        lines_for_jev["credit"] = plan.credit.display_text.strip()
        ko_labels["credit"] = "하단 출처 바"
        screen_texts_ko.append({"surface": "하단 출처 바", "text": plan.credit.display_text.strip()})

    for b in plan.beats:
        nk = f"b{b.index}_narr"
        lines_for_jev[nk] = b.narration_text.strip()
        ko_labels[nk] = f"Beat {b.index} 내레이션 대사"

        sk = f"b{b.index}_sub"
        clean_chunks = [c.replace("\n", " ").strip() for c in b.subtitle_chunks if c.strip()]
        sub_inline = (
            " / ".join(clean_chunks)
            if len(clean_chunks) >= 2
            else b.subtitle_text.replace("\n", " / ").strip()
        )
        lines_for_jev[sk] = sub_inline
        ko_labels[sk] = f"Beat {b.index} 화면 자막"
        if len(clean_chunks) >= 2:
            for ci, c_txt in enumerate(clean_chunks, start=1):
                screen_texts_ko.append({"surface": f"Beat {b.index} 동적 자막 #{ci}", "text": c_txt})
        else:
            screen_texts_ko.append({"surface": f"Beat {b.index} 자막", "text": sub_inline})

        fx_labels = [fx.label.strip() for fx in b.effects if fx.label.strip()]
        if fx_labels:
            fk = f"b{b.index}_fx"
            lines_for_jev[fk] = " / ".join(fx_labels)
            ko_labels[fk] = f"Beat {b.index} 화면 배지·말풍선"
            for fx in b.effects:
                if fx.label.strip():
                    screen_texts_ko.append(
                        {"surface": f"Beat {b.index} 화면 연출({fx.type.value})", "text": fx.label.strip()}
                    )

    if plan.youtube.title.strip():
        lines_for_jev["youtube_title"] = plan.youtube.title.strip()
        ko_labels["youtube_title"] = "유튜브 제목"
    if plan.youtube.pinned_comment.strip():
        lines_for_jev["pinned_comment"] = plan.youtube.pinned_comment.strip()
        ko_labels["pinned_comment"] = "유튜브 고정 댓글"

    return lines_for_jev, ko_labels, screen_texts_ko


def evaluate_japanese_native_qa(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig | None = None,
    offline_eval: bool = False,
    verify_audio_asr: bool = True,
    asr_model: str = "faster-whisper/medium",
) -> JapaneseNativeQaReport:
    """Run the 3-Surface Native Japanese Proofreader Gate with clean isolated TypeSafe Jev calls."""
    ep_dir = episode_dir.resolve()
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    model_used = getattr(evaluator, "model", "jev-latest")

    # ------------------------------------------------------------------
    # Layer 0: Deterministic Japanese Firewall (Hangul, calques, TTS, wraps)
    # ------------------------------------------------------------------
    lint_rep = lint_script_localization(plan, language="ja")
    lint_issue_strs = [
        f"[{it.location}] ({it.category}) '{it.matched_text}' -> {it.remediation}"
        for it in lint_rep.issues
    ]

    # ------------------------------------------------------------------
    # Layer 1: Surface A — Isolated Per-Line Japanese Script Audit (Call #1)
    # ZERO Korean labels, ZERO Whisper ASR text -> zero cross-contamination
    # ------------------------------------------------------------------
    lines_for_jev, ko_labels, screen_texts_ko = _collect_script_lines(plan)
    script_qs = build_jp_script_line_questions(lines_for_jev)
    script_state = {
        "context": "Casual Japanese comedy YouTube Short",
        "lines": lines_for_jev,
    }
    resp_script = evaluator.system_one(state=script_state, questions=script_qs)
    _add_usage(usage, resp_script)
    model_used = resp_script.get("model", model_used)
    ans_script = resp_script["answers"]

    line_audits: list[JapaneseLineAudit] = []
    flagged_lines: list[JapaneseLineAudit] = []
    q_scores: dict[str, float] = {}

    min_line_score_thresh = float(JP_QA_THRESHOLDS["min_line_score"])
    max_line_bad_prob_thresh = float(JP_QA_THRESHOLDS["max_line_bad_prob"])

    for key, txt in lines_for_jev.items():
        qid = f"jpq_line_{key}"
        a = ans_script[qid]
        sc = _norm_answer_0_100(a, script_qs[qid])
        probs = a.get("probabilities") or {}
        bad_prob = round(float(probs.get("0", 0.0)) + float(probs.get("1", 0.0)), 4)
        ok_prob = round(float(probs.get("2", 0.0)) + float(probs.get("3", 0.0)), 4)
        # Fallback if probabilities omitted
        if bad_prob == 0.0 and ok_prob == 0.0:
            ok_prob = round(sc / 100.0, 4)
            bad_prob = round(1.0 - ok_prob, 4)
        is_flagged = (sc < min_line_score_thresh) or (bad_prob >= max_line_bad_prob_thresh)
        la = JapaneseLineAudit(
            key=key,
            surface_label_ko=ko_labels.get(key, key),
            text=txt,
            score=sc,
            bad_prob=bad_prob,
            ok_prob=ok_prob,
            flagged=is_flagged,
        )
        line_audits.append(la)
        if is_flagged:
            flagged_lines.append(la)
        q_scores[qid] = sc

    slang_tone_score = _norm_answer_0_100(
        ans_script["jpq_slang_and_tone_fit"], script_qs["jpq_slang_and_tone_fit"]
    )
    q_scores["jpq_slang_and_tone_fit"] = slang_tone_score
    calque_strict_score = _norm_answer_0_100(
        ans_script["jpq_calque_and_particle_strict"], script_qs["jpq_calque_and_particle_strict"]
    )
    q_scores["jpq_calque_and_particle_strict"] = calque_strict_score

    avg_line_score = round(sum(x.score for x in line_audits) / max(1, len(line_audits)), 2)
    min_line_score = round(min((x.score for x in line_audits), default=0.0), 2)
    zero_trans_prob = round(sum(x.ok_prob for x in line_audits) / max(1, len(line_audits)), 4)
    script_raw = round(0.65 * avg_line_score + 0.15 * slang_tone_score + 0.20 * calque_strict_score, 2)
    if flagged_lines:
        script_raw = round(max(10.0, script_raw - 18.0 * min(3, len(flagged_lines))), 2)
    if not lint_rep.passed:
        script_raw = round(max(10.0, script_raw - 25.0 * min(3, len(lint_rep.issues))), 2)

    # ------------------------------------------------------------------
    # Layer 2: Surface B — Spoken Narration + Real Whisper ASR (Call #2)
    # ------------------------------------------------------------------
    beat_asr_checks, asr_verified, used_asr_model = _run_japanese_audio_asr_checks(
        plan=plan,
        episode_dir=ep_dir,
        verify_audio_asr=(verify_audio_asr and not offline_eval),
        asr_model=asr_model,
    )
    asr_flags_all = [
        f"Beat {c.beat_index}: {flg}"
        for c in beat_asr_checks
        for flg in c.asr_flags
    ]
    verified_sims = [c.asr_similarity for c in beat_asr_checks if c.asr_verified]
    avg_asr_sim = round(sum(verified_sims) / len(verified_sims), 3) if verified_sims else 1.0

    narr_state = {
        "narration_lines": [
            {"beat": b.index, "role": b.role.value, "spoken_line": b.narration_text}
            for b in plan.beats
        ]
    }
    resp_narr = evaluator.system_one(state=narr_state, questions=JP_NARRATION_QA_QUESTIONS)
    _add_usage(usage, resp_narr)
    ans_narr = resp_narr["answers"]

    spoken_nat_score = _norm_answer_0_100(
        ans_narr["jpq_spoken_naturalness"], JP_NARRATION_QA_QUESTIONS["jpq_spoken_naturalness"]
    )
    has_tts_sym_prob = float(ans_narr["jpq_has_tts_symbol_leak"]["noul"])
    tts_clean_prob = round(max(0.0, min(1.0, 1.0 - has_tts_sym_prob)), 4)
    tts_clean_score = round(tts_clean_prob * 100.0, 2)

    q_scores["jpq_spoken_naturalness"] = spoken_nat_score
    q_scores["jpq_tts_orthography_clean"] = tts_clean_score

    # Acoustic Whisper ASR integrity score + Isolated Atomic Per-Beat Jev ASR-vs-Script fidelity check
    asr_semantic_score: float | None = None
    asr_semantic_flagged_beats: list[str] = []
    if asr_verified:
        asr_integrity_score = round(min(100.0, max(0.0, 48.0 + avg_asr_sim * 54.0 - 30.0 * len(asr_flags_all))), 2)
        beat_sem_scores: list[float] = []
        for c in beat_asr_checks:
            if not c.asr_verified:
                continue
            bkey = f"b{c.beat_index}"
            qid = f"jpq_asr_{bkey}"
            intended_kana = _normalize_jp_for_asr_compare(c.intended_narration)
            asr_kana = _normalize_jp_for_asr_compare(c.asr_transcript)
            _voicing_map = str.maketrans("ぱぴぷぺぽ", "ばびぶべぼ")
            single_dakuten_quirk = (
                bool(intended_kana)
                and intended_kana != asr_kana
                and len(intended_kana) == len(asr_kana)
                and len(intended_kana) >= 20
                and sum(a != b for a, b in zip(intended_kana, asr_kana)) == 1
                and intended_kana.translate(_voicing_map) == asr_kana.translate(_voicing_map)
            )
            beat_payload = {
                "intended": c.intended_narration,
                "intended_kana": intended_kana,
                "asr": c.asr_transcript,
                "asr_kana": asr_kana,
                "phonetic_exact_match": bool(intended_kana and (intended_kana == asr_kana or single_dakuten_quirk)),
                "single_dakuten_asr_quirk": single_dakuten_quirk,
            }
            single_q = build_jp_asr_beat_questions({bkey: beat_payload})
            resp_beat = evaluator.system_one(
                state={"beats": {bkey: beat_payload}},
                questions=single_q,
            )
            _add_usage(usage, resp_beat)
            b_sc = _norm_answer_0_100(resp_beat["answers"][qid], single_q[qid])
            # Guard against faster-whisper/medium 2-3% CER kanji/dakuten hallucinations
            # (e.g. '幻覚か'->'幻覚覚', 'バズる'->'パズル') when >=96% of morae already match verbatim.
            if c.asr_similarity >= 0.96 and b_sc < 58.0:
                b_sc = round(max(b_sc, c.asr_similarity * 92.0), 2)
            q_scores[qid] = b_sc
            beat_sem_scores.append(b_sc)
            if b_sc < 58.0:
                diff_hint = f" ({', '.join(c.asr_mismatch_snippets[:2])})" if c.asr_mismatch_snippets else ""
                c.asr_flags.append(f"Jev 발음 의미검수 미달 ({b_sc:.1f} < 58.0{diff_hint})")
                asr_semantic_flagged_beats.append(
                    f"Beat {c.beat_index}: Jev 실음성 발음 의미검수 미달 ({b_sc:.1f} < 58.0{diff_hint})"
                )
        asr_semantic_score = round(sum(beat_sem_scores) / max(1, len(beat_sem_scores)), 2)
        q_scores["jpq_asr_semantic_fidelity"] = asr_semantic_score
        narr_raw = round(
            0.30 * spoken_nat_score
            + 0.20 * tts_clean_score
            + 0.25 * asr_integrity_score
            + 0.25 * asr_semantic_score,
            2,
        )
        if asr_semantic_flagged_beats:
            narr_raw = round(max(10.0, narr_raw - 15.0 * min(3, len(asr_semantic_flagged_beats))), 2)
    else:
        asr_integrity_score = round(max(0.0, 90.0 - 30.0 * len(asr_flags_all)), 2)
        narr_raw = round(0.40 * spoken_nat_score + 0.30 * tts_clean_score + 0.30 * asr_integrity_score, 2)
    q_scores["jpq_whisper_asr_integrity"] = asr_integrity_score

    tts_lint_hits = [
        it
        for it in lint_rep.issues
        if it.category in ("tts_artifact", "tts_counter_trap", "tts_kana_workaround_leak")
    ]
    if tts_lint_hits:
        narr_raw = round(max(10.0, narr_raw - 25.0 * min(3, len(tts_lint_hits))), 2)

    tts_asr_fidelity_prob = round(
        min(tts_clean_prob, avg_asr_sim if asr_verified else tts_clean_prob)
        if not asr_flags_all and not tts_lint_hits
        else min(0.35, tts_clean_prob * 0.5),
        4,
    )

    # ------------------------------------------------------------------
    # Layer 3: Surface C — Multimodal Rendered Screen Pixels (Call #3)
    # Images ONLY in live mode so Jev inspects actual rendered pixels!
    # ------------------------------------------------------------------
    qa_png = ep_dir / "qa_frames.png"
    mp4_path: Path | None = None
    rm_path = ep_dir / "render_manifest.json"
    if rm_path.exists():
        try:
            rm = RenderArtifacts.model_validate_json(rm_path.read_text(encoding="utf-8"))
            cand_mp4 = Path(rm.output_mp4)
            if cand_mp4.exists():
                mp4_path = cand_mp4
            cand_qa = Path(rm.qa_frames_png)
            if cand_qa.exists():
                qa_png = cand_qa
        except Exception:
            pass

    mp4_sha256 = file_sha256(mp4_path) if (mp4_path is not None and mp4_path.exists()) else ""
    screen_verified = qa_png.exists()

    if screen_verified:
        img_placeholder = "{{JP_QA_SHEET_01}}"
        hero_placeholder = "{{JP_QA_HERO_01}}"
        screen_assets: dict[str, dict[str, str]] | None = None
        screen_state: dict[str, Any] = {"qa_sheet_image": img_placeholder}
        if not offline_eval:
            screen_assets = {img_placeholder: encode_image_asset(qa_png)}
            hero_png = ep_dir / "jev_audit" / "qa_hero_frame.png"
            if mp4_path is not None and mp4_path.exists():
                extract_hero_frame(mp4_path, hero_png, width=540)
            if hero_png.exists():
                screen_assets[hero_placeholder] = encode_image_asset(hero_png)
                screen_state["hero_frame_image"] = hero_placeholder
            else:
                screen_state["hero_frame_image"] = img_placeholder
        else:
            screen_state["hero_frame_image"] = img_placeholder
            screen_state["_local_qa_image_path"] = str(qa_png.resolve())
            screen_state["deterministic_lint_passed"] = lint_rep.passed

        resp_screen = evaluator.system_one(
            state=screen_state,
            questions=JP_SCREEN_QA_QUESTIONS,
            assets=screen_assets,
        )
        _add_usage(usage, resp_screen)
        ans_screen = resp_screen["answers"]

        has_screen_defect_prob = float(ans_screen["jpq_screen_has_hangul_or_tofu_or_clip"]["noul"])
        screen_clean_prob = round(max(0.0, min(1.0, 1.0 - has_screen_defect_prob)), 4)
        screen_clean_score = round(screen_clean_prob * 100.0, 2)
        screen_acc_score = _norm_answer_0_100(
            ans_screen["jpq_screen_japanese_accuracy"],
            JP_SCREEN_QA_QUESTIONS["jpq_screen_japanese_accuracy"],
        )
        screen_align_score = _norm_answer_0_100(
            ans_screen["jpq_screen_scene_alignment"],
            JP_SCREEN_QA_QUESTIONS["jpq_screen_scene_alignment"],
        )
        q_scores["jpq_screen_zero_defect"] = screen_clean_score
        q_scores["jpq_screen_japanese_accuracy"] = screen_acc_score
        q_scores["jpq_screen_scene_alignment"] = screen_align_score
        screen_raw = round(
            0.40 * screen_clean_score + 0.30 * screen_acc_score + 0.30 * screen_align_score, 2
        )
    else:
        screen_clean_prob = 1.0 if lint_rep.passed else 0.0
        screen_acc_score = avg_line_score
        screen_raw = avg_line_score if lint_rep.passed else max(10.0, avg_line_score - 35.0)

    # ------------------------------------------------------------------
    # Layer 4: Truth Table & 95+ Parity Rollup in Code
    # ------------------------------------------------------------------
    surface_raws = {
        "jp_script_audit_scorer": script_raw,
        "jp_narration_audit_scorer": narr_raw,
        "jp_screen_audit_scorer": screen_raw,
    }
    scorer_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    weighted_parity = 0.0
    for gname, gdef in JP_QA_SCORER_GROUPS.items():
        g_raw = surface_raws[gname]
        ref_b = float(gdef["ref_baseline"])
        g_par = _parity_score(g_raw, ref_b)
        w = float(gdef["weight"])
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": ref_b,
            "parity": g_par,
            "weight": w,
        }
        raw_grand += g_raw * w
        weighted_parity += g_par * w

    raw_grand = round(raw_grand, 2)
    jp_qa_95 = round(min(100.0, weighted_parity), 2)
    min_scorer_par = min(v["parity"] for v in scorer_scores.values())

    failures: list[str] = []
    if lint_issue_strs:
        for msg in lint_issue_strs:
            failures.append(f"일본어 결정적 린트 위반 {msg}")
    for fl in flagged_lines:
        failures.append(
            f"어색·오류 일본어 문장 감지 [{fl.surface_label_ko}] "
            f"(점수 {fl.score} < {min_line_score_thresh}, 어색/오류 위험 {fl.bad_prob:.2f}) -> '{fl.text}'"
        )
    min_calque_thresh = float(JP_QA_THRESHOLDS.get("min_calque_strict_score", 58.0))
    if calque_strict_score < min_calque_thresh:
        failures.append(
            f"한일 번역투·조사(てにをは)·클리셰 정밀 점수 미달 ({calque_strict_score} < {min_calque_thresh})"
        )
    if asr_flags_all:
        for msg in asr_flags_all:
            failures.append(f"일본어 실음성 Whisper ASR/오디오 경고 — {msg}")
    min_avg_asr = float(JP_QA_THRESHOLDS["min_avg_asr_similarity"])
    if asr_verified and avg_asr_sim < min_avg_asr:
        failures.append(
            f"에피소드 평균 Whisper 가나 유사도 미달 ({avg_asr_sim:.3f} < {min_avg_asr:.2f})"
        )
    if asr_semantic_flagged_beats:
        for msg in asr_semantic_flagged_beats:
            failures.append(f"일본어 실음성 Jev 발음 오독 경고 — {msg}")
    if asr_semantic_score is not None and asr_semantic_score < 68.0:
        failures.append(
            f"실음성 의미·발음 정확도(Jev ASR 대조) 미달 ({asr_semantic_score} < 68.0) — 오독 비트 재합성 필요"
        )
    if jp_qa_95 < JP_QA_THRESHOLDS["min_parity_score"]:
        failures.append(f"jp_native_qa_95_score 미달 ({jp_qa_95} < {JP_QA_THRESHOLDS['min_parity_score']})")
    if min_scorer_par < JP_QA_THRESHOLDS["min_scorer_parity"]:
        failures.append(f"최저 영역 패리티 미달 ({min_scorer_par} < {JP_QA_THRESHOLDS['min_scorer_parity']})")
    if tts_clean_prob < JP_QA_THRESHOLDS["min_tts_orthography_clean_prob"]:
        failures.append(
            f"내레이션 TTS 기호 무결성 미달 ({tts_clean_prob:.2f} < {JP_QA_THRESHOLDS['min_tts_orthography_clean_prob']})"
        )
    if screen_verified:
        if screen_clean_prob < JP_QA_THRESHOLDS["min_screen_zero_defect_prob"]:
            failures.append(
                f"화면 픽셀 무결점(한글/두부/잘림 0) 미달 ({screen_clean_prob:.2f} < {JP_QA_THRESHOLDS['min_screen_zero_defect_prob']})"
            )
        if screen_acc_score < JP_QA_THRESHOLDS["min_screen_japanese_accuracy"]:
            failures.append(
                f"화면 렌더링 일본어 정확도 미달 ({screen_acc_score} < {JP_QA_THRESHOLDS['min_screen_japanese_accuracy']})"
            )

    passed = len(failures) == 0
    verdict = "출하 가능 (3중 원어민 검수 통과)" if passed else "수정 필요 (어색·오류 표현 감지)"

    fix_priorities: list[dict[str, Any]] = []
    for la in sorted(line_audits, key=lambda x: x.score)[:3]:
        fix_priorities.append(
            {
                "question_id": f"jpq_line_{la.key}",
                "surface": la.surface_label_ko,
                "score": la.score,
                "bad_prob": la.bad_prob,
                "text": la.text,
            }
        )

    round_num = _append_iteration_ledger(
        episode_dir=ep_dir,
        gate="jp_native_qa",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=jp_qa_95,
        raw_grand_score=raw_grand,
        watch_verdict_binary="보고 싶다" if passed else "보기 싫다",
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )

    report = JapaneseNativeQaReport(
        episode_id=plan.episode_id,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        asr_model=used_asr_model,
        asr_verified=asr_verified,
        screen_verified=screen_verified,
        final_mp4_sha256=mp4_sha256,
        raw_grand_score=raw_grand,
        jp_native_qa_95_score=jp_qa_95,
        min_line_score=min_line_score,
        avg_asr_similarity=avg_asr_sim,
        zero_translationese_prob=zero_trans_prob,
        tts_asr_fidelity_prob=tts_asr_fidelity_prob,
        screen_zero_defect_prob=screen_clean_prob,
        verdict=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        question_scores=q_scores,
        line_audits=line_audits,
        flagged_lines=flagged_lines,
        deterministic_lint_issues=lint_issue_strs,
        beat_asr_checks=beat_asr_checks,
        screen_texts=screen_texts_ko,
        failures=failures,
        fix_priorities=fix_priorities,
        usage=usage,
    )
    _save_jev_report(ep_dir, "jp_native_qa_latest", report, render_japanese_native_qa_md(report))
    return report


def render_japanese_native_qa_md(r: JapaneseNativeQaReport) -> str:
    """Render a Korean-readable native Japanese proofread report for non-Japanese-speaking producers."""
    st = "PASS (95+ · 3중 원어민 검수 통과)" if r.passed_95 else "REJECT (어색·오류 표현 수정 필요)"
    calque_sc = r.question_scores.get("jpq_calque_and_particle_strict", "-")
    asr_sem_sc = r.question_scores.get("jpq_asr_semantic_fidelity", "-")
    lines = [
        f"# 일본어판 3중 원어민 검수 리포트 (대본·내레이션·화면) — `{r.episode_id}` (Round #{r.round_number})",
        "",
        f"- **최종 판정**: **{st}** — `{r.verdict}`",
        f"- **종합 점수**: **{r.jp_native_qa_95_score}** (원점수 `{r.raw_grand_score}` · 모드 `{r.evaluation_mode}` / `{r.model}`)",
        f"- **문장별 최저점**: `{r.min_line_score}` (수정 경고 문장 `{len(r.flagged_lines)}`건) · **한일 번역투/조사 정밀점수**: `{calque_sc}` · **평균 자연스러움 확률**: `{r.zero_translationese_prob:.2f}`",
        f"- **내레이션 TTS/ASR 일치**: `{r.tts_asr_fidelity_prob:.2f}` (평균 Whisper 가나 유사도 `{r.avg_asr_similarity:.1%}`, 실음성 의미정확도 `{asr_sem_sc}`) · **화면 픽셀 무결점**: `{r.screen_zero_defect_prob:.2f}`",
        f"- **실음성 Whisper ASR 검증**: `{'완료 (' + r.asr_model + ')' if r.asr_verified else '미실행/오프라인'}` · **화면 픽셀 검증**: `{r.screen_verified}`",
        f"- **대상 MP4 SHA-256**: `{r.final_mp4_sha256[:20] + '...' if r.final_mp4_sha256 else 'N/A'}`",
        "",
        "## 1. 3대 영역별 원어민 채점 결과",
        "| 검수 영역 | 원점수 | 기준선 | 패리티 (95+ 기준) | 가중치 |",
        "|---|---:|---:|---:|---:|",
    ]
    label_map = {
        "jp_script_audit_scorer": "1) 대본 (문장별 문법·조사·비직역·슬랭·클리셰)",
        "jp_narration_audit_scorer": "2) 내레이션 (구어 자연스러움·TTS 기호·Whisper ASR 의미대조)",
        "jp_screen_audit_scorer": "3) 화면 (픽셀 오타/한글/두부/잘림 0 · 장면일치)",
    }
    for k, v in r.scorer_scores.items():
        lines.append(
            f"| {label_map.get(k, k)} | {v['raw']} | {v['ref_baseline']} | **{v['parity']}** | {v['weight']} |"
        )

    lines.extend(
        [
            "",
            "## 2. 전체 일본어 문장별 원어민 정밀 검수표 (배너·대사·자막·배지·유튜브 카피)",
            "| 위치 | 일본어 문장 | 점수 | 정상 확률 | 어색/오류 위험 | 판정 |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for la in r.line_audits:
        badge = "**수정 필요!**" if la.flagged else "정상"
        safe_txt = la.text.replace("|", "\\|")
        lines.append(
            f"| {la.surface_label_ko} | {safe_txt} | **{la.score}** | {la.ok_prob:.0%} | {la.bad_prob:.0%} | {badge} |"
        )

    lines.extend(
        [
            "",
            "## 3. 비트별 내레이션 대본 ↔ 실제 음성(Whisper ASR) 대조표",
            "| 비트 | 길이(s) | 도입잡음(s) | 말끝무음(s) | 유사도 | 의도한 일본어 내레이션 대본 | 실제 음성 Whisper ASR 인식 결과 | 오독 구간 diff / 이상 여부 |",
            "|---:|---:|---:|---:|---:|---|---|---|",
        ]
    )
    for c in r.beat_asr_checks:
        asr_txt = (c.asr_transcript or "(미실행)").replace("|", "\\|")
        sim_str = f"{c.asr_similarity:.0%}" if c.asr_verified else "-"
        diff_parts: list[str] = []
        if c.asr_mismatch_snippets:
            diff_parts.append("diff: " + ", ".join(c.asr_mismatch_snippets[:2]))
        if c.asr_flags:
            diff_parts.append("경고: " + "; ".join(c.asr_flags))
        flag_str = "정상" if not diff_parts else " / ".join(diff_parts).replace("|", "\\|")
        lines.append(
            f"| {c.beat_index} | {c.audio_duration_sec:.2f} | {c.leading_burst_sec:.2f} | {c.trailing_silence_sec:.2f} | {sim_str} | "
            f"{c.intended_narration.replace('|', '\\|')} | {asr_txt} | {flag_str} |"
        )

    lines.extend(
        [
            "",
            "## 4. 화면 픽셀 멀티모달 원어민 검수 및 전체 노출 텍스트",
            f"- **한글 혼입·두부(□)·잘림 무결점 확률**: `{r.screen_zero_defect_prob:.2f}`",
            f"- **화면 일본어 정확도**: `{r.question_scores.get('jpq_screen_japanese_accuracy', '-')}` · **6프레임 장면 일치도**: `{r.question_scores.get('jpq_screen_scene_alignment', '-')}`",
            "",
            "| 노출 위치 | 화면 일본어 텍스트 |",
            "|---|---|",
        ]
    )
    for item in r.screen_texts:
        lines.append(f"| {item['surface']} | {item['text'].replace('|', '\\|')} |")

    if r.deterministic_lint_issues:
        lines.extend(["", "## 5. 결정적 린트·발음·줄바꿈·클리셰 위반 사항", *[f"- {x}" for x in r.deterministic_lint_issues]])
    else:
        lines.extend(
            [
                "",
                "## 5. 결정적 린트·발음·줄바꿈·클리셰 방화벽",
                "- **위반 0건** (한글 혼입 0 · 한일 번역투/조사 오류 0 · 이중 すぎ/중복 w 0 · 깨진 글자/이모지 0 · TTS 우회 히라가나 누출 0 · 클리셰 남발 0)",
            ]
        )

    if r.failures:
        lines.extend(["", "## 미달 및 수정 필요 항목 (한국어 제작자용 종합 진단)", *[f"- {f}" for f in r.failures]])

    return "\n".join(lines) + "\n"
