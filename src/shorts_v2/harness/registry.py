"""Registry of the 9 standalone divisions, 20 craft cells, and 5 cross-team councils for Shorts-V2."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DivisionSpec:
    id: str
    order: int
    korean_name: str
    mission: str
    craft_cells: tuple[str, ...]
    required_artifacts: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    requires_distinct_agent_from: tuple[str, ...] = ()


@dataclass(frozen=True)
class CouncilSpec:
    id: str
    order: int
    korean_name: str
    charter: str
    member_divisions: tuple[str, ...]
    required_gates: tuple[str, ...]


DIVISIONS: tuple[DivisionSpec, ...] = (
    DivisionSpec(
        id="01_sourcing_radar",
        order=1,
        korean_name="해외 바이럴 소싱본부",
        mission="Reddit 유머 서브레딧에서 바이럴 속도·반전 잠재력이 높은 클립을 발굴하고 에이전시/NSFW 리스크를 사전 차단한다.",
        craft_cells=("reddit_velocity_scout", "agency_rights_firewall"),
        required_artifacts=("candidate.json", "source.mp4"),
    ),
    DivisionSpec(
        id="02_beat_forensics",
        order=2,
        korean_name="클립 비트·반전 해부본부",
        mission="원본 클립의 키프레임과 반전 타이밍, 외국어 자막/워터마크 좌표를 프레임 단위로 해부한다.",
        craft_cells=("keyframe_beat_mapper", "foreign_text_blur_scout"),
        required_artifacts=("keyframes",),
        depends_on=("01_sourcing_radar",),
    ),
    DivisionSpec(
        id="03_hook_lab",
        order=3,
        korean_name="0.5초 후킹·배너랩",
        mission="상단 2줄 배너와 첫 3초 오프닝 훅 후보 5개 이상을 경쟁시켜 Gate 1A(95+ & '보고 싶다')를 통과시킨다.",
        craft_cells=("banner_copy_duel", "opening_3sec_hook_lab"),
        required_artifacts=("harness/hooks_candidates.json", "jev_audit/hook_gate_latest.json"),
        depends_on=("02_beat_forensics",),
    ),
    DivisionSpec(
        id="04_comedy_script",
        order=4,
        korean_name="한국식 드립·해설 대본본부",
        mission="단순 번역을 배제하고 속마음 드립·반전 해설·시각 연출 비트를 설계해 Gate 1B(95+ & '보고 싶다')를 통과시킨다.",
        craft_cells=("korean_drip_writer", "inner_thought_colorist", "ypp_transform_architect"),
        required_artifacts=("episode.json", "jev_audit/script_gate_latest.json"),
        depends_on=("03_hook_lab",),
    ),
    DivisionSpec(
        id="05_ypp_compliance",
        order=5,
        korean_name="YPP 독창성·저작권 감사본부",
        mission="재사용 콘텐츠 정책(해설 밀도·시각 변형·오디오 덕킹·출처 표기·에이전시 차단)을 정량 검수한다.",
        craft_cells=("ypp_reused_content_auditor", "attribution_credit_checker"),
        required_artifacts=("ypp_report.json", "ypp_report.md"),
        depends_on=("04_comedy_script",),
    ),
    DivisionSpec(
        id="06_voxcpm2_voice",
        order=6,
        korean_name="VoxCPM2 보이스 클로닝본부",
        mission="openbmb/VoxCPM2(48kHz)로 본인 음성을 복제하고 비트별 감정 톤과 -14 LUFS 방송 규격 마스터링을 완수한다.",
        craft_cells=("voxcpm2_style_director", "shorts_lufs_mastering"),
        required_artifacts=("voice_manifest.json",),
        depends_on=("05_ypp_compliance",),
    ),
    DivisionSpec(
        id="07_visual_direction",
        order=7,
        korean_name="@해치웠나 시각연출·합성본부",
        mission="2줄 배너, 컬러 코딩 자막, 프리즈 프레임·줌인·화살표/원형 강조·속마음 말풍선·자체 SFX로 1080x1920 MP4를 합성한다.",
        craft_cells=("pillow_overlay_craft", "freeze_zoom_compositor", "procedural_comedy_sfx"),
        required_artifacts=("render_manifest.json", "subtitles.srt", "qa_frames.png"),
        depends_on=("06_voxcpm2_voice",),
    ),
    DivisionSpec(
        id="08_independent_qa",
        order=8,
        korean_name="독립 시청·멀티모달 QA본부",
        mission="제작팀과 독립된 QA 에이전트가 완성 MP4와 6컷 QA 시트를 직접 시청·검수하고 Gate 2(95+)를 통과시킨다.",
        craft_cells=("watch_and_listen_inspector", "jev_video_parity_lab"),
        required_artifacts=("harness/qa_watch_listen.json", "jev_audit/video_gate_latest.json"),
        depends_on=("07_visual_direction",),
        requires_distinct_agent_from=("04_comedy_script", "07_visual_direction"),
    ),
    DivisionSpec(
        id="09_release_desk",
        order=9,
        korean_name="업로드·배포 패키지본부",
        mission="YouTube Shorts 제목·설명란 크레딧·고정 댓글·원작자 DM 템플릿 패키지를 최종 확정하고 필요 시 Drive로 배포한다.",
        craft_cells=("youtube_packaging_desk", "drive_publish_courier"),
        required_artifacts=("upload_pack.md",),
        depends_on=("08_independent_qa",),
    ),
)

DIVISION_BY_ID: dict[str, DivisionSpec] = {d.id: d for d in DIVISIONS}

COUNCILS: tuple[CouncilSpec, ...] = (
    CouncilSpec(
        id="C1_sourcing_rights_lock",
        order=1,
        korean_name="소싱·저작권·비트 해부 심의",
        charter="에이전시 차단·원본 클립 무결성·키프레임 해부 완료 여부를 잠근다.",
        member_divisions=("01_sourcing_radar", "02_beat_forensics"),
        required_gates=("risk_guard",),
    ),
    CouncilSpec(
        id="C2_hook_banner_lock",
        order=2,
        korean_name="0.5초 후킹·배너 95+ 심의",
        charter="5개 이상 경쟁 훅 중 Gate 1A(Jev 95+ & '보고 싶다') 우승안을 확정한다.",
        member_divisions=("03_hook_lab",),
        required_gates=("gate_1a_hook",),
    ),
    CouncilSpec(
        id="C3_script_ypp_lock",
        order=3,
        korean_name="대본 재미·YPP 독창성 95+ 심의",
        charter="Gate 1B(Jev 95+ & '보고 싶다')와 YPP 변형적 콘텐츠 정량 게이트를 동시 통과시킨다.",
        member_divisions=("04_comedy_script", "05_ypp_compliance"),
        required_gates=("gate_1b_script", "ypp_auditor"),
    ),
    CouncilSpec(
        id="C4_voice_visual_lock",
        order=4,
        korean_name="VoxCPM2 보이스·시각 합성 심의",
        charter="48kHz 클론 내레이션과 1080x1920 최종 MP4 및 SHA-256 해시를 잠근다.",
        member_divisions=("06_voxcpm2_voice", "07_visual_direction"),
        required_gates=("render_integrity",),
    ),
    CouncilSpec(
        id="C5_watch_listen_ship",
        order=5,
        korean_name="독립 QA·멀티모달 95+ 출하 심의",
        charter="독립 QA agent_id, 단조 증가 타임스탬프, 라이브 final_mp4_sha256, Gate 2(95+)를 검증해 출하 승인한다.",
        member_divisions=("08_independent_qa", "09_release_desk"),
        required_gates=("gate_2_video", "independent_qa_integrity"),
    ),
)

COUNCIL_BY_ID: dict[str, CouncilSpec] = {c.id: c for c in COUNCILS}
