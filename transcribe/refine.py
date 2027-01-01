"""ADTOF 5종 결과를 더 잘게 나누기.

- 하이햇 → 닫힘 / 열림 / 페달
- 심벌   → 크래시 / 라이드
- 탐     → 하이 / 미드 / 플로어 (곡 안에서 음높이로 묶기)

하이햇·심벌 분류기는 MDB Drums(23곡)로 학습한 작은 그레이디언트 부스팅 트리이고,
weights/refine_models.json 에 숫자로 들어 있습니다 (sklearn 없이 NumPy로 계산).
"""
from __future__ import annotations

import json
import os
import numpy as np

from .adtof_np import pick_peaks, THRESHOLDS

R = 44100 / 256          # 밴드 에너지 프레임 속도 (5.8ms)
EDGES = [0, 150, 400, 2000, 5000, 9000, 16000, 22050]
TOM_THRESHOLD = 0.45     # ADTOF 기본 0.32는 탐을 너무 많이 잡아서 올림
_MODELS = os.path.join(os.path.dirname(__file__), "weights", "refine_models.json")


# ---------------------------------------------------------------- 특징
def band_energies(audio: np.ndarray, hop: int = 256, n: int = 1024) -> np.ndarray:
    x = np.pad(audio.astype(np.float32), (n // 2, n // 2))
    m = 1 + (len(x) - n) // hop
    win = np.hanning(n).astype(np.float32)
    f = np.fft.rfftfreq(n, 1 / 44100)
    masks = [(f >= EDGES[b]) & (f < EDGES[b + 1]) for b in range(len(EDGES) - 1)]
    out = np.empty((m, len(masks)), np.float32)
    for s in range(0, m, 4096):
        e = min(m, s + 4096)
        idx = np.arange(s, e)[:, None] * hop + np.arange(n)[None, :]
        P = np.abs(np.fft.rfft(x[idx] * win, axis=1)) ** 2
        for b, mk in enumerate(masks):
            out[s:e, b] = P[:, mk].sum(1)
    return np.log10(out + 1e-9)


def _base(B, t, nxt):
    f = int(round(t * R))
    end = int(nxt * R) - 2 if nxt is not None else len(B)

    def win(a, b):
        a = f + a
        b = min(f + b, end, len(B))
        if b - a < 3:
            b = min(a + 3, len(B))
        return B[a:b].mean(0) if b > a else B[min(a, len(B) - 1)]

    a0 = B[max(0, f - 1):f + 5].max(0)
    s1, s2 = win(12, 30), win(35, 90)
    room = (end - f) / R
    return np.r_[a0[3:7] - a0[6], s1[3:7] - a0[3:7], s2[3:7] - a0[3:7], min(room, 1.0), a0[0] - a0[5], a0[5]]


def _next_after(allev, t):
    later = allev[allev > t + 0.03]
    return later[0] if len(later) else None


def _iois(group, t):
    others = group[np.abs(group - t) > 0.03]
    prev = t - others[others < t].max() if (others < t).any() else 2
    nx = others[others > t].min() - t if (others > t).any() else 2
    return others, np.log(min(prev, 2) + .01), np.log(min(nx, 2) + .01)


def hh_features(act, B, t, hh, allev):
    fk = int(round(t * 100))
    w = act[max(0, fk - 3):fk + 4]
    _, lp, ln = _iois(hh, t)
    return np.r_[_base(B, t, _next_after(allev, t)), w[:, 3].max(), w[:, 4].max(), w[:, 1].max(), w[:, 0].max(), lp, ln]


def cy_features(act, B, t, cy, allev):
    f = int(round(t * R))
    a0 = B[max(0, f - 1):f + 5].max(0)
    s3 = B[f + 90:f + 170].mean(0) if f + 170 < len(B) else B[f + 35:f + 90].mean(0)
    others, lp, ln = _iois(cy, t)
    near, near2 = np.sum(np.abs(others - t) < 0.8), np.sum(np.abs(others - t) < 2.0)
    fk = int(round(t * 100))
    w = act[max(0, fk - 3):fk + 4]
    return np.r_[_base(B, t, _next_after(allev, t)), s3[3:7] - a0[3:7], near, near2, lp, ln,
                 w[:, 0].max(), w[:, 4].max(), w[:, 3].max()]


# ---------------------------------------------------------------- 트리 모델 (sklearn GradientBoosting을 숫자로 옮긴 것)
class TreeModel:
    def __init__(self, d):
        self.init = np.array(d["init"], np.float64)
        self.lr = d["lr"]
        self.classes = d["classes"]
        self.trees = [[{k: np.array(v) for k, v in tr.items()} for tr in col] for col in d["trees"]]

    @staticmethod
    def _tree(tr, X):
        node = np.zeros(len(X), int)
        for _ in range(64):
            leaf = tr["left"][node] == -1
            if leaf.all():
                break
            f = tr["feature"][node]
            go_left = X[np.arange(len(X)), np.maximum(f, 0)] <= tr["threshold"][node]
            nxt = np.where(go_left, tr["left"][node], tr["right"][node])
            node = np.where(leaf, node, nxt)
        return tr["value"][node]

    def raw(self, X):
        X = np.atleast_2d(X)
        out = np.tile(self.init, (len(X), 1))
        for col in self.trees:                       # col = 한 단계의 트리들(클래스별)
            for k, tr in enumerate(col):
                out[:, k] += self.lr * self._tree(tr, X)
        return out

    def proba(self, X):
        r = self.raw(X)
        if r.shape[1] == 1:
            p = 1 / (1 + np.exp(-r[:, 0]))
            return np.c_[1 - p, p]
        e = np.exp(r - r.max(1, keepdims=True))
        return e / e.sum(1, keepdims=True)


_M = None


def models():
    global _M
    if _M is None:
        d = json.load(open(_MODELS))
        _M = {k: TreeModel(v) for k, v in d.items()}
    return _M


# ---------------------------------------------------------------- 탐 음높이
def tom_pitch(audio, t):
    s = int((t + 0.012) * 44100)
    seg = audio[s:s + 4096]
    if len(seg) < 4096:
        seg = np.pad(seg, (0, 4096 - len(seg)))
    P = np.abs(np.fft.rfft(seg * np.hanning(4096), 8192))
    f = np.fft.rfftfreq(8192, 1 / 44100)
    m = (f > 55) & (f < 450)
    return float(f[np.argmax(P * m)])


def split_toms(pitches):
    """음높이 목록 → 'high'/'mid'/'floor' 목록. 곡 안에서 비슷한 음끼리 묶는다."""
    if not len(pitches):
        return []
    lp = 12 * np.log2(np.array(pitches) / 440.0)
    order = np.sort(np.unique(np.round(lp, 1)))
    # 2.5반음 넘게 벌어진 곳에서 끊어 묶기 (최대 3묶음)
    gaps = np.diff(order)
    cut = np.sort(np.argsort(gaps)[::-1][:2]) if len(gaps) else []
    cut = [c for c in cut if gaps[c] > 2.5]
    bounds = [order[c] + gaps[c] / 2 for c in cut]
    grp = np.searchsorted(bounds, lp)                 # 0 = 가장 낮은 묶음
    k = len(bounds) + 1
    if k == 3:
        names = ["floor", "mid", "high"]
    elif k == 2:
        names = ["floor", "high"] if np.median(lp[grp == 0]) < 12 * np.log2(110 / 440) else ["mid", "high"]
    else:
        hz = float(np.median(pitches))
        names = ["floor" if hz < 100 else "mid" if hz < 140 else "high"]
    return [names[g] for g in grp]


# ---------------------------------------------------------------- 전체
def refine(hits: dict, act: np.ndarray, audio: np.ndarray) -> list[dict]:
    """→ [{t, inst, vel}] inst: kick snare tom_high tom_mid tom_floor hh_closed hh_open hh_pedal crash ride"""
    B = band_energies(audio)
    M = models()
    tom = pick_peaks(act[:, 2], TOM_THRESHOLD)
    # 킥·스네어가 훨씬 강한 자리의 탐은 잘못 잡은 것으로 보고 버리기
    keep = []
    for t in tom:
        f = int(round(t * 100))
        w = act[max(0, f - 3):f + 4]
        if w[:, 2].max() >= 0.8 * max(w[:, 0].max(), w[:, 1].max()):
            keep.append(t)
    tom = np.array(keep)
    hh, cy, sn = hits["hihat"], hits["cymbal"], hits["snare"]
    allev = np.sort(np.r_[hh, cy, sn])
    ev = []

    def vel(cls_i, t):
        f = int(round(t * 100))
        return float(act[max(0, f - 2):f + 3, cls_i].max())

    for t in hits["kick"]:
        ev.append({"t": float(t), "inst": "kick", "vel": vel(0, t)})
    for t in sn:
        ev.append({"t": float(t), "inst": "snare", "vel": vel(1, t)})
    if len(hh):
        X = np.array([hh_features(act, B, t, hh, allev) for t in hh])
        cls = M["hihat"].proba(X).argmax(1)
        for t, c in zip(hh, cls):
            ev.append({"t": float(t), "inst": ["hh_closed", "hh_open", "hh_pedal"][c], "vel": vel(3, t)})
    if len(cy):
        X = np.array([cy_features(act, B, t, cy, allev) for t in cy])
        p = M["cymbal"].proba(X)[:, 1]
        for t, pc in zip(cy, p):
            ev.append({"t": float(t), "inst": "crash" if pc >= 0.7 else "ride", "vel": vel(4, t)})
    if len(tom):
        names = split_toms([tom_pitch(audio, t) for t in tom])
        for t, nm in zip(tom, names):
            ev.append({"t": float(t), "inst": "tom_" + nm, "vel": vel(2, t)})
    ev.sort(key=lambda e: e["t"])
    return ev
