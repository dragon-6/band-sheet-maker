"""드럼 트랙(또는 원곡) 하나를 받아 악보용 JSON을 만든다."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from .adtof_np import ADTOF, transcribe, SR
from .beats import analyze
from .refine import refine

VERSION = 1
_MODEL = None


def load_audio(path, sr: int = SR) -> np.ndarray:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg가 설치되어 있지 않아요.")
    raw = subprocess.run([ff, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def run(audio_path, out_path=None, on_progress=None, source="drums") -> dict:
    global _MODEL
    t0 = time.time()
    say = on_progress or (lambda p, m: None)
    say(0.0, "드럼 소리 읽는 중")
    audio = load_audio(audio_path)
    if _MODEL is None:
        _MODEL = ADTOF()
    hits, act = transcribe(audio, _MODEL, progress=lambda p: say(0.05 + 0.75 * p, "드럼 소리 알아듣는 중"))
    say(0.82, "심벌·탐 나누는 중")
    events = refine(hits, act, audio, source)
    say(0.92, "박자와 마디 맞추는 중")
    bt = analyze(act)
    out = {
        "version": VERSION,
        "source": source,
        "duration": round(len(audio) / SR, 3),
        "bpm": round(bt["bpm"], 1),
        "meter": bt["meter"],
        "downbeat": int(bt["downbeat"]),
        "beats": [round(float(b), 4) for b in bt["beats"]],
        "events": [{"t": round(e["t"], 4), "i": e["inst"], "v": round(e["vel"], 3)} for e in events],
        "seconds": round(time.time() - t0, 1),
    }
    if out_path:
        tmp = Path(out_path).with_suffix(".tmp")
        tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
        tmp.replace(out_path)
    say(1.0, "완료")
    return out


if __name__ == "__main__":
    import sys
    r = run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, lambda p, m: print(f"{p:5.0%} {m}"))
    from collections import Counter
    print(r["bpm"], "BPM,", len(r["beats"]), "beats,", Counter(e["i"] for e in r["events"]), f'{r["seconds"]}s')
