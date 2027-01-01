import json
import os
import queue
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from separator import STEMS, get_separator, to_mp3, mix_without

ROOT = Path(__file__).parent
JOBS = ROOT / "jobs"
JOBS.mkdir(exist_ok=True)

app = FastAPI()
work_queue = queue.Queue()
lock = threading.Lock()


def job_dir(job_id):
    d = (JOBS / job_id).resolve()
    if d.parent != JOBS.resolve() or not d.exists():
        raise HTTPException(404, "작업을 찾을 수 없어요")
    return d


def read_info(d):
    with open(d / "info.json", encoding="utf-8") as f:
        return json.load(f)


def write_info(d, info):
    with lock:
        tmp = d / "info.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False)
        os.replace(tmp, d / "info.json")


def transcribe_drums(d, info, on_progress, base=0.0, span=1.0):
    """드럼 트랙으로 드럼 악보 데이터(drums.json) 만들기. 드럼 트랙이 없으면 원곡으로."""
    from transcribe.pipeline import run
    src = d / "drums.mp3"
    source = "drums"
    if not src.exists():
        src, source = d / "original.mp3", "mix"
    info["drums"] = "running"
    run(src, d / "drums.json", lambda p, m: on_progress(base + span * p, m), source=source)
    info["drums"] = "done"


def worker():
    sep = get_separator()
    while True:
        job_id, task = work_queue.get()
        d = JOBS / job_id
        info = read_info(d)
        info["status"] = "running"
        info["message"] = "준비 중"
        write_info(d, info)

        def on_progress(p, msg):
            info["progress"] = round(p, 3)
            info["message"] = msg
            write_info(d, info)

        try:
            if task == "full":
                to_mp3(d / info["input"], d / "original.mp3")
                stems = sep.separate(d / info["input"], d, lambda p, m: on_progress(0.8 * p, m))
                info["stems"] = [s for s in STEMS if s in stems]
                others = [d / f"{s}.mp3" for s in info["stems"] if s != "drums"]
                if others and "drums" in info["stems"]:
                    on_progress(0.8, "드럼 뺀 반주 만드는 중")
                    mix_without(others, d / "nodrums.mp3")
                transcribe_drums(d, info, on_progress, 0.82, 0.18)
            else:                                   # 드럼 악보만 다시 만들기
                transcribe_drums(d, info, on_progress)
            info["status"] = "done"
            info["progress"] = 1
            info["message"] = "완료"
        except Exception as e:
            info["status"] = "error"
            if info.get("drums") == "running":
                info["drums"] = "error"
            info["message"] = str(e)
        info["finished"] = time.time()
        write_info(d, info)


@app.post("/api/jobs")
async def create_job(file: UploadFile = File(...)):
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = JOBS / job_id
    d.mkdir()
    ext = Path(file.filename or "song.mp3").suffix.lower() or ".mp3"
    input_name = "input" + ext
    with open(d / input_name, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    info = {"id": job_id, "name": Path(file.filename or "song").stem, "input": input_name,
            "status": "queued", "progress": 0, "message": "대기 중", "stems": [],
            "created": time.time(), "separator": os.environ.get("SEPARATOR", "demucs")}
    write_info(d, info)
    work_queue.put((job_id, "full"))
    return info


@app.get("/api/jobs")
def list_jobs():
    out = []
    for d in sorted(JOBS.iterdir(), reverse=True):
        if (d / "info.json").exists():
            out.append(read_info(d))
    return out


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    return read_info(job_dir(job_id))


@app.get("/api/jobs/{job_id}/drums.json")
def get_drums(job_id: str):
    f = job_dir(job_id) / "drums.json"
    if not f.exists():
        raise HTTPException(404, "드럼 악보가 아직 없어요")
    return FileResponse(f, media_type="application/json")


@app.post("/api/jobs/{job_id}/drums")
def redo_drums(job_id: str):
    d = job_dir(job_id)
    info = read_info(d)
    if info["status"] in ("queued", "running"):
        raise HTTPException(409, "처리 중이에요")
    if not (d / "original.mp3").exists():
        raise HTTPException(400, "먼저 악기 분리가 끝나야 해요")
    info.update(status="queued", progress=0, message="대기 중", drums="queued")
    write_info(d, info)
    work_queue.put((job_id, "drums"))
    return info


@app.api_route("/api/jobs/{job_id}/audio/{stem}.mp3", methods=["GET", "HEAD"])
def get_audio(job_id: str, stem: str):
    if stem not in ("original", "nodrums") and stem not in STEMS:
        raise HTTPException(404)
    f = job_dir(job_id) / f"{stem}.mp3"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="audio/mpeg")


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    d = job_dir(job_id)
    if read_info(d)["status"] in ("queued", "running"):
        raise HTTPException(409, "처리 중인 작업은 지울 수 없어요")
    for f in d.iterdir():
        f.unlink()
    d.rmdir()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/drums")
def drums_page():
    return FileResponse(ROOT / "web" / "drums.html")


app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")


def resume_unfinished():
    for d in sorted(JOBS.iterdir()):
        if (d / "info.json").exists():
            info = read_info(d)
            if info["status"] in ("queued", "running"):
                task = "full" if not (d / "original.mp3").exists() or not info.get("stems") else "drums"
                info["status"] = "queued"
                info["progress"] = 0
                write_info(d, info)
                work_queue.put((info["id"], task))


if __name__ == "__main__":
    import uvicorn
    resume_unfinished()
    threading.Thread(target=worker, daemon=True).start()
    port = int(os.environ.get("PORT", "8000"))
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
