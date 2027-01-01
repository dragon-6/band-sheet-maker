"""드럼 채보 결과로 박(비트)과 마디 첫 박 찾기.

드럼 확률(킥·스네어·하이햇…)을 합친 신호에서
1) 구간마다 템포를 재고(곡 중간에 빨라지거나 느려져도 따라가도록)
2) 동적 계획법으로 박 위치를 잇고
3) 스네어가 4박에 한 번만 오면 박을 두 배로 센 것이므로 절반으로 줄이고(스네어 = 2·4박),
4) 킥이 1·3박, 스네어가 2·4박에 오는 자리를 마디 첫 박으로 고른다.
"""
from __future__ import annotations

import numpy as np

FPS = 100


def onset_envelope(act: np.ndarray) -> np.ndarray:
    w = np.array([1.0, 1.0, 0.5, 0.6, 0.6])
    o = (act * w).sum(1)
    o = np.maximum(0, o - np.convolve(o, np.ones(25) / 25, mode="same"))   # 천천히 변하는 부분 빼기
    return o / (o.std() + 1e-9)


def _acf_tempo(seg: np.ndarray, lo: int, hi: int, prior_bpm: float = 110) -> np.ndarray:
    seg = seg - seg.mean()
    n = len(seg)
    f = np.fft.rfft(seg, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    ac /= ac[0] + 1e-9
    lags = np.arange(lo, hi + 1)
    bpm = 60 * FPS / lags
    prior = np.exp(-0.5 * (np.log2(bpm / prior_bpm) / 0.9) ** 2)
    # 2배·절반 박자의 힘도 조금 더해서 옥타브 실수 줄이기
    score = np.array([ac[l] + 0.5 * (ac[2 * l] if 2 * l < n else 0) + 0.25 * ac[l // 2] for l in lags]) * prior
    return lags, score


def tempo_curve(o: np.ndarray, win_s: float = 8.0, hop_s: float = 1.0):
    lo, hi = int(60 * FPS / 190), int(60 * FPS / 60)
    lags, g = _acf_tempo(o, lo, hi)
    period0 = lags[np.argmax(g)]
    W, H = int(win_s * FPS), int(hop_s * FPS)
    centers, periods = [], []
    for s in range(0, max(1, len(o) - W + 1), H):
        seg = o[s:s + W]
        if seg.std() < 1e-6:
            continue
        # 전체 템포 ±25% 안에서만 찾기
        l2, sc = _acf_tempo(seg, max(lo, int(period0 / 1.25)), min(hi, int(period0 * 1.25) + 1))
        # 정수 지연을 포물선으로 보간
        i = int(np.argmax(sc))
        p = float(l2[i])
        if 0 < i < len(sc) - 1:
            a, b, c = sc[i - 1], sc[i], sc[i + 1]
            d = a - 2 * b + c
            if d < 0:
                p += 0.5 * (a - c) / d
        centers.append(s + W / 2)
        periods.append(p)
    if not periods:
        return np.full(len(o), float(period0)), float(period0)
    periods = np.array(periods)
    # 튀는 값 누르기(중앙값 필터)
    k = 5
    pad = np.pad(periods, (k // 2, k // 2), mode="edge")
    periods = np.array([np.median(pad[i:i + k]) for i in range(len(periods))])
    curve = np.interp(np.arange(len(o)), centers, periods)
    return curve, float(period0)


def track_beats(o: np.ndarray, period: np.ndarray, tightness: float = 120.0) -> np.ndarray:
    n = len(o)
    score = o.copy()
    back = np.full(n, -1)
    for t in range(n):
        tau = period[t]
        a, b = int(t - 1.6 * tau), int(t - 0.6 * tau)
        if b <= 0:
            continue
        a = max(0, a)
        p = np.arange(a, b)
        cost = score[p] - tightness * np.log((t - p) / tau) ** 2
        j = int(np.argmax(cost))
        score[t] = o[t] + cost[j]
        back[t] = p[j]
    # 끝부분에서 가장 좋은 자리부터 거꾸로 따라가기
    tail = int(period[-1] * 1.2)
    t = n - tail + int(np.argmax(score[n - tail:]))
    beats = [t]
    while back[t] >= 0:
        t = back[t]
        beats.append(t)
    beats = np.array(beats[::-1], float)
    # 소리 시작 전 빈 부분의 박은 빼기
    strong = np.where(o > 1.5)[0]
    if len(strong):
        beats = beats[(beats >= strong[0] - period[0] * 0.5) & (beats <= strong[-1] + period[-1] * 1.5)]
    return beats / FPS


def refine_to_peaks(beats: np.ndarray, o: np.ndarray, radius: int = 4) -> np.ndarray:
    out = []
    for b in beats:
        f = int(round(b * FPS))
        a, c = max(0, f - radius), min(len(o), f + radius + 1)
        seg = o[a:c]
        out.append((a + int(np.argmax(seg))) / FPS if seg.max() > 1.0 else b)
    return np.array(out)


def _phase_scores(beats, act, meter):
    def at(i, c):
        f = int(round(beats[i] * FPS))
        return act[max(0, f - 3):f + 4, c].max() if f < len(act) else 0
    K = np.array([[at(i, 0), at(i, 1), at(i, 4)] for i in range(len(beats))])
    scores = []
    for ph in range(meter):
        pos = (np.arange(len(beats)) - ph) % meter
        kick, snare, cym = K[:, 0], K[:, 1], K[:, 2]
        s = np.sum((pos == 0) * (1.0 * kick - 0.6 * snare + 1.2 * cym))
        if meter == 4:
            s += np.sum((pos == 2) * (0.4 * kick - 0.2 * snare)) + np.sum(np.isin(pos, (1, 3)) * (0.8 * snare - 0.3 * kick))
        else:
            s += np.sum((pos != 0) * (0.5 * snare - 0.3 * kick))
        scores.append(s)
    return np.array(scores), K


def downbeat_phase(beats: np.ndarray, act: np.ndarray, meter: int = 4) -> int:
    scores, K = _phase_scores(beats, act, meter)
    best = int(np.argmax(scores))
    if meter == 4:
        # 1박과 3박이 똑같이 생긴 리듬(디스코 등)은 드럼만으로 구분이 안 된다.
        # 점수가 비슷하면 드럼이 처음 크게 들어오는 박(킥이나 심벌)을 마디 첫 박으로 본다.
        alt = (best + 2) % 4
        if scores[alt] >= scores[best] - 0.08 * abs(scores[best]):
            strong = np.where((K[:, 0] > 0.5) | (K[:, 2] > 0.5))[0]
            if len(strong):
                first = int(strong[0])
                if (first - alt) % 4 == 0:
                    best = alt
    return best


def halftime_snare(beats: np.ndarray, act: np.ndarray):
    """센 스네어가 4박에 한 번(같은 자리)만 나오면, 박을 두 배 빠르게 센 것(하프타임처럼 보임)으로 본다.
    보통 드럼 악보는 스네어를 2·4박에 적으므로 이때는 박을 절반으로 줄이는 게 맞다.
    → 스네어가 놓인 박 번호의 나머지(0~3)를 돌려주고, 아니면 None."""
    from .adtof_np import pick_peaks
    if len(beats) < 16:
        return None
    sn = [t for t in pick_peaks(act[:, 1], 0.24) if act[max(0, int(round(t * FPS)) - 2):int(round(t * FPS)) + 3, 1].max() >= 0.6]
    d = float(np.median(np.diff(beats)))
    res = []
    for t in sn:
        i = int(np.argmin(np.abs(beats - t)))
        if abs(beats[i] - t) <= 0.15 * d:
            res.append(i % 4)
    if len(res) < 8:
        return None
    cnt = np.bincount(res, minlength=4)
    r = int(np.argmax(cnt))
    if cnt[r] >= 0.55 * len(res) and cnt[(r + 2) % 4] <= 0.25 * cnt[r]:
        return r
    return None


def analyze(act: np.ndarray):
    o = onset_envelope(act)
    curve, p0 = tempo_curve(o)
    beats = refine_to_peaks(track_beats(o, curve), o)
    r = halftime_snare(beats, act)
    # 절반으로 줄여도 60BPM 이상일 때만 (100~115BPM의 하프타임 느낌 리듬은 보통 빠른 템포 그대로 적는다)
    if r is not None and 30 / np.median(np.diff(beats)) >= 60:
        beats = beats[np.arange(len(beats)) % 2 == r % 2]      # 스네어가 박 위에 오도록 한 박씩 건너뛰기
    phase = downbeat_phase(beats, act, 4)
    bpm = 60 / np.median(np.diff(beats)) if len(beats) > 1 else 60 * FPS / p0
    return {"beats": beats, "downbeat": phase, "meter": 4, "bpm": float(bpm)}
