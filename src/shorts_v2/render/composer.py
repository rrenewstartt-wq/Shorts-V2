"""Continuous Multi-Track FFmpeg 9:16 Shorts composer (100% fluid 30fps motion, zero stutter freezes)."""

from __future__ import annotations

import json
import math
from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import (
    Beat,
    BeatPhase,
    BlurZone,
    EffectType,
    EpisodePlan,
    RenderArtifacts,
)
from shorts_v2.render.overlays import render_beat_overlay_png
from shorts_v2.render.sfx import synthesize_sfx
from shorts_v2.render.theme import ShortsTheme
from shorts_v2.utils.media import (
    build_contact_sheet,
    pick_sharp_beat_timestamps,
    probe_media,
    run_ffmpeg,
)
from shorts_v2.utils.text import estimate_korean_speech_duration, format_srt_timestamp


class ShortsComposer:
    """Composes an EpisodePlan into a smooth, continuous-motion 1080x1920 30fps Short.

    Architecture (CapCut / @해치웠나 multi-track model):
    - Track V (Continuous Video Bed): Plays source footage continuously at 30fps with ZERO
      artificial `tpad` dead-freezes between beats. If total narration exceeds source length,
      seamlessly appends a smooth blended slow-mo zoomed instant replay of the climax window.
    - Track O (Timed Overlays): Composites per-beat RGBA Pillow overlays (2-line hook banner,
      speaker-colored captions, arrows, circles, thought bubbles, reaction badges, credit pill)
      via `enable='between(t, start, end)'` WITHOUT ever interrupting video motion underneath.
    - Track A (Audio Master): Continuous ducked source audio + exact-offset narration WAVs +
      procedural comedy SFX + optional royalty-free BGM, mastered to -14 LUFS stereo 48kHz.
    """

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.theme = ShortsTheme.from_config(cfg)

    def compose(self, plan: EpisodePlan, episode_dir: Path) -> RenderArtifacts:
        source_path = Path(plan.source_video_path).resolve()
        if not source_path.exists():
            raise FileNotFoundError(f"Source video not found: {source_path}")

        source_probe = probe_media(source_path)
        render_dir = episode_dir / "render"
        overlay_dir = render_dir / "overlays"
        sfx_dir = render_dir / "sfx"
        for d in (render_dir, overlay_dir, sfx_dir):
            d.mkdir(parents=True, exist_ok=True)

        # 1) Compute exact beat overlay/narration timeline (audio-first, crisp zero-dead-air pacing)
        beat_windows: list[tuple[Beat, float, float]] = []
        cursor = 0.0
        for beat in plan.beats:
            narr_dur = (
                float(beat.audio_duration_sec)
                if beat.audio_duration_sec is not None and beat.audio_duration_sec > 0
                else estimate_korean_speech_duration(beat.narration_text)
            )
            raw_span = max(0.8, (beat.source_end - beat.source_start) / max(0.5, beat.speed))
            dur = round(max(narr_dur + 0.16, min(raw_span, 3.2)) if narr_dur > 0 else raw_span, 3)
            beat_windows.append((beat, round(cursor, 3), round(cursor + dur, 3)))
            beat.rendered_duration_sec = dur
            cursor += dur

        total_dur = round(max(1.0, cursor), 3)

        # 2) Build a 100% continuous, stutter-free 30fps video bed of exact length `total_dur`
        video_bed_mp4 = render_dir / "video_bed_smooth.mp4"
        self._build_continuous_video_bed(
            plan=plan,
            source_path=source_path,
            source_probe=source_probe,
            target_dur=total_dur,
            output_mp4=video_bed_mp4,
            work_dir=render_dir,
            beat_windows=beat_windows,
        )

        # 3) Render per-beat / per-chunk RGBA Pillow overlay PNGs (1.5-2.0s rapid-fire dynamic captions!)
        overlay_slices: list[tuple[Beat, float, float, Path, str]] = []
        qa_beat_ranges: list[tuple[float, float]] = []
        for beat, t_start, t_end in beat_windows:
            has_freeze_style = any(fx.type == EffectType.FREEZE_FRAME for fx in beat.effects)
            chunks = self._plan_beat_subtitle_chunks(beat, t_start, t_end)
            fx_window_start = t_start
            for ci, (cs, ce, sub_txt, inc_fx) in enumerate(chunks):
                suffix = f"_c{ci:02d}" if len(chunks) > 1 else ""
                ov_path = overlay_dir / f"beat_{beat.index:02d}{suffix}.png"
                render_beat_overlay_png(
                    output_path=ov_path,
                    banner=plan.top_banner,
                    credit=plan.credit,
                    beat=beat,
                    theme=self.theme,
                    include_freeze_fx=(has_freeze_style and inc_fx),
                    subtitle_override=sub_txt,
                    include_effects=inc_fx,
                )
                overlay_slices.append((beat, cs, ce, ov_path, sub_txt))
                if inc_fx and fx_window_start == t_start and ci > 0:
                    fx_window_start = cs
            qa_beat_ranges.append((fx_window_start, t_end))

        # 4) Single-pass multi-track composite: smooth video bed + timed overlays + mastered audio
        final_mp4 = episode_dir / f"{plan.episode_id}_short.mp4"
        self._composite_final_short(
            plan=plan,
            video_bed_mp4=video_bed_mp4,
            bed_has_audio=source_probe.has_audio,
            beat_windows=beat_windows,
            overlay_slices=overlay_slices,
            sfx_dir=sfx_dir,
            total_dur=total_dur,
            output_mp4=final_mp4,
        )

        srt_entries = [
            (idx + 1, cs, ce, sub_txt)
            for idx, (_beat, cs, ce, _png, sub_txt) in enumerate(overlay_slices)
            if sub_txt.strip()
        ]
        srt_path = episode_dir / "subtitles.srt"
        self._write_srt(srt_path, srt_entries)

        upload_pack = episode_dir / "upload_pack.md"
        self._write_upload_pack(upload_pack, plan)

        qa_png = episode_dir / "qa_frames.png"
        # 4-beat Shorts render cleanly as a 2x2 full grid (1 unique high-res tile per beat,
        # zero repeated badges and zero blank slots); 5+ beat Shorts use the 3x2 contact sheet.
        if len(qa_beat_ranges) == 4:
            qa_ts = pick_sharp_beat_timestamps(final_mp4, qa_beat_ranges[:4])
            build_contact_sheet(final_mp4, qa_png, timestamps=qa_ts, cols=2, tile_width=450)
        else:
            qa_ts = pick_sharp_beat_timestamps(final_mp4, qa_beat_ranges[:6])
            build_contact_sheet(final_mp4, qa_png, timestamps=qa_ts, cols=3, tile_width=360)

        final_probe = probe_media(final_mp4)
        artifacts = RenderArtifacts(
            episode_id=plan.episode_id,
            output_mp4=str(final_mp4.resolve()),
            srt_path=str(srt_path.resolve()),
            upload_pack_md=str(upload_pack.resolve()),
            qa_frames_png=str(qa_png.resolve()),
            duration_sec=final_probe.duration_sec,
            width=final_probe.width,
            height=final_probe.height,
            fps=final_probe.fps,
            file_size_bytes=final_mp4.stat().st_size,
        )
        (episode_dir / "render_manifest.json").write_text(
            json.dumps(artifacts.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (episode_dir / "episode.json").write_text(
            plan.model_dump_json(indent=2), encoding="utf-8"
        )
        return artifacts

    def _build_continuous_video_bed(
        self,
        plan: EpisodePlan,
        source_path: Path,
        source_probe,
        target_dur: float,
        output_mp4: Path,
        work_dir: Path,
        beat_windows: list[tuple[Beat, float, float]] | None = None,
    ) -> Path:
        """Build an unbroken 30fps moving video track (Act 1 full play + Act 2 narration-synced zoomed replay)."""
        fps = self.cfg.render.fps
        src_dur = max(0.5, source_probe.duration_sec)
        stage_w = self.theme.width
        stage_h = self.theme.stage_height
        stage_y = self.theme.stage_y

        # Detect explicit Act 2 replay boundary (first beat whose source_start jumps backwards)
        replay_entry: tuple[Beat, float, float] | None = None
        if beat_windows and len(beat_windows) >= 2:
            for idx in range(1, len(beat_windows)):
                prev_b = beat_windows[idx - 1][0]
                cur_b, cur_s, cur_e = beat_windows[idx]
                if cur_b.source_start < prev_b.source_start - 0.25:
                    replay_entry = (cur_b, cur_s, cur_e)
                    break

        # Locate climax/replay beat for smart zoomed instant-replay framing if target_dur > src_dur
        climax_beat = (
            replay_entry[0]
            if replay_entry is not None
            else next(
                (b for b in plan.beats if b.phase == BeatPhase.CLIMAX),
                plan.beats[len(plan.beats) // 2] if plan.beats else None,
            )
        )
        climax_fx = (
            next(
                (
                    fx
                    for fx in climax_beat.effects
                    if fx.type in (EffectType.FREEZE_FRAME, EffectType.CALLOUT_CIRCLE, EffectType.ZOOM_IN)
                ),
                None,
            )
            if climax_beat
            else None
        )
        climax_tx = climax_fx.target_x if climax_fx else 0.5
        climax_ty = climax_fx.target_y if climax_fx else 0.45

        # Plan continuous moving acts (ZERO static freeze frames!)
        acts: list[dict[str, float]] = []
        covered = 0.0

        # Act 1: 100% smooth unbroken playthrough of the source clip (trim trailing 0.10s to avoid EOF dup frames)
        act1_end = max(0.5, round(src_dur - 0.10, 3))
        act1_start = (
            round(max(0.0, plan.beats[0].source_start), 3)
            if plan.beats and plan.beats[0].source_start < act1_end - 2.0
            else 0.0
        )
        act1_span = max(0.5, round(act1_end - act1_start, 3))
        base_z = float(plan.base_zoom)
        has_base_z = base_z > 1.01
        base_tx = float(plan.base_anchor_x)
        base_ty = float(plan.base_anchor_y)

        cold_open = max(0.0, min(1.5, float(self.cfg.render.cold_open_climax_sec)))
        if cold_open >= 0.4 and climax_beat is not None and target_dur > act1_span * 1.18:
            co_start = round(max(act1_start, min(act1_end - cold_open, climax_beat.source_start + 0.3)), 3)
            co_end = round(min(act1_end, co_start + cold_open), 3)
            if co_end - co_start >= 0.4:
                acts.append(
                    {
                        "start": co_start,
                        "end": co_end,
                        "speed": 1.0,
                        "zoom": round(base_z * 1.06, 3) if has_base_z else 1.14,
                        "tx": base_tx if has_base_z else climax_tx,
                        "ty": base_ty if has_base_z else climax_ty,
                        "blend": 0.0,
                    }
                )
                covered += co_end - co_start

        if target_dur <= act1_span * 1.95:
            # Fits in a single continuous playthrough with ZERO scene repetition!
            speed1 = max(0.51, min(1.20, act1_span / target_dur))
            acts.append(
                {
                    "start": act1_start,
                    "end": act1_end,
                    "speed": speed1,
                    "zoom": base_z if has_base_z else 1.0,
                    "tx": base_tx if has_base_z else 0.5,
                    "ty": base_ty if has_base_z else 0.5,
                    "blend": 1.0 if speed1 < 0.96 else 0.0,
                }
            )
            covered += act1_span / speed1
        else:
            # Act 1: Align Act 1 end cleanly with the explicit Act 2 replay beat start when within smooth speed bounds [0.70..1.18]
            speed1 = 1.0
            if replay_entry is not None:
                act1_target = max(2.0, replay_entry[1] - covered)
                ideal_s1 = act1_span / act1_target
                if 0.70 <= ideal_s1 <= 1.22:
                    speed1 = round(ideal_s1, 4)

            acts.append(
                {
                    "start": act1_start,
                    "end": act1_end,
                    "speed": speed1,
                    "zoom": base_z if has_base_z else 1.0,
                    "tx": base_tx if has_base_z else 0.5,
                    "ty": base_ty if has_base_z else 0.5,
                    "blend": 1.0 if speed1 < 0.96 else 0.0,
                }
            )
            covered += act1_span / speed1

            # Act 2: Smooth zoomed blended slow-mo instant replay focused on the climax/twist window.
            remaining = max(1.0, target_dur - covered)
            if replay_entry is not None and beat_windows:
                replay_beats = [b for b, s, _ in beat_windows if s >= replay_entry[1] - 0.01]
                rep_start = round(max(0.0, replay_beats[0].source_start), 3)
                rep_end = round(min(act1_end, max(b.source_end for b in replay_beats)), 3)
                if rep_end - rep_start >= 2.0:
                    rep_speed = round(max(0.55, min(0.90, (rep_end - rep_start) / (remaining + 0.15))), 4)
                    needed_src = (remaining + 0.20) * rep_speed
                    if rep_end - rep_start < needed_src:
                        rep_end = round(min(act1_end, rep_start + needed_src), 3)
                    if rep_end - rep_start < needed_src:
                        rep_start = round(max(0.0, rep_end - needed_src), 3)
                else:
                    rep_speed = 0.72
                    rep_start = 0.0
                    rep_end = act1_end
            else:
                rep_speed = 0.72
                needed_src = (remaining + 0.35) * rep_speed
                if climax_beat is not None:
                    ideal_start = max(0.0, climax_beat.source_start - 1.4)
                    ideal_end = min(act1_end, max(climax_beat.source_end + 3.0, ideal_start + needed_src))
                    if ideal_end - ideal_start < needed_src:
                        ideal_start = max(0.0, ideal_end - needed_src)
                    rep_start = round(ideal_start, 3)
                    rep_end = round(ideal_end, 3)
                else:
                    rep_start = round(max(0.0, act1_end - needed_src), 3)
                    rep_end = act1_end

                if rep_end - rep_start < 2.5:
                    rep_start = 0.0
                    rep_end = act1_end

            acts.append(
                {
                    "start": rep_start,
                    "end": rep_end,
                    "speed": rep_speed,
                    "zoom": round(base_z * 1.07, 3) if has_base_z else float(self.cfg.render.act2_zoom_factor),
                    "tx": base_tx if has_base_z else climax_tx,
                    "ty": base_ty if has_base_z else climax_ty,
                    "blend": 1.0 if rep_speed < 0.78 else 0.0,
                }
            )
            covered += (rep_end - rep_start) / rep_speed

            # Act 3+: Only needed for ultra-short source clips (<8s) paired with longer commentary
            loop_guard = 0
            while covered < target_dur - 0.05 and loop_guard < 4:
                loop_guard += 1
                tail_start = round(max(0.0, rep_start * 0.5), 3) if loop_guard % 2 == 1 else 0.0
                tail_speed = 0.80
                acts.append(
                    {
                        "start": tail_start,
                        "end": act1_end,
                        "speed": tail_speed,
                        "zoom": base_z if has_base_z else (1.12 if loop_guard % 2 == 1 else 1.0),
                        "tx": base_tx if has_base_z else climax_tx,
                        "ty": base_ty if has_base_z else climax_ty,
                        "blend": 1.0 if tail_speed < 0.78 else 0.0,
                    }
                )
                covered += (act1_end - tail_start) / tail_speed

        # Build ALL acts in ONE unified FFmpeg filtergraph using separate `-i` inputs per act
        # (never `split` + `concat`, which deadlocks FFmpeg filter queues!) and join with `concat=n=K:v=1:a=1`.
        # This guarantees mathematically monotonic 30fps PTS/DTS timestamps and zero seam stutter!
        k = len(acts)
        is_landscape = source_probe.width > source_probe.height * 1.15
        inputs: list[str] = []
        fg: list[str] = []
        concat_pairs: list[str] = []
        raw_eq = plan.video_filter_override.strip() or self.cfg.render.video_eq_filter.strip()
        eq_filter = f",{raw_eq}" if raw_eq else ""

        for idx, act in enumerate(acts):
            inputs.extend(["-i", str(source_path)])
            a_start = act["start"]
            a_end = act["end"]
            a_speed = act["speed"]
            a_zoom = act["zoom"]
            a_tx = act["tx"]
            a_ty = act["ty"]
            use_blend = act["blend"] > 0.5
            act_dur = round((a_end - a_start) / a_speed, 3)

            # Tighter scene=35 cut-detection prevents double-exposure ghosting across fast handheld camera pans
            interp = (
                f",framerate=fps={fps}:interp_start=110:interp_end=145:scene=35"
                if use_blend
                else f",fps={fps}"
            )
            fg.append(
                f"[{idx}:v]trim=start={a_start:.3f}:end={a_end:.3f},"
                f"setpts=(PTS-STARTPTS)/{a_speed:.4f}{interp},format=yuv420p[raw_{idx}]"
            )

            if is_landscape:
                fg.append(f"[raw_{idx}]split=2[bg_src_{idx}][fg_src_{idx}]")
                fg.append(
                    f"[bg_src_{idx}]scale={stage_w}:{stage_h}:force_original_aspect_ratio=increase,"
                    f"crop={stage_w}:{stage_h},boxblur=24:2,eq=brightness=-0.12[bg_fit_{idx}]"
                )
                fg.append(
                    f"[fg_src_{idx}]scale={stage_w}:{stage_h}:force_original_aspect_ratio=decrease:flags=lanczos[fg_fit_{idx}]"
                )
                fg.append(f"[bg_fit_{idx}][fg_fit_{idx}]overlay=(W-w)/2:(H-h)/2[st0_{idx}]")
            else:
                fg.append(
                    f"[raw_{idx}]scale={stage_w}:{stage_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={stage_w}:{stage_h}[st0_{idx}]"
                )

            cur = f"st0_{idx}"
            for b_idx, bz in enumerate(plan.blur_zones):
                nxt = f"stb_{idx}_{b_idx}"
                bz_filters = self._blur_zone_filters(
                    cur,
                    nxt,
                    bz,
                    stage_w,
                    stage_h,
                    act_start=a_start,
                    act_end=a_end,
                    act_speed=a_speed,
                    fps=fps,
                )
                if bz_filters:
                    fg.extend(bz_filters)
                    cur = nxt

            # Smooth punch-in zoom on instant-replay act (blur zones already applied underneath!)
            if a_zoom > 1.02:
                zw = int(round(stage_w * a_zoom)) // 2 * 2
                zh = int(round(stage_h * a_zoom)) // 2 * 2
                cx = max(0, min(zw - stage_w, int(round((zw - stage_w) * a_tx))))
                cy = max(0, min(zh - stage_h, int(round((zh - stage_h) * a_ty))))
                fg.append(
                    f"[{cur}]scale={zw}:{zh}:flags=lanczos,crop={stage_w}:{stage_h}:{cx}:{cy}[stz_{idx}]"
                )
                cur = f"stz_{idx}"

            if eq_filter:
                fg.append(f"[{cur}]{eq_filter.lstrip(',')}[steq_{idx}]")
                cur = f"steq_{idx}"

            v_act = f"vact_{idx}"
            fg.append(
                f"[{cur}]pad={self.theme.width}:{self.theme.height}:0:{stage_y}:color=black,"
                f"setsar=1,fps={fps},trim=0:{act_dur:.3f},settb=1/30000,setpts=N/({fps}*TB),format=yuv420p[{v_act}]"
            )

            a_act = f"aact_{idx}"
            if source_probe.has_audio:
                tempo = self._atempo_chain(a_speed)
                fg.append(
                    f"[{idx}:a]atrim=start={a_start:.3f}:end={a_end:.3f},"
                    f"asetpts=PTS-STARTPTS,{tempo},aresample=48000,aformat=channel_layouts=stereo,"
                    f"apad=whole_dur={act_dur:.3f},atrim=0:{act_dur:.3f},asetpts=PTS-STARTPTS[{a_act}]"
                )
            else:
                fg.append(
                    f"anullsrc=r=48000:cl=stereo,atrim=0:{act_dur:.3f},asetpts=PTS-STARTPTS[{a_act}]"
                )

            concat_pairs.append(f"[{v_act}][{a_act}]")

        if k > 1:
            fg.append(f"{''.join(concat_pairs)}concat=n={k}:v=1:a=1[vbed_raw][abed_raw]")
            fg.append(
                f"[vbed_raw]trim=0:{target_dur:.3f},settb=1/30000,setpts=N/({fps}*TB),format=yuv420p[vbed]"
            )
            fg.append(f"[abed_raw]atrim=0:{target_dur:.3f},asetpts=PTS-STARTPTS[abed]")
        else:
            fg.append(
                f"[vact_0]trim=0:{target_dur:.3f},settb=1/30000,setpts=N/({fps}*TB),format=yuv420p[vbed]"
            )
            fg.append(f"[aact_0]atrim=0:{target_dur:.3f},asetpts=PTS-STARTPTS[abed]")

        run_ffmpeg(
            [
                "-y",
                *inputs,
                "-filter_complex",
                ";".join(fg),
                "-map",
                "[vbed]",
                "-map",
                "[abed]",
                "-t",
                f"{target_dur:.3f}",
                "-r",
                str(fps),
                "-video_track_timescale",
                "30000",
                "-c:v",
                self.cfg.render.video_codec,
                "-crf",
                "14",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(output_mp4),
            ]
        )
        return output_mp4

    def _plan_beat_subtitle_chunks(
        self,
        beat: Beat,
        t_start: float,
        t_end: float,
    ) -> list[tuple[float, float, str, bool]]:
        """Split a beat into rapid-fire 1.5-2.0s dynamic subtitle chunks with staged effect pop-in."""
        chunks = (
            [c.strip() for c in beat.subtitle_chunks if c.strip()]
            if self.cfg.render.enable_dynamic_subtitles
            else []
        )
        if len(chunks) >= 2:
            weights = [max(4, len(c.replace("\n", "").replace(" ", ""))) for c in chunks]
            total_w = float(sum(weights))
            span = max(0.4, t_end - t_start)
            cur = t_start
            out: list[tuple[float, float, str, bool]] = []
            for ci, (txt, w) in enumerate(zip(chunks, weights)):
                nxt = t_end if ci == len(chunks) - 1 else round(cur + span * (w / total_w), 3)
                # Beat 1 pops effects at 0.00s for immediate scroll-stop; Beats 2+ pop badges on chunk 1+!
                inc_fx = (beat.index == 1) or (ci >= 1)
                out.append((cur, nxt, txt, inc_fx))
                cur = nxt
            return out
        return [(t_start, t_end, beat.subtitle_text.strip(), True)]

    def _composite_final_short(
        self,
        plan: EpisodePlan,
        video_bed_mp4: Path,
        bed_has_audio: bool,
        beat_windows: list[tuple[Beat, float, float]],
        overlay_slices: list[tuple[Beat, float, float, Path, str]],
        sfx_dir: Path,
        total_dur: float,
        output_mp4: Path,
    ) -> Path:
        """Composite all timed dynamic overlays & multi-track sidechain-ducked audio onto the continuous video bed."""
        inputs: list[str] = ["-i", str(video_bed_mp4)]
        next_idx = 1

        # Build a single timed RGBA concat overlay stream (1 overlay filter instead of 18 chained overlays -> ~10x faster, identical pixels!)
        v_filters: list[str] = []
        if overlay_slices:
            concat_path = output_mp4.parent / "work" / "overlays_concat.txt"
            concat_path.parent.mkdir(parents=True, exist_ok=True)
            lines: list[str] = []
            for idx, (_beat, t_start, t_end, png_path, _sub_txt) in enumerate(overlay_slices):
                dur_s = max(0.04, (total_dur + 0.1 - t_start) if idx == len(overlay_slices) - 1 else (t_end - t_start))
                escaped = str(png_path.resolve()).replace("'", "'\\''")
                lines.append(f"file '{escaped}'")
                lines.append(f"duration {dur_s:.3f}")
            # FFmpeg concat demuxer requires repeating the final file entry without duration so it holds cleanly to EOF
            last_escaped = str(overlay_slices[-1][3].resolve()).replace("'", "'\\''")
            lines.append(f"file '{last_escaped}'")
            concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            inputs.extend(["-f", "concat", "-safe", "0", "-i", str(concat_path)])
            ov_idx = next_idx
            next_idx += 1
            v_filters.append(
                f"[0:v][{ov_idx}:v]overlay=0:0:format=auto:eof_action=repeat,format=yuv420p[vfinal]"
            )
        else:
            v_filters.append("[0:v]format=yuv420p[vfinal]")

        # Audio mix graph: silence bed + continuous ducked source audio + narration beats + SFX + sidechain-ducked BGM
        a_filters: list[str] = [
            f"anullsrc=r=48000:cl=stereo,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sil]"
        ]
        mix_labels: list[str] = ["[sil]"]
        narr_labels: list[str] = []

        if bed_has_audio:
            src_db = (
                self.cfg.render.source_audio_duck_db
                if plan.use_audio_ducking
                else self.cfg.render.source_audio_normal_db
            )
            src_gain = self._db_to_amp(src_db)
            a_filters.append(
                f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume={src_gain:.4f},"
                f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[src_a]"
            )
            mix_labels.append("[src_a]")

        for idx, (beat, t_start, _t_end) in enumerate(beat_windows):
            if beat.audio_path and Path(beat.audio_path).exists():
                inputs.extend(["-i", beat.audio_path])
                n_idx = next_idx
                next_idx += 1
                # Beat 1 hits at 0ms for instant scroll-stop audio hook; Beats 2+ keep crisp 20ms boundary breath
                delay_ms = 0 if idx == 0 else max(0, int(round(t_start * 1000)) + 20)
                lbl = f"narr_{idx}"
                delay_chain = f"adelay={delay_ms}|{delay_ms}," if delay_ms > 0 else ""
                a_filters.append(
                    f"[{n_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                    f"{delay_chain}apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[{lbl}]"
                )
                narr_labels.append(f"[{lbl}]")

            if self.cfg.render.enable_procedural_sfx:
                sfx_wav = synthesize_sfx(beat.sfx, sfx_dir / f"beat_{beat.index:02d}_{beat.sfx.value}.wav")
                if sfx_wav is not None and sfx_wav.exists():
                    inputs.extend(["-i", str(sfx_wav)])
                    s_idx = next_idx
                    next_idx += 1
                    sfx_gain = self._db_to_amp(self.cfg.render.sfx_volume_db)
                    delay_ms = 0 if idx == 0 else max(0, int(round(t_start * 1000)) + 15)
                    lbl = f"sfx_{idx}"
                    delay_chain = f"adelay={delay_ms}|{delay_ms}," if delay_ms > 0 else ""
                    a_filters.append(
                        f"[{s_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                        f"volume={sfx_gain:.4f},{delay_chain}"
                        f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[{lbl}]"
                    )
                    mix_labels.append(f"[{lbl}]")

        bgm_path = self._resolve_bgm_path()
        use_sidechain = bool(
            bgm_path is not None
            and self.cfg.render.bgm_sidechain_ducking
            and narr_labels
        )

        if use_sidechain:
            if len(narr_labels) == 1:
                a_filters.append(f"{narr_labels[0]}asplit=2[narr_out][narr_sc]")
            else:
                a_filters.append(
                    f"{''.join(narr_labels)}amix=inputs={len(narr_labels)}:duration=first:normalize=0,"
                    f"asplit=2[narr_out][narr_sc]"
                )
            mix_labels.append("[narr_out]")
        else:
            mix_labels.extend(narr_labels)

        if bgm_path is not None:
            inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            b_idx = next_idx
            next_idx += 1
            bgm_gain = self._db_to_amp(self.cfg.render.bgm_volume_db)
            fade_out_d = min(0.45, total_dur * 0.15)
            fade_out_st = max(0.0, total_dur - fade_out_d)
            bgm_eq_chain = (
                f"[{b_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"highpass=f=70,lowpass=f=12500,equalizer=f=2200:t=q:w=1.2:g=-4.5,"
                f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d=0.05,afade=t=out:st={fade_out_st:.3f}:d={fade_out_d:.3f},"
                f"volume={bgm_gain:.4f}"
            )
            if use_sidechain:
                a_filters.append(f"{bgm_eq_chain}[bgm_pre]")
                a_filters.append(
                    "[bgm_pre][narr_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=220:makeup=1[bgm_a]"
                )
            else:
                a_filters.append(f"{bgm_eq_chain}[bgm_a]")
            mix_labels.append("[bgm_a]")

        a_filters.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
            f"alimiter=limit=0.95,"
            f"loudnorm=I={self.cfg.voice.target_lufs:.1f}:TP=-1.5:LRA=8[afinal]"
        )

        run_ffmpeg(
            [
                "-y",
                *inputs,
                "-filter_complex",
                ";".join(v_filters + a_filters),
                "-map",
                "[vfinal]",
                "-map",
                "[afinal]",
                "-t",
                f"{total_dur:.3f}",
                "-r",
                str(self.cfg.render.fps),
                "-c:v",
                self.cfg.render.video_codec,
                "-crf",
                str(self.cfg.render.crf),
                "-preset",
                self.cfg.render.preset,
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                self.cfg.render.audio_bitrate,
                "-ar",
                "48000",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                str(output_mp4),
            ]
        )
        return output_mp4

    @staticmethod
    def _blur_zone_filters(
        in_label: str,
        out_label: str,
        bz: BlurZone,
        stage_w: int,
        stage_h: int,
        act_start: float = 0.0,
        act_end: float = 99999.0,
        act_speed: float = 1.0,
        fps: int = 30,
    ) -> list[str]:
        enable_expr = ""
        if bz.start_sec is not None or bz.end_sec is not None:
            zs = 0.0 if bz.start_sec is None else float(bz.start_sec)
            ze = 99999.0 if bz.end_sec is None else float(bz.end_sec)
            if ze <= act_start + 0.01 or zs >= act_end - 0.01:
                return []
            if zs > act_start + 0.01 or ze < act_end - 0.01:
                loc_s = max(0.0, (zs - act_start) / max(0.25, act_speed))
                loc_e = max(loc_s + 0.05, (min(ze, act_end) - act_start) / max(0.25, act_speed))
                enable_expr = f":enable='between(t,{loc_s:.3f},{loc_e:.3f})'"

        bx = max(0, min(stage_w - 8, int(round(bz.x * stage_w))))
        by = max(0, min(stage_h - 8, int(round(bz.y * stage_h))))
        bw = max(8, min(stage_w - bx, int(round(bz.w * stage_w))))
        bh = max(8, min(stage_h - by, int(round(bz.h * stage_h))))

        can_delogo = (
            bz.use_delogo
            and bw >= 12
            and bh >= 12
            and bx >= 2
            and by >= 2
            and (bx + bw) <= stage_w - 2
            and (by + bh) <= stage_h - 2
        )
        feather = int(bz.feather_px)

        if feather > 0 and bw >= 12 and bh >= 12:
            ox = max(0, bx - feather)
            oy = max(0, by - feather)
            ow = max(12, (min(stage_w - ox, bx + bw + feather - ox) // 2) * 2)
            oh = max(12, (min(stage_h - oy, by + bh + feather - oy) // 2) * 2)
            ix = max(0, bx - ox)
            iy = max(0, by - oy)
            iw = max(4, min(bw, ow - ix))
            ih = max(4, min(bh, oh - iy))
            raw_sigma = min(bz.sigma, 14) if can_delogo else bz.sigma
            sigma = max(4, min(raw_sigma, min(ow, oh) // 4 or 4))
            mblur = max(2, min(feather // 2, min(ow, oh) // 4 or 2))
            pre = f"delogo=x={bx}:y={by}:w={bw}:h={bh}:show=0," if can_delogo else ""
            return [
                f"[{in_label}]split=2[{in_label}_base][{in_label}_crop]",
                f"[{in_label}_crop]{pre}crop={ow}:{oh}:{ox}:{oy},boxblur={sigma}:2,format=rgba[{in_label}_blur]",
                (
                    f"color=c=black:s={ow}x{oh}:r={fps}:d=0.04,"
                    f"drawbox=x={ix}:y={iy}:w={iw}:h={ih}:color=white@1.0:t=fill,"
                    f"boxblur={mblur}:2,format=gray,loop=-1:size=1:start=0[{in_label}_msk]"
                ),
                f"[{in_label}_blur][{in_label}_msk]alphamerge=shortest=1[{in_label}_soft]",
                f"[{in_label}_base][{in_label}_soft]overlay={ox}:{oy}:format=auto{enable_expr},format=yuv420p[{out_label}]",
            ]

        sigma = max(4, min(bz.sigma, min(bw, bh) // 4 or 4))
        pre = f"delogo=x={bx}:y={by}:w={bw}:h={bh}:show=0," if can_delogo else ""
        return [
            f"[{in_label}]split=2[{in_label}_base][{in_label}_crop]",
            f"[{in_label}_crop]{pre}crop={bw}:{bh}:{bx}:{by},boxblur={sigma}:2[{in_label}_blur]",
            f"[{in_label}_base][{in_label}_blur]overlay={bx}:{by}{enable_expr}[{out_label}]",
        ]

    @staticmethod
    def _db_to_amp(db: float) -> float:
        return math.pow(10.0, db / 20.0)

    @staticmethod
    def _atempo_chain(speed: float) -> str:
        s = max(0.4, min(2.5, speed))
        if 0.5 <= s <= 2.0:
            return f"atempo={s:.4f}"
        if s < 0.5:
            return f"atempo=0.5,atempo={s / 0.5:.4f}"
        return f"atempo=2.0,atempo={s / 2.0:.4f}"

    def _resolve_bgm_path(self) -> Path | None:
        if self.cfg.render.bgm_path:
            p = Path(self.cfg.render.bgm_path)
            if p.exists():
                return p
            rel = self.cfg.project_root / p
            if rel.exists():
                return rel
        bgm_dir = self.cfg.assets_dir / "bgm"
        if bgm_dir.exists():
            for ext in ("*.mp3", "*.wav", "*.m4a"):
                matches = sorted(bgm_dir.glob(ext))
                if matches:
                    return matches[0]
        return None

    @staticmethod
    def _write_srt(path: Path, entries: list[tuple[int, float, float, str]]) -> None:
        blocks = []
        for idx, start, end, text in entries:
            blocks.append(
                f"{idx}\n{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}\n{text}\n"
            )
        path.write_text("\n".join(blocks), encoding="utf-8")

    @staticmethod
    def _write_upload_pack(path: Path, plan: EpisodePlan) -> None:
        hashtags = " ".join(plan.youtube.hashtags)
        perm_block = ""
        if plan.candidate and plan.candidate.risk.permission_message_en:
            perm_block = (
                "\n## 원작자 사용 허락 요청 영문 DM 템플릿 (선택 권장)\n\n"
                "```text\n"
                f"{plan.candidate.risk.permission_message_en}\n"
                "```\n"
            )
        content = (
            f"# YouTube Shorts 업로드 패키지 — `{plan.episode_id}`\n\n"
            f"## 1. 쇼츠 제목\n"
            f"{plan.youtube.title}\n\n"
            f"## 2. 상단 고정 배너\n"
            f"- 1줄(노랑): `{plan.top_banner.line1}`\n"
            f"- 2줄(흰색): `{plan.top_banner.line2}`\n\n"
            f"## 3. 설명란 (복사 붙여넣기)\n"
            f"```text\n{plan.youtube.description}\n\n{hashtags}\n```\n\n"
            f"## 4. 고정 댓글 (참여 유도)\n"
            f"{plan.youtube.pinned_comment}\n\n"
            f"## 5. 독창성(YPP) 기획 요약\n"
            f"- 컨셉: {plan.concept_summary}\n"
            f"- 독창적 각색 포인트: {plan.original_angle}\n"
            f"{perm_block}"
        )
        path.write_text(content, encoding="utf-8")
