import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

STEMS = ["drums", "bass", "vocals", "guitar", "piano", "other"]


def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg가 설치되어 있지 않아요. README의 설치 방법을 확인해주세요.")
    return path


def to_mp3(src, dst):
    subprocess.run([find_ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-vn",
                    "-ac", "2", "-b:a", "192k", str(dst)], check=True)


def mix_without(files, dst):
    """여러 파트 mp3를 소리 크기 그대로 더해서 하나로 (드럼 뺀 반주)."""
    ff = find_ffmpeg()
    cmd = [ff, "-y", "-loglevel", "error"]
    for f in files:
        cmd += ["-i", str(f)]
    cmd += ["-filter_complex", f"amix=inputs={len(files)}:normalize=0:duration=longest",
            "-ac", "2", "-b:a", "192k", str(dst)]
    subprocess.run(cmd, check=True)


class DemucsSeparator:
    name = "demucs"

    def __init__(self, model="htdemucs_6s", device="cpu"):
        self.model = model
        self.device = device

    def separate(self, input_path, out_dir, on_progress):
        find_ffmpeg()
        work = Path(out_dir) / "_demucs"
        cmd = [sys.executable, "-m", "demucs", "-n", self.model, "-d", self.device,
               "--mp3", "--mp3-bitrate", "192", "-o", str(work),
               "--filename", "{stem}.{ext}", str(input_path)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        buf = b""
        log = []
        separating = False
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            if ch in (b"\r", b"\n"):
                line = buf.decode("utf-8", "ignore")
                buf = b""
                if line.strip():
                    log.append(line)
                if "Separating track" in line:
                    separating = True
                m = re.search(r"(\d+)%\|", line)
                if m and separating:
                    on_progress(int(m.group(1)) / 100, "악기 분리 중")
                elif m or "Downloading" in line:
                    on_progress(0, "AI 모델 내려받는 중 (처음 한 번만)")
            else:
                buf += ch
        proc.wait()
        if proc.returncode != 0:
            tail = "\n".join(log[-8:])
            raise RuntimeError("Demucs 실행 실패:\n" + tail)
        made = {}
        for stem in STEMS:
            f = work / self.model / f"{stem}.mp3"
            if f.exists():
                target = Path(out_dir) / f"{stem}.mp3"
                shutil.move(str(f), target)
                made[stem] = target.name
        shutil.rmtree(work, ignore_errors=True)
        if not made:
            raise RuntimeError("분리된 파일을 찾지 못했어요.")
        return made


class TestSeparator:
    name = "test"

    def separate(self, input_path, out_dir, on_progress):
        ff = find_ffmpeg()
        filters = {
            "drums": "highpass=f=5000,volume=2",
            "bass": "lowpass=f=150",
            "vocals": "bandpass=f=1000:width_type=o:w=1",
            "guitar": "bandpass=f=600:width_type=o:w=1",
            "piano": "bandpass=f=400:width_type=o:w=1",
            "other": "bandpass=f=2500:width_type=o:w=1",
        }
        made = {}
        for i, stem in enumerate(STEMS):
            on_progress(i / len(STEMS), "테스트용 분리 중")
            time.sleep(0.3)
            target = Path(out_dir) / f"{stem}.mp3"
            subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(input_path), "-vn",
                            "-af", filters[stem], "-ac", "2", "-b:a", "192k", str(target)], check=True)
            made[stem] = target.name
        return made


def get_separator():
    kind = os.environ.get("SEPARATOR", "demucs")
    if kind == "test":
        return TestSeparator()
    return DemucsSeparator(model=os.environ.get("DEMUCS_MODEL", "htdemucs_6s"),
                           device=os.environ.get("DEMUCS_DEVICE", "cpu"))
