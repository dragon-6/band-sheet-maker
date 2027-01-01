"""ADTOF 5종 결과를 더 잘게 나누기.

- 하이햇 → 닫힘 / 열림 / 페달
- 심벌   → 크래시 / 라이드
- 탐     → 하이 / 미드 / 플로어 (곡 안에서 음높이로 묶기), 킥·스네어를 탐으로 잘못 읽은 것 걸러내기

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
TOM_THRESHOLD = 0.32     # 드럼 트랙일 때 (ADTOF 기본값). 잘못 잡힌 탐은 filter_toms에서 소리로 걸러낸다
TOM_THRESHOLD_MIX = 0.45 # 원곡에서 바로 채보할 때: 다른 악기 소리가 탐으로 잡히기 쉬워서 더 엄격하게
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
def tom_pitch(audio, t, sr=44100):
    """탐 한 번의 음높이(Hz). 바로 전부터 울리던 소리를 빼고(새로 생긴 소리만),
    그중 가장 낮은 뚜렷한 봉우리를 고른다. 배음이 더 커도 기본음을 잡기 위해서."""
    n = 16384
    s = int(t * sr)
    post = audio[s + int(0.01 * sr):s + int(0.11 * sr)]
    pre = audio[max(0, s - int(0.11 * sr)):max(0, s - int(0.01 * sr))]
    f = np.fft.rfftfreq(n, 1 / sr)

    def spec(x):
        if len(x) < 64:
            return np.zeros(len(f))
        return np.abs(np.fft.rfft(x * np.hanning(len(x)), n)) ** 2

    D = np.maximum(spec(post) - spec(pre), 0)
    m = (f >= 50) & (f <= 400)
    fm, d = f[m], np.convolve(D[m], np.ones(5) / 5, mode="same")
    if d.max() <= 0:
        return float(fm[np.argmax(spec(post)[m])])
    pk = [i for i in range(1, len(d) - 1) if d[i] >= d[i - 1] and d[i] >= d[i + 1] and d[i] >= 0.4 * d.max()]
    return float(fm[pk[0]] if pk else fm[np.argmax(d)])


def split_toms(pitches, reliable=None):
    """음높이 목록 → 'high'/'mid'/'floor' 목록.
    곡 안에서 음높이로 1~3묶음을 만든다(묶음끼리 4반음 이상 떨어지고, 묶음마다 충분히 많아야 인정).
    reliable=False인 것(킥과 같이 쳐서 음높이가 킥 소리에 묻힌 것)은 묶음을 정할 때 빼고,
    나중에 가장 낮은 묶음(보통 플로어 탐)에 넣는다."""
    if not len(pitches):
        return []
    allp = np.clip(np.array(pitches, float), 50, 300)
    rel = np.ones(len(allp), bool) if reliable is None else np.array(reliable, bool)
    if rel.sum() < 3:
        rel[:] = True
    lp_all = 12 * np.log2(allp / 440.0)
    lp = lp_all[rel]
    n = len(lp)
    min_size = max(3, int(0.08 * n))
    best = (1, np.zeros(n, int), [float(np.median(lp))])
    for k in (2, 3):
        if n < k * min_size:
            continue
        cen = np.quantile(lp, (np.arange(k) + 0.5) / k)
        for _ in range(30):
            grp = np.argmin(np.abs(lp[:, None] - cen[None, :]), 1)
            new = np.array([np.median(lp[grp == j]) if np.any(grp == j) else cen[j] for j in range(k)])
            if np.allclose(new, cen):
                break
            cen = new
        order = np.argsort(cen)
        cen = cen[order]
        grp = np.argsort(order)[grp]
        sizes = np.bincount(grp, minlength=k)
        if sizes.min() >= min_size and np.diff(cen).min() >= 4.0:
            best = (k, grp, list(cen))
    k, _, cen = best
    cen = np.array(cen)
    grp = np.argmin(np.abs(lp_all[:, None] - cen[None, :]), 1)
    grp[~rel] = 0
    if k == 3:
        names = ["floor", "mid", "high"]
    elif k == 2:
        names = ["floor", "high"] if cen[0] < 12 * np.log2(100 / 440) else ["mid", "high"]
    else:
        hz = 440 * 2 ** (cen[0] / 12)
        names = ["floor" if hz < 100 else "mid" if hz < 140 else "high"]
    return [names[g] for g in grp]


# ---------------------------------------------------------------- 탐 걸러내기
PROFILE_EDGES = 30 * 2 ** (np.arange(0, 27) / 6)          # 30~600Hz, 1/6옥타브


def _profile(audio, t, sr=44100):
    """타격 직후(10~120ms) 낮은 소리 모양: 1/6옥타브 띠별 에너지(log), 가장 큰 띠 = 0."""
    s = int((t + 0.01) * sr)
    x = audio[s:s + int(0.11 * sr)]
    if len(x) < 256:
        return None
    X = np.abs(np.fft.rfft(x * np.hanning(len(x)), 8192)) ** 2
    f = np.fft.rfftfreq(8192, 1 / sr)
    e = PROFILE_EDGES
    b = np.array([X[(f >= e[i]) & (f < e[i + 1])].sum() for i in range(len(e) - 1)])
    b = np.log10(b + 1e-9)
    return b - b.max()


def _corr(x, y):
    x = x - x.mean()
    y = y - y.mean()
    return float((x * y).sum() / (np.sqrt((x * x).sum() * (y * y).sum()) + 1e-9))


def filter_toms(tom, act, audio, kick):
    """탐 후보 중 킥·스네어 소리를 탐으로 잘못 읽은 것을 뺀다.

    - 킥·스네어와 겹치지 않는 탐: 그대로 둔다.
    - 킥과 겹치는 탐: 이 곡의 '킥만 친 소리'와 '탐만 친 소리'를 기준으로 어느 쪽에 더 가까운지로
      정한다(곡마다 킥·탐 소리가 달라서 곡 안에서 비교). 주변에 탐 리듬이 이어지면 조금 더 너그럽게.
    - 스네어와 겹치는 탐: 주변에 탐 리듬이 이어지고 있으면(탐 그루브) 남기고,
      아니면 탐이 스네어만큼 강할 때만 남긴다.
    """
    def acts(t):
        f = int(round(t * 100))
        w = act[max(0, f - 3):f + 4]
        return w[:, 0].max(), w[:, 1].max(), w[:, 2].max()

    info = [(t, *acts(t)) for t in tom]
    clear = np.array([t for t, k, s, tv in info if max(k, s) < 0.3])
    # 이 곡의 기준 소리
    kref = [t for t in kick if acts(t)[2] < 0.15 and acts(t)[1] < 0.3]
    tref = [t for t, k, s, tv in info if k < 0.15 and s < 0.3 and tv >= 0.45]

    def proto(ts):
        if len(ts) < 4:
            return None
        idx = np.linspace(0, len(ts) - 1, min(len(ts), 60)).astype(int)
        ps = [p for p in (_profile(audio, ts[i]) for i in idx) if p is not None]
        return np.mean(ps, 0) if len(ps) >= 4 else None

    Pk, Pt = proto(kref), proto(tref)
    keep = []
    for t, k, s, tv in info:
        if max(k, s) < 0.3:
            keep.append(t)
            continue
        groove = len(clear) and np.sum(np.abs(clear - t) < 2.5) >= 3
        if k >= s:
            p = _profile(audio, t) if Pk is not None and Pt is not None else None
            if p is not None:
                ck, ct = _corr(p, Pk), _corr(p, Pt)
                if ct > ck or (groove and ct > ck - 0.03):   # 탐 리듬 중이면 조금 더 너그럽게
                    keep.append(t)
            elif tv >= 0.8 * k:
                keep.append(t)
        else:
            if groove or tv >= 0.8 * s:
                keep.append(t)
    return np.array(keep)


# ---------------------------------------------------------------- 전체
def refine(hits: dict, act: np.ndarray, audio: np.ndarray, source: str = "drums") -> list[dict]:
    """→ [{t, inst, vel}] inst: kick snare tom_high tom_mid tom_floor hh_closed hh_open hh_pedal crash ride"""
    B = band_energies(audio)
    M = models()
    th = TOM_THRESHOLD if source == "drums" else TOM_THRESHOLD_MIX
    tom = filter_toms(pick_peaks(act[:, 2], th), act, audio, hits["kick"])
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
        pitches = [tom_pitch(audio, t) for t in tom]
        kick_on = [act[max(0, int(round(t * 100)) - 3):int(round(t * 100)) + 4, 0].max() >= 0.3 for t in tom]
        names = split_toms(pitches, [not k for k in kick_on])
        for t, nm in zip(tom, names):
            ev.append({"t": float(t), "inst": "tom_" + nm, "vel": vel(2, t)})
    ev.sort(key=lambda e: e["t"])
    return ev
