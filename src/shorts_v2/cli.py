"""Rich command-line interface for Shorts-V2."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from shorts_v2.config import load_config
from shorts_v2.models import EpisodePlan, RedditCandidate
from shorts_v2.pipeline import ShortsPipeline
from shorts_v2.planning.planner import EpisodePlanner
from shorts_v2.render.composer import ShortsComposer
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.sourcing.reddit import RedditSourcer
from shorts_v2.utils.media import run_ffmpeg
from shorts_v2.voice.engine import synthesize_episode_narration
from shorts_v2.voice.profiles import VoiceProfileManager
from shorts_v2.ypp.auditor import YppAuditor

console = Console()


def _load_episode_plan(episode_dir: Path) -> EpisodePlan:
    plan_file = episode_dir / "episode.json"
    if not plan_file.exists():
        raise FileNotFoundError(f"`episode.json` not found in {episode_dir}. Run `shorts-v2 plan` first.")
    return EpisodePlan.model_validate_json(plan_file.read_text(encoding="utf-8"))


def _print_audit_table(report) -> None:
    color = "green" if report.passed else "red"
    status = "PASS" if report.passed else "FAIL"
    table = Table(title=f"YPP Originality Gate — [{color}]{status} ({report.total_score}/100)[/{color}]")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Score", justify="right")
    table.add_column("Detail")
    for c in report.checks:
        st = "[green]PASS[/green]" if c.passed else "[red]FAIL[/red]"
        table.add_row(c.name, st, f"{c.score}/{c.weight}", c.detail)
    console.print(table)
    for w in report.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")


def _cmd_source(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    sourcer = RedditSourcer(cfg)
    subs = args.subreddits if args.subreddits else None
    candidates = sourcer.discover(
        subreddits=subs,
        top_n=args.top,
        skip_processed=not args.include_processed,
        approved_only=not args.include_risky,
    )

    out_json = cfg.workspace_dir / "candidates.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(
        json.dumps([c.model_dump() for c in candidates], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    table = Table(title=f"Top {len(candidates)} Viral Reddit Humor Candidates")
    table.add_column("#", justify="right")
    table.add_column("Subreddit", style="magenta")
    table.add_column("Score", justify="right")
    table.add_column("Dur(s)", justify="right")
    table.add_column("Viral", justify="right", style="green")
    table.add_column("Risk")
    table.add_column("Title")
    for idx, c in enumerate(candidates):
        risk_color = {"low": "green", "medium": "yellow", "high": "red"}[c.risk.level]
        table.add_row(
            str(idx),
            f"r/{c.subreddit}",
            f"{c.score:,}",
            f"{c.duration_sec:.0f}",
            f"{c.viral_score:.1f}",
            f"[{risk_color}]{c.risk.level}[/{risk_color}]",
            c.title[:52],
        )
    console.print(table)
    console.print(f"Saved candidate list -> [cyan]{out_json}[/cyan]")

    if args.download and candidates:
        for c in candidates[: args.download]:
            ep_dir = cfg.workspace_dir / "episodes" / c.id
            path = sourcer.download_candidate(c, ep_dir)
            (ep_dir / "candidate.json").write_text(c.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"Downloaded [green]{c.id}[/green] -> {path}")
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cand, ep_dir = ingest_local_video(
        video_path=args.video,
        cfg=cfg,
        title=args.title or "",
        author=args.author or "original_creator",
        subreddit=args.subreddit or "Unexpected",
        source_url=args.url or "",
        platform=args.platform or "Reddit",
    )
    console.print(f"[green]Ingested[/green] episode `{cand.id}` -> [cyan]{ep_dir}[/cyan]")
    console.print(f"Duration: {cand.duration_sec:.2f}s | Risk: {cand.risk.level}")
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    cand_file = ep_dir / "candidate.json"
    if not cand_file.exists():
        raise FileNotFoundError(f"`candidate.json` not found inside {ep_dir}")
    cand = RedditCandidate.model_validate_json(cand_file.read_text(encoding="utf-8"))
    planner = EpisodePlanner(cfg)
    plan = planner.create_plan(cand, ep_dir, mode=args.mode)
    console.print(
        Panel(
            f"[yellow]{plan.top_banner.line1}[/yellow]\n[white]{plan.top_banner.line2}[/white]\n\n"
            f"Beats: {len(plan.beats)} | Saved: {ep_dir / 'episode.json'}",
            title=f"Episode Plan Created ({args.mode})",
        )
    )
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    plan = _load_episode_plan(ep_dir)
    report = YppAuditor(cfg).audit(plan, output_dir=ep_dir)
    _print_audit_table(report)
    console.print(f"Report saved -> [cyan]{ep_dir / 'ypp_report.md'}[/cyan]")
    return 0 if report.passed else 2


def _cmd_voice_register(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    mgr = VoiceProfileManager(cfg.voices_dir)
    profile, warnings = mgr.register(
        name=args.name,
        raw_audio_path=args.audio,
        cloning_mode=args.mode,
        prompt_text=args.prompt_text,
        lora_weights_path=args.lora_path,
        notes=args.notes or "",
        target_sample_rate=cfg.voice.sample_rate,
    )
    console.print(
        f"[green]Registered VoxCPM2 profile '{profile.name}'[/green] "
        f"({profile.cloning_mode}, {profile.reference_duration_sec:.2f}s @ {profile.sample_rate}Hz)"
    )
    console.print(f"Reference WAV -> [cyan]{profile.reference_wav_path}[/cyan]")
    for w in warnings:
        console.print(f"[yellow]Audio Warning:[/yellow] {w}")
    return 0


def _cmd_voice_list(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    profiles = VoiceProfileManager(cfg.voices_dir).list_profiles()
    table = Table(title="Registered VoxCPM2 Voice Profiles")
    table.add_column("Name", style="cyan")
    table.add_column("Mode")
    table.add_column("Duration", justify="right")
    table.add_column("Reference WAV")
    for p in profiles:
        table.add_row(p.name, p.cloning_mode, f"{p.reference_duration_sec:.1f}s", p.reference_wav_path)
    console.print(table)
    return 0


def _cmd_voice_synth(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    plan = _load_episode_plan(ep_dir)
    manifest = synthesize_episode_narration(
        plan=plan,
        episode_dir=ep_dir,
        cfg=cfg,
        backend_override=args.backend,
        profile_name=args.profile,
        recordings_dir=Path(args.recordings_dir) if args.recordings_dir else None,
    )
    console.print(
        f"[green]Synthesized {len(manifest.segments)} narration beats[/green] "
        f"(backend={manifest.backend}, total={manifest.total_narration_sec:.2f}s @ {manifest.sample_rate}Hz)"
    )
    return 0


def _cmd_voice_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from shorts_v2.voice.server import create_voxcpm2_app

    cfg = load_config(args.config)
    if args.device:
        cfg.voice.device = args.device
    app = create_voxcpm2_app(cfg)
    console.print(
        f"[green]Starting Shorts-V2 VoxCPM2 server[/green] on http://{args.host}:{args.port} "
        f"(model={cfg.voice.model_id}, device={cfg.voice.device})"
    )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    plan = _load_episode_plan(ep_dir)
    if not args.skip_audit:
        report = YppAuditor(cfg).audit(plan, output_dir=ep_dir)
        _print_audit_table(report)
        if not report.passed:
            console.print("[red]Render aborted by YPP Originality Gate.[/red] Fix issues or pass `--skip-audit`.")
            return 2

    artifacts = ShortsComposer(cfg).compose(plan, ep_dir)
    console.print(
        Panel(
            f"MP4: [green]{artifacts.output_mp4}[/green]\n"
            f"SRT: {artifacts.srt_path}\n"
            f"Upload Pack: {artifacts.upload_pack_md}\n"
            f"QA Contact Sheet: {artifacts.qa_frames_png}\n"
            f"Spec: {artifacts.width}x{artifacts.height} @ {artifacts.fps}fps, {artifacts.duration_sec:.2f}s "
            f"({artifacts.file_size_bytes / 1024 / 1024:.2f} MB)",
            title="Shorts Render Complete",
        )
    )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    pipeline = ShortsPipeline(cfg)
    if args.video:
        res = pipeline.run_from_local_video(
            video_path=args.video,
            title=args.title or "",
            author=args.author or "original_creator",
            subreddit=args.subreddit or "Unexpected",
            source_url=args.url or "",
            plan_mode=args.plan_mode,
            voice_backend=args.voice_backend,
            voice_profile=args.profile,
            skip_audit=args.skip_audit,
        )
    else:
        res = pipeline.run_from_reddit(
            subreddits=args.subreddits if args.subreddits else None,
            pick_index=args.pick,
            plan_mode=args.plan_mode,
            voice_backend=args.voice_backend,
            voice_profile=args.profile,
            skip_audit=args.skip_audit,
        )

    _print_audit_table(res.audit)
    console.print(
        Panel(
            f"Episode: [cyan]{res.episode_dir}[/cyan]\n"
            f"Final MP4: [green]{res.render.output_mp4}[/green]\n"
            f"Upload Pack: {res.render.upload_pack_md}\n"
            f"QA Frames: {res.render.qa_frames_png}\n"
            f"Duration: {res.render.duration_sec:.2f}s ({res.render.width}x{res.render.height})",
            title="Shorts-V2 E2E Pipeline Complete",
        )
    )
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """Create a synthetic demo clip and run the entire offline E2E pipeline to verify installation."""
    cfg = load_config(args.config)
    cfg.render.preset = "veryfast"
    demo_dir = cfg.workspace_dir / "demo_episode"
    demo_dir.mkdir(parents=True, exist_ok=True)
    demo_src = demo_dir / "demo_clip_raw.mp4"

    # Generate a colorful 16-second vertical test clip with motion + audio tone
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=720x960:rate=30:duration=16",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=280:sample_rate=48000:duration=16",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(demo_src),
        ]
    )

    pipeline = ShortsPipeline(cfg)
    res = pipeline.run_from_local_video(
        video_path=demo_src,
        title="Wait until the end — rookie outsmarts everyone",
        author="demo_creator",
        subreddit="Unexpected",
        source_url="https://www.reddit.com/r/Unexpected/comments/demo123/",
        plan_mode="template",
        voice_backend="dry_run",
        episode_dir=demo_dir,
    )
    _print_audit_table(res.audit)
    console.print(
        Panel(
            f"Final Demo Short: [green]{res.render.output_mp4}[/green]\n"
            f"QA Contact Sheet: [cyan]{res.render.qa_frames_png}[/cyan]\n"
            f"Upload Pack: {res.render.upload_pack_md}\n"
            f"Duration: {res.render.duration_sec:.2f}s | Size: {res.render.file_size_bytes / 1024:.1f} KB",
            title="Demo Verification Passed",
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Standalone Studio Harness CLI (`shorts-v2 harness ...` / `studio_harness.py`)
# ---------------------------------------------------------------------------

def _cmd_harness_init(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    state = StudioHarness(cfg).init_episode(ep_dir, episode_id=args.episode_id)
    console.print(
        f"[green]Initialized Shorts-V2 Studio Harness[/green] `{state.episode_id}` "
        f"({len(state.divisions)} divisions, {len(state.councils)} councils) -> [cyan]{ep_dir / 'harness'}[/cyan]"
    )
    return 0


def _cmd_harness_status(args: argparse.Namespace) -> int:
    from shorts_v2.harness.registry import COUNCILS, DIVISIONS
    from shorts_v2.harness.state import load_or_init_state

    ep_dir = Path(args.episode_dir).resolve()
    state = load_or_init_state(ep_dir)

    d_table = Table(title=f"Shorts-V2 Studio Divisions — {state.episode_id}")
    d_table.add_column("Division", style="cyan")
    d_table.add_column("본부명")
    d_table.add_column("Status")
    d_table.add_column("Agent ID")
    d_table.add_column("Craft Cells")
    for spec in DIVISIONS:
        so = state.divisions[spec.id]
        color = {"completed": "green", "rejected": "red", "pending": "yellow"}[so.status]
        agent = so.provenance.agent_id if so.provenance else "-"
        d_table.add_row(
            spec.id,
            spec.korean_name,
            f"[{color}]{so.status}[/{color}]",
            agent,
            ", ".join(spec.craft_cells),
        )
    console.print(d_table)

    c_table = Table(title="Cross-Team Councils")
    c_table.add_column("Council", style="magenta")
    c_table.add_column("위원회명")
    c_table.add_column("Status")
    c_table.add_column("Signed By")
    for cspec in COUNCILS:
        cs = state.councils[cspec.id]
        color = {"approved": "green", "rejected": "red", "pending": "yellow"}[cs.status]
        c_table.add_row(
            cspec.id,
            cspec.korean_name,
            f"[{color}]{cs.status}[/{color}]",
            cs.signed_by_agent_id or "-",
        )
    console.print(c_table)
    return 0


def _cmd_harness_signoff(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    so = StudioHarness(cfg).signoff_division(
        ep_dir,
        division_id=args.division,
        agent_id=args.agent_id,
        notes=args.notes or "",
    )
    console.print(
        f"[green]Division signed off:[/green] `{so.division_id}` by `{so.provenance.agent_id}`"  # type: ignore[union-attr]
    )
    return 0


def _cmd_harness_jev_source(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_source_gate(
        ep_dir,
        offline_eval=args.offline_eval,
        agent_id=args.agent_id,
    )
    color = "green" if rep.passed_95 else "red"
    table = Table(
        title=f"Gate 0 — Source & Premise 4-Scorer (Round #{rep.round_number} · [{color}]{rep.source_jev_95_score} · {rep.watch_verdict_binary}[/{color}])"
    )
    table.add_column("Scorer", style="cyan")
    table.add_column("Raw", justify="right")
    table.add_column("Parity", justify="right")
    for name, vals in rep.scorer_scores.items():
        table.add_row(name, f"{vals['raw']}", f"{vals['parity']}")
    console.print(table)
    console.print(f"Keyframes Sheet: [cyan]{rep.keyframes_sheet_path}[/cyan] (mode={rep.evaluation_mode})")
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_jev_hook(args: argparse.Namespace) -> int:
    from shorts_v2.harness.jev_gates import HookCandidate
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    cands = None
    if args.candidates:
        raw = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
        cands = [HookCandidate.model_validate(item) for item in raw]

    rep = StudioHarness(cfg).run_hook_gate(
        ep_dir,
        candidates=cands,
        offline_eval=args.offline_eval,
        apply_winner_to_plan=not args.no_apply,
        agent_id=args.agent_id,
    )
    color = "green" if rep.passed_95 else "red"
    console.print(
        Panel(
            f"Verdict: [{color}]{'PASS' if rep.passed_95 else 'REJECT'}[/{color}] · '{rep.watch_verdict_binary}' (Round #{rep.round_number}, lang={rep.target_language})\n"
            f"Hook Parity 95+ Score: [bold]{rep.hook_jev_95_score}[/bold] (raw={rep.winner_raw_score}, ref={rep.ref_baseline_raw_score})\n"
            f"H2H Click Win: {rep.h2h_prefer_click_pct}% | Mode: {rep.evaluation_mode} ({rep.model})\n"
            f"Winner: [{rep.winner_id}] {rep.winner_line1} / {rep.winner_line2}",
            title="Gate 1A — Hook Lab (4-Scorer)",
        )
    )
    if rep.scorer_scores:
        table = Table(title="Gate 1A Scorer Breakdown")
        table.add_column("Scorer", style="cyan")
        table.add_column("Raw", justify="right")
        table.add_column("Ref", justify="right")
        table.add_column("Parity", justify="right")
        for name, vals in rep.scorer_scores.items():
            table.add_row(name, f"{vals['raw']}", f"{vals['ref_baseline']}", f"{vals['parity']}")
        console.print(table)
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_jev_score(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_script_gate(
        ep_dir,
        offline_eval=args.offline_eval,
        agent_id=args.agent_id,
    )
    color = "green" if rep.passed_95 else "red"
    table = Table(
        title=f"Gate 1B — Comedy Script 6-Scorer (Round #{rep.round_number} · {rep.target_language} · [{color}]{rep.script_jev_95_score} · {rep.watch_verdict_binary}[/{color}])"
    )
    table.add_column("Scorer", style="cyan")
    table.add_column("Raw", justify="right")
    table.add_column("Ref", justify="right")
    table.add_column("Parity", justify="right")
    for name, vals in rep.scorer_scores.items():
        table.add_row(name, f"{vals['raw']}", f"{vals['ref_baseline']}", f"{vals['parity']}")
    console.print(table)
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_jev_voice(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_voice_gate(
        ep_dir,
        offline_eval=args.offline_eval,
        agent_id=args.agent_id,
    )
    color = "green" if rep.passed_95 else "red"
    table = Table(
        title=f"Gate 1C — Voice & Audio 4-Scorer (Round #{rep.round_number} · {rep.backend} · [{color}]{rep.voice_jev_95_score} · {rep.watch_verdict_binary}[/{color}])"
    )
    table.add_column("Scorer", style="cyan")
    table.add_column("Raw", justify="right")
    table.add_column("Parity", justify="right")
    for name, vals in rep.scorer_scores.items():
        table.add_row(name, f"{vals['raw']}", f"{vals['parity']}")
    console.print(table)
    console.print(
        f"Total: {rep.total_narration_sec:.2f}s | Max beat: {rep.max_beat_dur_sec:.2f}s | Min CPS: {rep.min_chars_per_sec:.2f} (mode={rep.evaluation_mode})"
    )
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_jev_video(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_video_gate(ep_dir, offline_eval=args.offline_eval)
    color = "green" if rep.passed_95 else "red"
    table = Table(
        title=f"Gate 2 — Multimodal Video 5-Scorer (Round #{rep.round_number} · [{color}]{rep.video_parity_95_score} · {rep.watch_verdict_binary}[/{color}])"
    )
    table.add_column("Scorer / Axis", style="cyan")
    table.add_column("Raw", justify="right")
    table.add_column("Parity", justify="right")
    for sc, vals in rep.scorer_scores.items():
        table.add_row(f"[bold]{sc}[/bold]", f"{vals['raw']}", f"{vals['parity']}")
    for ax, vals in rep.axis_scores.items():
        table.add_row(f"  {ax}", f"{vals['raw']}", f"{vals['parity']}")
    console.print(table)
    console.print(
        f"Live motion: {rep.live_motion_pct:.1f}% (max_freeze={rep.max_static_streak_sec:.2f}s) | "
        f"MP4 SHA-256: [cyan]{rep.final_mp4_sha256[:24]}...[/cyan] (mode={rep.evaluation_mode})"
    )
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_jev_all(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_all_jev_gates(
        ep_dir,
        offline_eval=args.offline_eval,
        apply_hook_winner=args.apply_hook,
    )
    color = "green" if rep.all_passed_95 else "red"
    table = Table(
        title=(
            f"5-Stage 23-Scorer TypeSafe Jev Verdict — [{color}]{rep.final_watch_verdict}[/{color}] "
            f"({rep.stages_passed_95}/{rep.stages_total} stages 95+, {rep.total_scorers_evaluated}/23 scorers)"
        )
    )
    table.add_column("Stage", style="cyan")
    table.add_column("Round", justify="right")
    table.add_column("Mode")
    table.add_column("Score", justify="right")
    table.add_column("Scorers", justify="right")
    table.add_column("Status")
    table.add_column("Viewer Verdict")
    for s in rep.stage_summaries:
        st_col = "green" if s["passed_95"] else "red"
        table.add_row(
            s["label"],
            f"#{s['round']}",
            s["evaluation_mode"],
            f"{s['score_95']}",
            str(s["scorer_count"]),
            f"[{st_col}]{s['status']}[/{st_col}]",
            f"[{st_col}]{s['watch_verdict']}[/{st_col}]",
        )
    console.print(table)
    console.print(f"Summary -> [cyan]{ep_dir / 'jev_audit' / 'full_5stage_verdict.md'}[/cyan]")
    for act in rep.next_fix_actions:
        console.print(f"[yellow]Fix:[/yellow] {escape(act)}")
    return 0 if rep.all_passed_95 else 2


def _cmd_harness_jp_qa(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).run_japanese_native_qa(
        ep_dir,
        offline_eval=args.offline_eval,
        verify_audio_asr=(not args.no_asr),
        asr_model=args.asr_model,
    )
    color = "green" if rep.passed_95 else "red"
    table = Table(
        title=(
            f"Japanese 3-Surface Native QA (Round #{rep.round_number} · "
            f"[{color}]{rep.jp_native_qa_95_score} · {rep.verdict}[/{color}])"
        )
    )
    table.add_column("Surface / Question", style="cyan")
    table.add_column("Raw", justify="right")
    table.add_column("Parity", justify="right")
    for sc, vals in rep.scorer_scores.items():
        table.add_row(f"[bold]{sc}[/bold]", f"{vals['raw']}", f"{vals['parity']}")
    for qid, sc_val in rep.question_scores.items():
        table.add_row(f"  {qid}", f"{sc_val}", "-")
    console.print(table)
    console.print(
        f"ASR={rep.asr_verified} ({rep.asr_model or 'off'}) | Screen={rep.screen_verified} | "
        f"Lint issues={len(rep.deterministic_lint_issues)} | Mode={rep.evaluation_mode}"
    )
    console.print(f"Korean QA Report -> [cyan]{ep_dir / 'jev_audit' / 'jp_native_qa_latest.md'}[/cyan]")
    for f in rep.failures:
        console.print(f"[red]Fail:[/red] {escape(f)}")
    return 0 if rep.passed_95 else 2


def _cmd_harness_watch_qa(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    qa = StudioHarness(cfg).record_independent_watch_qa(
        ep_dir,
        qa_agent_id=args.agent_id,
        notes=args.notes or "",
    )
    color = "green" if qa.verdict == "PASS" else "red"
    console.print(
        Panel(
            f"Verdict: [{color}]{qa.verdict}[/{color}] | Independent QA Agent: `{qa.qa_agent_id}`\n"
            f"Final MP4: {qa.width}x{qa.height} @ {qa.fps}fps, {qa.duration_sec:.2f}s\n"
            f"SHA-256: {qa.final_mp4_sha256}",
            title="08_independent_qa Watch-and-Listen Signoff",
        )
    )
    return 0 if qa.verdict == "PASS" else 2


def _cmd_harness_council(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    rep = StudioHarness(cfg).audit_councils(
        ep_dir,
        strict_jev=args.strict_jev,
        require_real_voice=args.require_real_voice,
    )
    color = "green" if rep.ship_ready else "red"
    table = Table(
        title=f"Shorts-V2 Council Governance Audit — [{color}]{'SHIP READY' if rep.ship_ready else 'BLOCKED'}[/{color}] "
        f"(Divs {rep.divisions_completed}/{rep.divisions_total}, Councils {rep.councils_approved}/{rep.councils_total})"
    )
    table.add_column("Scope", style="cyan")
    table.add_column("Status")
    table.add_column("Detail")
    for f in rep.findings:
        st = "[green]PASS[/green]" if f.passed else "[red]FAIL[/red]"
        table.add_row(f.scope, st, f.detail)
    console.print(table)
    for w in rep.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")
    console.print(f"Council report -> [cyan]{ep_dir / 'harness' / 'council_audit.md'}[/cyan]")
    return 0 if rep.ship_ready else 2


def _cmd_harness_publish_drive(args: argparse.Namespace) -> int:
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    ep_dir = Path(args.episode_dir).resolve()
    receipt = StudioHarness(cfg).publish_drive(
        ep_dir,
        folder_id=args.folder_id,
        dry_run=args.dry_run,
    )
    console.print(
        f"[green]Release receipt saved[/green] ({len(receipt['artifacts'])} files, dry_run={receipt['dry_run']}) -> "
        f"[cyan]{ep_dir / 'release_receipt.json'}[/cyan]"
    )
    return 0


def _cmd_harness_full_demo(args: argparse.Namespace) -> int:
    """Run all 9 divisions, 3 Jev 95+ gates, YPP audit, independent QA, and 5 councils on a demo clip."""
    from shorts_v2.harness.runner import StudioHarness

    cfg = load_config(args.config)
    cfg.render.preset = "veryfast"
    demo_dir = cfg.workspace_dir / "harness_demo_episode"
    demo_dir.mkdir(parents=True, exist_ok=True)
    demo_src = demo_dir / "demo_clip_raw.mp4"

    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=720x960:rate=30:duration=14",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=260:sample_rate=48000:duration=14",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(demo_src),
        ]
    )

    harness = StudioHarness(cfg)
    cand, ep_dir = ingest_local_video(
        video_path=demo_src,
        cfg=cfg,
        title="Rookie outsmarts veteran crew with insane plot twist",
        author="demo_creator",
        subreddit="Unexpected",
        source_url="https://www.reddit.com/r/Unexpected/comments/harness_demo/",
        episode_dir=demo_dir,
    )
    harness.init_episode(ep_dir, episode_id=cand.id)
    harness.signoff_division(ep_dir, "01_sourcing_radar", agent_id="sourcing_scout_01", notes="Demo clip screened")

    plan = EpisodePlanner(cfg).create_plan(cand, ep_dir, mode="template")
    harness.signoff_division(ep_dir, "02_beat_forensics", agent_id="beat_forensics_01", notes="8 keyframes mapped")

    offline = args.offline_eval
    hook_rep = harness.run_hook_gate(ep_dir, offline_eval=offline, agent_id="hook_lab_01")
    script_rep = harness.run_script_gate(ep_dir, offline_eval=offline, agent_id="script_team_01")
    if not (hook_rep.passed_95 and script_rep.passed_95):
        raise RuntimeError(f"Gate 1A/1B failed: hook={hook_rep.passed_95}, script={script_rep.passed_95}")

    ypp_rep = YppAuditor(cfg).audit(plan, output_dir=ep_dir)
    if not ypp_rep.passed:
        raise RuntimeError(f"YPP audit failed ({ypp_rep.total_score}/100)")
    harness.signoff_division(ep_dir, "05_ypp_compliance", agent_id="ypp_auditor_01", notes=f"YPP {ypp_rep.total_score}/100")

    synthesize_episode_narration(plan, ep_dir, cfg, backend_override="dry_run")
    harness.signoff_division(ep_dir, "06_voxcpm2_voice", agent_id="voxcpm2_voice_01", notes="48kHz mastered")

    ShortsComposer(cfg).compose(plan, ep_dir)
    harness.signoff_division(ep_dir, "07_visual_direction", agent_id="visual_composer_01", notes="1080x1920 rendered")

    video_rep = harness.run_video_gate(ep_dir, offline_eval=offline)
    if not video_rep.passed_95:
        raise RuntimeError(f"Gate 2 video parity failed ({video_rep.video_parity_95_score})")

    harness.record_independent_watch_qa(
        ep_dir,
        qa_agent_id="qa_independent_watcher_99",
        notes="Independent watch-and-listen QA verified MP4 + 6-frame sheet",
    )
    harness.publish_drive(ep_dir, dry_run=True, release_agent_id="release_desk_01")

    council_rep = harness.audit_councils(ep_dir, strict_jev=not offline)
    color = "green" if council_rep.ship_ready else "red"
    console.print(
        Panel(
            f"Status: [{color}]{'SHIP READY' if council_rep.ship_ready else 'BLOCKED'}[/{color}]\n"
            f"Divisions: {council_rep.divisions_completed}/{council_rep.divisions_total} | "
            f"Councils: {council_rep.councils_approved}/{council_rep.councils_total}\n"
            f"Gate 1A Hook: {hook_rep.hook_jev_95_score} ({hook_rep.watch_verdict_binary})\n"
            f"Gate 1B Script: {script_rep.script_jev_95_score} ({script_rep.watch_verdict_binary})\n"
            f"YPP Score: {ypp_rep.total_score}/100 | Gate 2 Video: {video_rep.video_parity_95_score}\n"
            f"MP4 SHA-256: {council_rep.live_final_mp4_sha256[:24]}...\n"
            f"Audit Report: {ep_dir / 'harness' / 'council_audit.md'}",
            title="Shorts-V2 Standalone Studio Harness Demo Complete",
        )
    )
    return 0 if council_rep.ship_ready else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-v2",
        description="YPP-safe Korean viral humor Shorts studio with Reddit sourcing, VoxCPM2 & Standalone Studio Harness",
    )
    parser.add_argument("--config", default=None, help="Path to custom YAML config file")
    sub = parser.add_subparsers(dest="command", required=True)

    # source
    p_src = sub.add_parser("source", help="Discover and rank viral Reddit humor clips")
    p_src.add_argument("--subreddits", nargs="+", default=None, help="Override subreddit list")
    p_src.add_argument("--top", type=int, default=10, help="Number of candidates to display")
    p_src.add_argument("--download", type=int, default=0, help="Auto-download top N clips")
    p_src.add_argument("--include-processed", action="store_true", help="Include already processed IDs")
    p_src.add_argument("--include-risky", action="store_true", help="Include high-risk agency posts")
    p_src.set_defaults(func=_cmd_source)

    # ingest
    p_ing = sub.add_parser("ingest", help="Ingest a local video clip into an episode workspace")
    p_ing.add_argument("video", help="Path to local video file")
    p_ing.add_argument("--title", default="", help="Original clip title")
    p_ing.add_argument("--author", default="original_creator", help="Original creator handle")
    p_ing.add_argument("--subreddit", default="Unexpected", help="Source subreddit name")
    p_ing.add_argument("--url", default="", help="Source permalink URL")
    p_ing.add_argument("--platform", default="Reddit", help="Source platform name")
    p_ing.set_defaults(func=_cmd_ingest)

    # plan
    p_plan = sub.add_parser("plan", help="Extract keyframes and build Korean comedy EpisodePlan JSON")
    p_plan.add_argument("episode_dir", help="Episode workspace directory")
    p_plan.add_argument("--mode", choices=["auto", "llm", "template"], default="auto")
    p_plan.set_defaults(func=_cmd_plan)

    # audit
    p_aud = sub.add_parser("audit", help="Run YPP Originality & Reused Content Gate")
    p_aud.add_argument("episode_dir", help="Episode workspace directory")
    p_aud.set_defaults(func=_cmd_audit)

    # voice
    p_voice = sub.add_parser("voice", help="Manage VoxCPM2 voice profiles, synthesis, and GPU server")
    v_sub = p_voice.add_subparsers(dest="voice_command", required=True)

    p_vreg = v_sub.add_parser("register", help="Register and preprocess your Korean voice sample for VoxCPM2")
    p_vreg.add_argument("--name", default="default", help="Voice profile name")
    p_vreg.add_argument("--audio", required=True, help="Path to 6-15s voice recording (.wav/.m4a/.mp3)")
    p_vreg.add_argument(
        "--mode",
        choices=["reference_style", "hifi_combined"],
        default="reference_style",
        help="reference_style (supports per-beat emotion tags) or hifi_combined (requires --prompt-text)",
    )
    p_vreg.add_argument("--prompt-text", default=None, help="Exact Korean transcript (required for hifi_combined)")
    p_vreg.add_argument("--lora-path", default=None, help="Optional fine-tuned VoxCPM2 LoRA weights path")
    p_vreg.add_argument("--notes", default="", help="Optional profile description")
    p_vreg.set_defaults(func=_cmd_voice_register)

    p_vlist = v_sub.add_parser("list", help="List registered VoxCPM2 voice profiles")
    p_vlist.set_defaults(func=_cmd_voice_list)

    p_vsynth = v_sub.add_parser("synth", help="Synthesize Korean narration tracks for an episode")
    p_vsynth.add_argument("episode_dir", help="Episode workspace directory")
    p_vsynth.add_argument(
        "--backend",
        choices=["voxcpm2_local", "voxcpm2_http", "pre_recorded", "dry_run"],
        default=None,
    )
    p_vsynth.add_argument("--profile", default=None, help="Registered VoxCPM2 profile name")
    p_vsynth.add_argument("--recordings-dir", default=None, help="Directory with beat_01.wav files (pre_recorded)")
    p_vsynth.set_defaults(func=_cmd_voice_synth)

    p_vserve = v_sub.add_parser("serve", help="Run remote FastAPI VoxCPM2 voice cloning server on GPU host")
    p_vserve.add_argument("--host", default="0.0.0.0")
    p_vserve.add_argument("--port", type=int, default=8765)
    p_vserve.add_argument("--device", default=None, help="Override device (auto|cuda|mps|cpu)")
    p_vserve.set_defaults(func=_cmd_voice_serve)

    # render
    p_ren = sub.add_parser("render", help="Render 1080x1920 9:16 Short + SRT + Upload Pack + QA Frames")
    p_ren.add_argument("episode_dir", help="Episode workspace directory")
    p_ren.add_argument("--skip-audit", action="store_true", help="Bypass YPP gate failure check")
    p_ren.set_defaults(func=_cmd_render)

    # run (full E2E)
    p_run = sub.add_parser("run", help="Run full end-to-end Shorts-V2 pipeline")
    p_run.add_argument("--video", default=None, help="Local clip path (if omitted, fetches from Reddit)")
    p_run.add_argument("--title", default="", help="Clip title (when using --video)")
    p_run.add_argument("--author", default="original_creator", help="Creator handle (when using --video)")
    p_run.add_argument("--subreddit", default="Unexpected", help="Subreddit name (when using --video)")
    p_run.add_argument("--url", default="", help="Source permalink URL (when using --video)")
    p_run.add_argument("--subreddits", nargs="+", default=None, help="Subreddits to scan (Reddit mode)")
    p_run.add_argument("--pick", type=int, default=0, help="Candidate rank index to produce (default: 0)")
    p_run.add_argument("--plan-mode", choices=["auto", "llm", "template"], default="auto")
    p_run.add_argument(
        "--voice-backend",
        choices=["voxcpm2_local", "voxcpm2_http", "pre_recorded", "dry_run"],
        default=None,
    )
    p_run.add_argument("--profile", default=None, help="VoxCPM2 voice profile name")
    p_run.add_argument("--skip-audit", action="store_true", help="Bypass YPP gate check")
    p_run.set_defaults(func=_cmd_run)

    # demo
    p_demo = sub.add_parser("demo", help="Run an offline synthetic E2E demo and generate QA preview")
    p_demo.set_defaults(func=_cmd_demo)

    # harness (Standalone Multi-Agent Studio Harness)
    p_har = sub.add_parser(
        "harness",
        help="Operate Shorts-V2 Standalone Studio Harness (9 divisions, 3 Jev 95+ gates, 5 councils)",
    )
    h_sub = p_har.add_subparsers(dest="harness_command", required=True)

    p_hinit = h_sub.add_parser("init", help="Initialize studio harness state for an episode")
    p_hinit.add_argument("episode_dir")
    p_hinit.add_argument("--episode-id", default=None)
    p_hinit.set_defaults(func=_cmd_harness_init)

    p_hstat = h_sub.add_parser("status", help="Show live board of 9 divisions & 5 councils")
    p_hstat.add_argument("episode_dir")
    p_hstat.set_defaults(func=_cmd_harness_status)

    p_hsign = h_sub.add_parser("signoff", help="Record division signoff with independent agent provenance")
    p_hsign.add_argument("episode_dir")
    p_hsign.add_argument("--division", required=True)
    p_hsign.add_argument("--agent-id", required=True)
    p_hsign.add_argument("--notes", default="")
    p_hsign.set_defaults(func=_cmd_harness_signoff)

    p_hsrc = h_sub.add_parser("jev-source", help="Gate 0: Sourcing & Premise 4-Scorer on keyframes sheet (95+ & '보고 싶다')")
    p_hsrc.add_argument("episode_dir")
    p_hsrc.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hsrc.add_argument("--agent-id", default="beat_forensics_agent")
    p_hsrc.set_defaults(func=_cmd_harness_jev_source)

    p_hhook = h_sub.add_parser("jev-hook", help="Gate 1A: Hook Team 4-Scorer 5+ candidate duel (95+ & '보고 싶다')")
    p_hhook.add_argument("episode_dir")
    p_hhook.add_argument("--candidates", default=None, help="Path to JSON array of competing hook candidates")
    p_hhook.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hhook.add_argument("--no-apply", action="store_true", help="Do not apply winning hook to episode.json")
    p_hhook.add_argument("--agent-id", default="hook_lab_agent")
    p_hhook.set_defaults(func=_cmd_harness_jev_hook)

    p_hscr = h_sub.add_parser("jev-score", help="Gate 1B: Comedy Script 6-Scorer + H2H (95+ & '보고 싶다')")
    p_hscr.add_argument("episode_dir")
    p_hscr.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hscr.add_argument("--agent-id", default="comedy_script_agent")
    p_hscr.set_defaults(func=_cmd_harness_jev_score)

    p_hvc = h_sub.add_parser("jev-voice", help="Gate 1C: VoxCPM2 Voice Delivery 4-Scorer (95+ & '보고 싶다')")
    p_hvc.add_argument("episode_dir")
    p_hvc.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hvc.add_argument("--agent-id", default="voxcpm2_voice_agent")
    p_hvc.set_defaults(func=_cmd_harness_jev_voice)

    p_hvid = h_sub.add_parser("jev-video", help="Gate 2: Multimodal Video 5-Scorer on qa_frames.png (95+ & '보고 싶다')")
    p_hvid.add_argument("episode_dir")
    p_hvid.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hvid.set_defaults(func=_cmd_harness_jev_video)

    p_hall = h_sub.add_parser("jev-all", help="Run ALL 5 Jev Stages (23 Scorers) & emit holistic '보고 싶다 / 보기 싫다' verdict")
    p_hall.add_argument("episode_dir")
    p_hall.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hall.add_argument("--apply-hook", action="store_true", help="Apply Gate 1A winning hook to episode.json")
    p_hall.set_defaults(func=_cmd_harness_jev_all)

    p_hjp = h_sub.add_parser(
        "jp-qa",
        help="Dedicated 3-Surface Native Japanese Proofreader (Script + Whisper ASR Narration + Screen Pixels -> Korean Report)",
    )
    p_hjp.add_argument("episode_dir")
    p_hjp.add_argument("--offline-eval", action="store_true", help="Run explicit dry-run heuristic evaluator")
    p_hjp.add_argument("--no-asr", action="store_true", help="Skip Whisper Japanese audio ASR transcription")
    p_hjp.add_argument("--asr-model", default="faster-whisper/medium", help="Whisper ASR model (`faster-whisper/medium` or HF model ID)")
    p_hjp.set_defaults(func=_cmd_harness_jp_qa)

    p_hqa = h_sub.add_parser("watch-qa", help="Record independent 08_independent_qa watch-and-listen signoff")
    p_hqa.add_argument("episode_dir")
    p_hqa.add_argument("--agent-id", required=True, help="Independent QA agent ID distinct from script/render agents")
    p_hqa.add_argument("--notes", default="")
    p_hqa.set_defaults(func=_cmd_harness_watch_qa)

    p_hcoun = h_sub.add_parser("council", help="Audit all 9 divisions, 3 Jev gates, YPP gate, QA integrity, and 5 councils")
    p_hcoun.add_argument("episode_dir")
    p_hcoun.add_argument("--strict-jev", action="store_true", help="Require live TypeSafe Jev (reject heuristic_dry_run)")
    p_hcoun.add_argument(
        "--require-real-voice",
        action="store_true",
        help="Require real VoxCPM2 / pre_recorded voice narration (block dry_run placeholder audio)",
    )
    p_hcoun.set_defaults(func=_cmd_harness_council)

    p_hpub = h_sub.add_parser("publish-drive", help="Upload final Short & audit package to Google Drive")
    p_hpub.add_argument("episode_dir")
    p_hpub.add_argument("--folder-id", default=None)
    p_hpub.add_argument("--dry-run", action="store_true")
    p_hpub.set_defaults(func=_cmd_harness_publish_drive)

    p_hdemo = h_sub.add_parser("full-demo", help="Run full 9-division / 5-council studio harness demo end-to-end")
    p_hdemo.add_argument("--offline-eval", action="store_true", default=True)
    p_hdemo.set_defaults(func=_cmd_harness_full_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        return 130
    except Exception as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
