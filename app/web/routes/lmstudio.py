"""The local model's start / stop button (sidebar and analysis page): LM Studio's server and model, via `lms`."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.services import lmstudio_control

router = APIRouter()


@router.get("/api/lmstudio/status")
def lmstudio_status():
    return JSONResponse(lmstudio_control.status(get_settings()))


@router.post("/api/lmstudio/start")
def lmstudio_start():
    """Starts LM Studio's server and loads the model (only what is missing), in the background."""
    return JSONResponse(lmstudio_control.start(get_settings()))


@router.post("/api/lmstudio/stop")
def lmstudio_stop():
    """Unloads the models (frees the GPU memory)."""
    return JSONResponse(lmstudio_control.stop(get_settings()))
