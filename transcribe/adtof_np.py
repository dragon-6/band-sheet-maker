"""ADTOF Frame_RNN 드럼 채보 모델 — NumPy만으로 돌리는 추론 코드.

원 모델: Zehren, Alunno, Bientinesi, "ADTOF" (ISMIR 2021), "High-Quality and Reproducible
Automatic Drum Transcription from Crowdsourced Data" (Signals 2023).
가중치는 ADTOF-pytorch(github.com/xavriley/ADTOF-pytorch)에서 변환한 것으로
CC BY-NC-SA 4.0(비상업적 이용) 조건을 따릅니다.

출력 5종: 킥(35) · 스네어(38) · 탐(47) · 하이햇(42) · 심벌(49, 크래시+라이드)
"""
from __future__ import annotations

import os
import numpy as np

SR = 44100
FPS = 100
HOP = 441
N_FFT = 2048
LABELS = ["kick", "snare", "tom", "hihat", "cymbal"]
THRESHOLDS = [0.22, 0.24, 0.32, 0.22, 0.30]      # ADTOF 논문 값

_WEIGHTS = os.path.join(os.path.dirname(__file__), "weights", "adtof_frame_rnn.npz")


# ---------------------------------------------------------------- 스펙트로그램
def _filterbank() -> np.ndarray:
    freqs = []
    f = 20.0
    while f <= 20000.0 * (1 + 1e-12):
        freqs.append(f)
        f *= 2 ** (1 / 12)
    fft_freqs = np.fft.fftfreq(N_FFT, 1 / SR)[: N_FFT // 2]
    bins, last = [], -1
    for f in freqs:
        b = int(np.argmin(np.abs(fft_freqs - f)))
        if b > last:
            bins.append(b)
            last = b
    n = len(bins) - 2
    fb = np.zeros((n, len(fft_freqs)), np.float32)
    for i in range(n):
        l, c, r = bins[i], bins[i + 1], bins[i + 2]
        if r - l < 2:
            fb[i, l] = 1
            continue
        for b in range(l, c):
            fb[i, b] = (b - l) / (c - l)
        fb[i, c] = 1
        for b in range(c + 1, min(r, len(fft_freqs))):
            fb[i, b] = (r - b) / (r - c)
    s = fb.sum(1, keepdims=True)
    s[s == 0] = 1
    return fb / s


_FB = None


def spectrogram(audio: np.ndarray) -> np.ndarray:
    """mono float32 44.1kHz → [frames, 84] 로그 필터뱅크 (librosa.stft center=True와 같은 틀)."""
    global _FB
    if _FB is None:
        _FB = _filterbank()
    x = np.pad(audio.astype(np.float32), (N_FFT // 2, N_FFT // 2))
    n = 1 + (len(x) - N_FFT) // HOP
    win = np.hanning(N_FFT).astype(np.float32)
    out = np.empty((n, _FB.shape[0]), np.float32)
    step = 2048
    for s in range(0, n, step):
        e = min(n, s + step)
        idx = np.arange(s, e)[:, None] * HOP + np.arange(N_FFT)[None, :]
        mag = np.abs(np.fft.rfft(x[idx] * win, axis=1))[:, : N_FFT // 2].astype(np.float32)
        out[s:e] = np.log10(1 + mag @ _FB.T)
    return out


# ---------------------------------------------------------------- 모델
class ADTOF:
    def __init__(self, path: str = _WEIGHTS):
        w = np.load(path)
        self.w = {k: w[k].astype(np.float32) for k in w.files}

    # conv(3x3, same) → relu → batchnorm
    def _conv(self, x, pre):
        W, b = self.w[pre + ".weight"], self.w[pre + ".bias"]          # [Co, Ci, 3, 3]
        T, F, Ci = x.shape
        xp = np.zeros((T + 2, F + 2, Ci), np.float32)
        xp[1:-1, 1:-1] = x
        out = np.zeros((T, F, W.shape[0]), np.float32)
        for dt in range(3):
            for df in range(3):
                out += xp[dt:dt + T, df:df + F] @ W[:, :, dt, df].T
        out += b
        return np.maximum(out, 0)

    def _bn(self, x, pre):
        g, be = self.w[pre + ".weight"], self.w[pre + ".bias"]
        m, v = self.w[pre + ".running_mean"], self.w[pre + ".running_var"]
        return (x - m) / np.sqrt(v + 1e-3) * g + be

    @staticmethod
    def _pool(x):                                   # 주파수 방향 3칸 max-pool, Keras 'same'
        T, F, C = x.shape
        ow = (F + 2) // 3
        need = max(0, (ow - 1) * 3 + 3 - F)
        l = need // 2
        xp = np.full((T, F + need, C), -np.inf, np.float32)
        xp[:, l:l + F] = x
        xp = np.where(np.isinf(xp), 0, xp)          # torch는 0으로 패딩한 뒤 pool
        return xp[:, : ow * 3].reshape(T, ow, 3, C).max(2)

    def _cnn(self, x):
        for bi in range(2):
            p = f"cnn_blocks.{bi}."
            x = self._bn(self._conv(x, p + "0"), p + "2")
            x = self._bn(self._conv(x, p + "3"), p + "5")
            x = self._pool(x)
        return x.reshape(x.shape[0], -1)            # [T, F*C] (torch permute(0,2,3,1) 순서)

    def _gru(self, x, pre, reverse):
        sfx = "_reverse" if reverse else ""
        Wi, Wh = self.w[f"{pre}.weight_ih_l0{sfx}"], self.w[f"{pre}.weight_hh_l0{sfx}"]
        bi, bh = self.w[f"{pre}.bias_ih_l0{sfx}"], self.w[f"{pre}.bias_hh_l0{sfx}"]
        H = Wh.shape[1]
        gi = x @ Wi.T + bi                           # [T, 3H]  (r, z, n)
        WhT = Wh.T.copy()
        T = x.shape[0]
        h = np.zeros(H, np.float32)
        out = np.empty((T, H), np.float32)
        order = range(T - 1, -1, -1) if reverse else range(T)
        for t in order:
            gh = h @ WhT + bh
            r = 1 / (1 + np.exp(-(gi[t, :H] + gh[:H])))
            z = 1 / (1 + np.exp(-(gi[t, H:2 * H] + gh[H:2 * H])))
            n = np.tanh(gi[t, 2 * H:] + r * gh[2 * H:])
            h = (1 - z) * n + z * h
            out[t] = h
        return out

    def activations(self, spec: np.ndarray, progress=None) -> np.ndarray:
        """[T, 84] → [T, 5] 확률."""
        T = spec.shape[0]
        feats = np.empty((T, 640), np.float32)
        CH, HALO = 1500, 6
        for s in range(0, T, CH):
            e = min(T, s + CH)
            a, b = max(0, s - HALO), min(T, e + HALO)
            f = self._cnn(spec[a:b, :, None])
            feats[s:e] = f[s - a: s - a + (e - s)]
            if progress:
                progress(0.4 * e / T)
        x = feats
        for li in range(3):
            p = f"gru_layers.{li}"
            x = np.concatenate([self._gru(x, p, False), self._gru(x, p, True)], 1)
            if progress:
                progress(0.4 + 0.2 * (li + 1))
        y = x @ self.w["output_layer.weight"].T + self.w["output_layer.bias"]
        return 1 / (1 + np.exp(-y))


# ---------------------------------------------------------------- 피크 찾기 (madmom NotePeakPicking과 같은 규칙)
def pick_peaks(act: np.ndarray, threshold: float, fps: int = FPS) -> np.ndarray:
    act = act.astype(np.float32)
    pre_avg, post_avg, pre_max, post_max, combine = 10, 1, 2, 1, 2
    k = np.ones(pre_avg + 1 + post_avg, np.float32) / (pre_avg + 1 + post_avg)
    avg = np.convolve(np.pad(act, (pre_avg, post_avg), mode="edge"), k, mode="valid")
    proc = np.maximum(0, act - avg)
    padded = np.pad(proc, (pre_max, post_max), mode="edge")
    wmax = np.max(np.stack([padded[i:i + len(proc)] for i in range(pre_max + 1 + post_max)]), 0)
    idx = np.where((proc >= wmax) & (proc >= threshold))[0]
    if not len(idx):
        return np.zeros(0)
    kept, grp = [], [idx[0]]
    for i in idx[1:]:
        if i - grp[-1] <= combine:
            grp.append(i)
        else:
            kept.append(max(grp, key=lambda j: proc[j]))
            grp = [i]
    kept.append(max(grp, key=lambda j: proc[j]))
    return np.array(kept) / fps


def transcribe(audio: np.ndarray, model: ADTOF | None = None, thresholds=THRESHOLDS, progress=None):
    """mono 44.1kHz → ({class: onset seconds}, activations)"""
    model = model or ADTOF()
    act = model.activations(spectrogram(audio), progress)
    hits = {lab: pick_peaks(act[:, i], thresholds[i]) for i, lab in enumerate(LABELS)}
    return hits, act
