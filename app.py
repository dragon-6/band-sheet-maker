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

from separator import STEMS, get_separator, to_mp3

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


def worker():
    sep = get_separator()
    while True:
        job_id = work_queue.get()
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
            to_mp3(d / info["input"], d / "original.mp3")
            stems = sep.separate(d / info["input"], d, on_progress)
            info["stems"] = [s for s in STEMS if s in stems]
            info["status"] = "done"
            info["progress"] = 1
            info["message"] = "완료"
        except Exception as e:
            info["status"] = "error"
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
    work_queue.put(job_id)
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


@app.get("/api/jobs/{job_id}/audio/{stem}.mp3")
def get_audio(job_id: str, stem: str):
    if stem != "original" and stem not in STEMS:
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


app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")


def resume_unfinished():
    for d in sorted(JOBS.iterdir()):
        if (d / "info.json").exists():
            info = read_info(d)
            if info["status"] in ("queued", "running"):
                info["status"] = "queued"
                info["progress"] = 0
                write_info(d, info)
                work_queue.put(info["id"])


if __name__ == "__main__":
    import uvicorn
    resume_unfinished()
    threading.Thread(target=worker, daemon=True).start()
    port = int(os.environ.get("PORT", "8000"))
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
