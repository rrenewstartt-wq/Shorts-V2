"""FFmpeg 9:16 Shorts composer with audio-first sync, freeze frames, zoom-in, blur zones, and QA exports."""

from __future__ import annotations

import json
import math
from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import (
    Beat,
    BlurZone,
    EffectType,
    EpisodePlan,
    RenderArtifacts,
)
from shorts_v2.render.overlays import render_beat_overlay_png
from shorts_v2.render.sfx import synthesize_sfx
from shorts_v2.render.theme import ShortsTheme
from shorts_v2.utils.media import build_contact_sheet, probe_media, run_ffmpeg
from shorts_v2.utils.text import format_srt_timestamp


class ShortsComposer:
    """Composes an audited EpisodePlan + VoxCPM2 narration audio into a broadcast 1080x1920 MP4."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.theme = ShortsTheme.from_config(cfg)

    def compose(self, plan: EpisodePlan, episode_dir: Path) -> RenderArtifacts:
        source_path = Path(plan.source_video_path).resolve()
        if not source_path.exists():
            raise FileNotFoundError(f"Source video not found: {source_path}")

        source_probe = probe_media(source_path)
        render_dir = episode_dir / "render"
        seg_dir = render_dir / "segments"
        overlay_dir = render_dir / "overlays"
        sfx_dir = render_dir / "sfx"
        for d in (render_dir, seg_dir, overlay_dir, sfx_dir):
            d.mkdir(parents=True, exist_ok=True)

        segment_paths: list[Path] = []
        srt_entries: list[tuple[int, float, float, str]] = []
        cursor_sec = 0.0

        for beat in plan.beats:
            seg_mp4, actual_dur = self._render_beat_segment(
                beat=beat,
                plan=plan,
                source_path=source_path,
                source_has_audio=source_probe.has_audio,
                source_width=source_probe.width,
                source_height=source_probe.height,
                seg_dir=seg_dir,
                overlay_dir=overlay_dir,
                sfx_dir=sfx_dir,
            )
            segment_paths.append(seg_mp4)
            beat.rendered_duration_sec = round(actual_dur, 3)

            if beat.subtitle_text.strip():
                srt_entries.append(
                    (
                        len(srt_entries) + 1,
                        cursor_sec,
                        cursor_sec + actual_dur,
                        beat.subtitle_text.strip(),
                    )
                )
            cursor_sec += actual_dur

        # Concatenate all normalized beat segments
        concat_list = render_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in segment_paths) + "\n",
            encoding="utf-8",
        )
        merged_mp4 = render_dir / "merged_no_bgm.mp4"
        run_ffmpeg(
            [
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(merged_mp4),
            ]
        )

        # Final master encode (+ optional royalty-free BGM + -14 LUFS loudness normalization)
        final_mp4 = episode_dir / f"{plan.episode_id}_short.mp4"
        bgm_path = self._resolve_bgm_path()
        if bgm_path is not None:
            bgm_gain = self._db_to_amp(self.cfg.render.bgm_volume_db)
            run_ffmpeg(
                [
                    "-y",
                    "-i",
                    str(merged_mp4),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(bgm_path),
                    "-filter_complex",
                    (
                        f"[1:a]aresample=48000,volume={bgm_gain:.4f}[bgm];"
                        f"[0:a][bgm]amix=inputs=2:duration=first:normalize=0,"
                        f"loudnorm=I={self.cfg.voice.target_lufs:.1f}:TP=-1.5:LRA=8[aout]"
                    ),
                    "-map",
                    "0:v",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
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
                    str(final_mp4),
                ]
            )
        else:
            run_ffmpeg(
                [
                    "-y",
                    "-i",
                    str(merged_mp4),
                    "-c:v",
                    "copy",
                    "-af",
                    f"loudnorm=I={self.cfg.voice.target_lufs:.1f}:TP=-1.5:LRA=8",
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
                    str(final_mp4),
                ]
            )

        srt_path = episode_dir / "subtitles.srt"
        self._write_srt(srt_path, srt_entries)

        upload_pack = episode_dir / "upload_pack.md"
        self._write_upload_pack(upload_pack, plan)

        qa_png = episode_dir / "qa_frames.png"
        build_contact_sheet(final_mp4, qa_png, cols=3, tile_width=360)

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

    def _render_beat_segment(
        self,
        beat: Beat,
        plan: EpisodePlan,
        source_path: Path,
        source_has_audio: bool,
        source_width: int,
        source_height: int,
        seg_dir: Path,
        overlay_dir: Path,
        sfx_dir: Path,
    ) -> tuple[Path, float]:
        fps = self.cfg.render.fps
        stage_w = self.theme.width
        stage_h = self.theme.stage_height
        stage_y = self.theme.stage_y

        raw_span = max(0.3, beat.source_end - beat.source_start)
        base_live_dur = max(0.3, raw_span / max(0.4, beat.speed))
        freeze_fx = next((fx for fx in beat.effects if fx.type == EffectType.FREEZE_FRAME), None)
        zoom_fx = next((fx for fx in beat.effects if fx.type == EffectType.ZOOM_IN), None)

        narr_dur = float(beat.audio_duration_sec or 0.0)
        beat_pad = 0.22 if narr_dur > 0 else 0.0

        # Audio-first synchronization: guarantee narration never clips off
        freeze_hold = freeze_fx.freeze_hold_sec if freeze_fx else 0.0
        target_dur = max(base_live_dur + freeze_hold, narr_dur + beat_pad)

        if freeze_fx:
            # Extend freeze hold cleanly to absorb any extra narration commentary time
            freeze_hold = max(freeze_hold, target_dur - base_live_dur)
            live_dur = base_live_dur
            effective_speed = beat.speed
        else:
            extra_needed = target_dur - base_live_dur
            if extra_needed > 0.05:
                # Gently slow down within natural bounds, then micro-hold final frame if still needed
                natural_speed = max(0.76, raw_span / target_dur)
                effective_speed = min(beat.speed, natural_speed)
                live_dur = raw_span / effective_speed
                freeze_hold = max(0.0, target_dur - live_dur)
            else:
                effective_speed = beat.speed
                live_dur = base_live_dur
                freeze_hold = 0.0

        total_dur = round(live_dur + freeze_hold, 3)

        # Render Pillow overlay PNG(s). On freeze_frame beats, pop in freeze vignette & comic callouts
        # right at the moment the frame freezes (t >= live_dur) synced with the freeze_stop SFX!
        inputs: list[str] = ["-i", str(source_path)]
        next_in_idx = 1

        if freeze_fx is not None:
            live_png = overlay_dir / f"beat_{beat.index:02d}_live.png"
            freeze_png = overlay_dir / f"beat_{beat.index:02d}_freeze.png"
            render_beat_overlay_png(
                output_path=live_png,
                banner=plan.top_banner,
                credit=plan.credit,
                beat=beat,
                theme=self.theme,
                include_freeze_fx=False,
            )
            render_beat_overlay_png(
                output_path=freeze_png,
                banner=plan.top_banner,
                credit=plan.credit,
                beat=beat,
                theme=self.theme,
                include_freeze_fx=True,
            )
            live_ov_idx = next_in_idx
            inputs.extend(["-i", str(live_png)])
            next_in_idx += 1
            freeze_ov_idx = next_in_idx
            inputs.extend(["-i", str(freeze_png)])
            next_in_idx += 1
        else:
            overlay_png = overlay_dir / f"beat_{beat.index:02d}.png"
            render_beat_overlay_png(
                output_path=overlay_png,
                banner=plan.top_banner,
                credit=plan.credit,
                beat=beat,
                theme=self.theme,
                include_freeze_fx=False,
            )
            live_ov_idx = next_in_idx
            freeze_ov_idx = -1
            inputs.extend(["-i", str(overlay_png)])
            next_in_idx += 1

        # Build video filtergraph for this beat
        v_filters: list[str] = []
        v_filters.append(
            f"[0:v]trim=start={beat.source_start:.3f}:end={beat.source_end:.3f},"
            f"setpts=(PTS-STARTPTS)/{effective_speed:.4f},fps={fps},format=yuv420p[raw]"
        )

        # Fit clip into the 1080x1320 center video stage cleanly
        is_landscape = source_width > source_height * 1.15
        if is_landscape:
            # Blurred ambient stage fill + crisp sharp foreground clip centered
            v_filters.append("[raw]split=2[bg_src][fg_src]")
            v_filters.append(
                f"[bg_src]scale={stage_w}:{stage_h}:force_original_aspect_ratio=increase,"
                f"crop={stage_w}:{stage_h},boxblur=24:2,eq=brightness=-0.12[bg_fit]"
            )
            v_filters.append(
                f"[fg_src]scale={stage_w}:{stage_h}:force_original_aspect_ratio=decrease[fg_fit]"
            )
            v_filters.append("[bg_fit][fg_fit]overlay=(W-w)/2:(H-h)/2[stage0]")
        else:
            v_filters.append(
                f"[raw]scale={stage_w}:{stage_h}:force_original_aspect_ratio=increase,"
                f"crop={stage_w}:{stage_h}[stage0]"
            )

        cur_label = "stage0"

        # Apply optional foreign subtitle/watermark blur boxes
        for b_idx, bz in enumerate(plan.blur_zones):
            next_label = f"stage_b{b_idx}"
            v_filters.extend(self._blur_zone_filters(cur_label, next_label, bz, stage_w, stage_h))
            cur_label = next_label

        # Apply optional smooth punch-zoom targeting (target_x, target_y)
        if zoom_fx is not None and zoom_fx.zoom_factor > 1.01:
            total_live_frames = max(1, int(round(live_dur * fps)))
            zf = zoom_fx.zoom_factor
            tx = zoom_fx.target_x
            ty = zoom_fx.target_y
            next_label = "stage_zoom"
            up_w = int(round(stage_w * 1.35)) // 2 * 2
            up_h = int(round(stage_h * 1.35)) // 2 * 2
            v_filters.append(
                f"[{cur_label}]scale={up_w}:{up_h}:flags=bilinear,"
                f"zoompan=z='1+({zf:.3f}-1)*min(1,on/{total_live_frames})':"
                f"x='(iw-iw/zoom)*{tx:.3f}':y='(ih-ih/zoom)*{ty:.3f}':"
                f"d=1:s={stage_w}x{stage_h}:fps={fps}[{next_label}]"
            )
            cur_label = next_label

        # Extend final frame cleanly for freeze-frame commentary hold (or micro audio-sync hold)
        if freeze_hold > 0.02:
            next_label = "stage_hold"
            v_filters.append(
                f"[{cur_label}]tpad=stop_mode=clone:stop_duration={freeze_hold:.3f}[{next_label}]"
            )
            cur_label = next_label

        # Place stage onto full 1080x1920 black canvas and composite RGBA Pillow overlay(s)
        v_filters.append(
            f"[{cur_label}]pad={self.theme.width}:{self.theme.height}:0:{stage_y}:color=black[padded]"
        )
        if freeze_ov_idx >= 0:
            v_filters.append(
                f"[padded][{live_ov_idx}:v]overlay=0:0:format=auto:eof_action=repeat:"
                f"enable='lt(t,{live_dur:.3f})'[v_live]"
            )
            v_filters.append(
                f"[v_live][{freeze_ov_idx}:v]overlay=0:0:format=auto:eof_action=repeat:"
                f"enable='gte(t,{live_dur:.3f})',format=yuv420p[vout]"
            )
        else:
            v_filters.append(
                f"[padded][{live_ov_idx}:v]overlay=0:0:format=auto:eof_action=repeat,"
                f"format=yuv420p[vout]"
            )

        # Prepare audio mix graph
        audio_mix_labels: list[str] = []
        a_filters: list[str] = []

        # Base silence bed of exact beat duration (guarantees stereo 48kHz track even on muted clips)
        a_filters.append(
            f"anullsrc=r=48000:cl=stereo,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[sil]"
        )
        audio_mix_labels.append("[sil]")

        # Source audio (ducked during narration, louder during reaction pauses)
        if source_has_audio:
            duck_db = (
                self.cfg.render.source_audio_normal_db
                if (beat.keep_source_audio and narr_dur == 0)
                else (
                    self.cfg.render.source_audio_duck_db
                    if plan.use_audio_ducking
                    else self.cfg.render.source_audio_normal_db
                )
            )
            src_gain = self._db_to_amp(duck_db)
            tempo_chain = self._atempo_chain(effective_speed)
            a_filters.append(
                f"[0:a]atrim=start={beat.source_start:.3f}:end={beat.source_end:.3f},"
                f"asetpts=PTS-STARTPTS,{tempo_chain},aresample=48000,"
                f"aformat=channel_layouts=stereo,volume={src_gain:.4f},"
                f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[src_a]"
            )
            audio_mix_labels.append("[src_a]")

        # VoxCPM2 narration track
        if beat.audio_path and Path(beat.audio_path).exists():
            inputs.extend(["-i", beat.audio_path])
            a_filters.append(
                f"[{next_in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay=40|40,apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[narr_a]"
            )
            audio_mix_labels.append("[narr_a]")
            next_in_idx += 1

        # Procedural comedy SFX cue
        if self.cfg.render.enable_procedural_sfx:
            sfx_wav = synthesize_sfx(beat.sfx, sfx_dir / f"beat_{beat.index:02d}_{beat.sfx.value}.wav")
            if sfx_wav is not None and sfx_wav.exists():
                inputs.extend(["-i", str(sfx_wav)])
                sfx_gain = self._db_to_amp(self.cfg.render.sfx_volume_db)
                delay_ms = int(round(live_dur * 1000)) if freeze_fx else 20
                a_filters.append(
                    f"[{next_in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                    f"volume={sfx_gain:.4f},adelay={delay_ms}|{delay_ms},"
                    f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[sfx_a]"
                )
                audio_mix_labels.append("[sfx_a]")
                next_in_idx += 1

        a_filters.append(
            f"{''.join(audio_mix_labels)}amix=inputs={len(audio_mix_labels)}:duration=first:normalize=0,"
            f"alimiter=limit=0.95[aout]"
        )

        filter_complex = ";".join(v_filters + a_filters)
        out_seg = seg_dir / f"seg_{beat.index:02d}.mp4"

        run_ffmpeg(
            [
                "-y",
                *inputs,
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                f"{total_dur:.3f}",
                "-r",
                str(fps),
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
                str(out_seg),
            ]
        )

        probed_dur = probe_media(out_seg).duration_sec
        return out_seg, probed_dur

    @staticmethod
    def _blur_zone_filters(
        in_label: str,
        out_label: str,
        bz: BlurZone,
        stage_w: int,
        stage_h: int,
    ) -> list[str]:
        bx = max(0, min(stage_w - 8, int(round(bz.x * stage_w))))
        by = max(0, min(stage_h - 8, int(round(bz.y * stage_h))))
        bw = max(8, min(stage_w - bx, int(round(bz.w * stage_w))))
        bh = max(8, min(stage_h - by, int(round(bz.h * stage_h))))
        sigma = max(4, min(bz.sigma, min(bw, bh) // 4 or 4))
        return [
            f"[{in_label}]split=2[{in_label}_base][{in_label}_crop]",
            f"[{in_label}_crop]crop={bw}:{bh}:{bx}:{by},boxblur={sigma}:2[{in_label}_blur]",
            f"[{in_label}_base][{in_label}_blur]overlay={bx}:{by}[{out_label}]",
        ]

    @staticmethod
    def _db_to_amp(db: float) -> float:
        return math.pow(10.0, db / 20.0)

    @staticmethod
    def _atempo_chain(speed: float) -> str:
        """Build valid FFmpeg atempo filter chain (each stage supports 0.5..2.0)."""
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
