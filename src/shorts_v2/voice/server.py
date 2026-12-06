"""Ready-to-run FastAPI microservice exposing OpenBMB/VoxCPM2 voice cloning over HTTP."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Response, UploadFile

from shorts_v2.config import AppConfig, load_config
from shorts_v2.models import VoiceProfile
from shorts_v2.voice.engine import build_voxcpm2_generate_kwargs
from shorts_v2.voice.postprocess import write_float_wav


def create_voxcpm2_app(
    cfg: AppConfig | None = None,
    synthesizer: Any | None = None,
) -> FastAPI:
    """Build a FastAPI app serving `/health` and `/v1/clone` backed by openbmb/VoxCPM2."""
    app_cfg = cfg or load_config()
    api_token = app_cfg.voice.api_token or os.getenv("VOXCPM2_API_TOKEN", "")
    state: dict[str, Any] = {"model": synthesizer}

    app = FastAPI(
        title="Shorts-V2 VoxCPM2 Voice Cloning Server",
        version="0.1.0",
    )

    def _verify_auth(authorization: str | None = Header(default=None)) -> None:
        if not api_token:
            return
        if authorization != f"Bearer {api_token}":
            raise HTTPException(status_code=401, detail="Invalid or missing Bearer token")

    def _get_model() -> Any:
        if state["model"] is not None:
            return state["model"]
        try:
            from voxcpm import VoxCPM  # type: ignore[import-not-found]
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="Package `voxcpm` is not installed on this server. Run `pip install voxcpm soundfile`.",
            ) from exc

        state["model"] = VoxCPM.from_pretrained(
            hf_model_id=app_cfg.voice.model_id,
            load_denoiser=app_cfg.voice.denoise,
            device=app_cfg.voice.device,
            optimize=app_cfg.voice.optimize,
        )
        return state["model"]

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "model_id": app_cfg.voice.model_id,
            "device": app_cfg.voice.device,
            "loaded": state["model"] is not None,
        }

    @app.post("/v1/clone", dependencies=[Depends(_verify_auth)])
    async def clone_voice(
        text: str = Form(...),
        reference_audio: UploadFile = File(...),
        cloning_mode: str = Form("reference_style"),
        style_instruction: str = Form(""),
        prompt_text: str = Form(""),
        cfg_value: float = Form(2.0),
        inference_timesteps: int = Form(10),
        denoise: bool = Form(True),
    ) -> Response:
        if cloning_mode not in ("reference_style", "hifi_combined"):
            raise HTTPException(status_code=400, detail="Invalid cloning_mode")

        model = _get_model()
        with tempfile.TemporaryDirectory(prefix="voxcpm2_req_") as tmp_str:
            tmp_dir = Path(tmp_str)
            ref_path = tmp_dir / "ref.wav"
            out_path = tmp_dir / "out.wav"
            ref_path.write_bytes(await reference_audio.read())

            profile = VoiceProfile(
                name="request",
                reference_wav_path=str(ref_path),
                cloning_mode=cloning_mode,  # type: ignore[arg-type]
                prompt_wav_path=str(ref_path) if cloning_mode == "hifi_combined" else None,
                prompt_text=prompt_text.strip() or None,
                sample_rate=app_cfg.voice.sample_rate,
            )
            try:
                gen_kwargs = build_voxcpm2_generate_kwargs(
                    text=text,
                    profile=profile,
                    style_instruction=style_instruction,
                    cfg_value=cfg_value,
                    inference_timesteps=inference_timesteps,
                    denoise=denoise,
                    retry_badcase=app_cfg.voice.retry_badcase,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            wav = model.generate(**gen_kwargs)
            sr = int(
                getattr(getattr(model, "tts_model", None), "sample_rate", app_cfg.voice.sample_rate)
            )
            write_float_wav(out_path, wav, sr)
            return Response(content=out_path.read_bytes(), media_type="audio/wav")

    return app
