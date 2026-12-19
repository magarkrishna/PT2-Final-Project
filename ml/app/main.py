from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import analyzer


class AudioFeatures(BaseModel):
    transcript: str
    wpm: Optional[float] = None
    filler_count: int
    filler_rate: float
    pause_count_per_min: float
    mean_pause_sec: float
    max_pause_sec: float
    speech_ratio: float
    pitch_std: float
    energy_std: float
    vocal_confidence: float


class Subscores(BaseModel):
    pace: float
    clarity: float
    energy: float


class ExplanationItem(BaseModel):
    factor: str
    value: str
    score: float
    impact: Literal["positive", "neutral", "negative"]
    text: str


class Scores(BaseModel):
    overall: float
    subscores: Subscores
    explanation: list[ExplanationItem]
    tips: list[str]
    model_version: str


class AnalyzeResponse(BaseModel):
    duration: float
    audio: AudioFeatures
    scores: Scores


@asynccontextmanager
async def lifespan(app: FastAPI):
    analyzer.init_whisper_model()
    analyzer.init_emotion_model()
    yield


app = FastAPI(title="SpeakerScore ML Service", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Missing or empty file."})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(file: UploadFile = File(...)):
    file.file.seek(0)
    data = file.file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Missing or empty file.")
    try:
        result = analyzer.analyze_upload(data, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return AnalyzeResponse(**result)
