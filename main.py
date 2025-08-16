#!/usr/bin/env python3
import os, uuid
from typing import Optional, Dict, Any
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()
LUMA_API_KEY = os.getenv("LUMA_API_KEY","").strip()
DEMO_MODE = os.getenv("DEMO_MODE","false").lower() in ("1","true","yes")
DEFAULT_MODEL = os.getenv("LUMA_MODEL","ray-2")
DEFAULT_RESOLUTION = os.getenv("DEFAULT_RESOLUTION","720p")
DEFAULT_DURATION = os.getenv("DEFAULT_DURATION","5s")
ALLOWED_DURATIONS = {"5s","6s","7s","8s","9s","10s"}
ALLOWED_RESOLUTIONS = {"540p","720p","1080p","4k"}

JOBS: Dict[str, Dict[str, Any]] = {}

app = FastAPI(title="Peppo AI Video Generator", version="1.0.0")

# CORS (keep open for demo; lock down in prod)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------- Models ----------------------
class StartRequest(BaseModel):
    prompt: str
    duration: Optional[str] = None
    resolution: Optional[str] = None
    model: Optional[str] = None
    enhance_prompt: Optional[bool] = True

class StatusResponse(BaseModel):
    id: str
    status: str
    video_url: Optional[str] = None
    error: Optional[str] = None

# ---------------------- Config ----------------------
LUMA_API_BASE = "https://api.lumalabs.ai/dream-machine/v1"
PROMPT_SUFFIX = (
    " | cinematic, detailed, smooth camera motion, natural lighting, filmic tone, "
    "professional composition, high fidelity, coherent physics, trending on artstation"
)

def _enhance_prompt(p: str) -> str:
    p = p.strip()
    return f"{p}, {PROMPT_SUFFIX}" if p else p

# ---------------------- API ----------------------
@app.get("/api/health")
async def health():
    return {"ok": True, "demo_mode": DEMO_MODE}

@app.post("/api/start", response_model=StatusResponse)
async def start(req: StartRequest):
    if not req.prompt or not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt is required.")

    duration = (req.duration or DEFAULT_DURATION).lower()
    if duration not in ALLOWED_DURATIONS:
        duration = DEFAULT_DURATION

    resolution = (req.resolution or DEFAULT_RESOLUTION).lower()
    if resolution not in ALLOWED_RESOLUTIONS:
        resolution = DEFAULT_RESOLUTION

    model = (req.model or DEFAULT_MODEL)

    job_id = str(uuid.uuid4())
    JOBS[job_id] = {"status": "queued", "video_url": None, "error": None}

    # Demo fast-path: return placeholder video
    if DEMO_MODE:
        url = "https://samplelib.com/lib/preview/mp4/sample-5s.mp4"
        JOBS[job_id].update({"status": "completed", "video_url": url})
        return StatusResponse(id=job_id, status="completed", video_url=url)

    if not LUMA_API_KEY:
        JOBS[job_id].update({"status": "failed", "error": "Server missing LUMA_API_KEY."})
        raise HTTPException(status_code=500, detail="Server not configured. Missing LUMA_API_KEY.")

    prompt = _enhance_prompt(req.prompt) if (req.enhance_prompt is None or req.enhance_prompt) else req.prompt.strip()
    payload = {"prompt": prompt, "model": model, "resolution": resolution, "duration": duration}
    headers = {"Authorization": f"Bearer {LUMA_API_KEY}", "Accept":"application/json","Content-Type":"application/json"}

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            r = await client.post(f"{LUMA_API_BASE}/generations", json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
            gen_id = data.get("id")
            if not gen_id:
                JOBS[job_id].update({"status": "failed", "error": "No generation id returned."})
                raise HTTPException(status_code=502, detail="Upstream error: missing generation id.")
            JOBS[job_id].update({"status": "queued", "luma_gen_id": gen_id})
            return StatusResponse(id=job_id, status="queued")
    except httpx.HTTPStatusError as e:
        detail = f"Luma API error: {e.response.status_code} {e.response.text}"
        JOBS[job_id].update({"status": "failed", "error": detail})
        raise HTTPException(status_code=502, detail=detail)
    except Exception as e:
        JOBS[job_id].update({"status": "failed", "error": str(e)})
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/status/{job_id}", response_model=StatusResponse)
async def status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if DEMO_MODE or job.get("status") in ("completed", "failed"):
        return StatusResponse(id=job_id, status=job["status"], video_url=job.get("video_url"), error=job.get("error"))

    gen_id = job.get("luma_gen_id")
    if not gen_id:
        raise HTTPException(status_code=404, detail="No upstream generation id for this job.")

    headers = {"Authorization": f"Bearer {LUMA_API_KEY}", "Accept":"application/json"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            r = await client.get(f"{LUMA_API_BASE}/generations/{gen_id}", headers=headers)
            r.raise_for_status()
            data = r.json()
            state = data.get("state")
            assets = data.get("assets") or {}
            url = assets.get("video")

            if state in ("completed", "succeeded"):
                job.update({"status": "completed", "video_url": url})
            elif state in ("failed", "error", "canceled"):
                job.update({"status": "failed", "error": data.get("failure_reason", "Unknown error")})
            else:
                job.update({"status": state or "processing"})

            return StatusResponse(id=job_id, status=job["status"], video_url=job.get("video_url"), error=job.get("error"))
    except httpx.HTTPStatusError as e:
        detail = f"Luma API error: {e.response.status_code} {e.response.text}"
        job.update({"status":"failed","error":detail})
        raise HTTPException(status_code=502, detail=detail)
    except Exception as e:
        job.update({"status":"failed","error":str(e)})
        raise HTTPException(status_code=500, detail=str(e))

# ---------------------- Static UI (MOUNT LAST) ----------------------
# Mount static at the VERY END so API routes take precedence and avoid 405 on /api/*
static_path = os.path.join(os.path.dirname(__file__), "frontend")
if os.path.isdir(static_path):
    app.mount("/", StaticFiles(directory=static_path, html=True), name="static")
