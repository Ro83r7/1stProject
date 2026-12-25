"""PoseTrack: vollständige, interpolierte Zeitreihe aller Landmarks + Schläger/Ball – sportartneutral."""
from __future__ import annotations

import io
import warnings
from dataclasses import dataclass, field

import numpy as np

from .pose.base import (L_ANKLE, L_EAR, L_HIP, L_INDEX, L_KNEE, L_SHOULDER, L_WRIST, N_LANDMARKS, R_ANKLE,
                        R_EAR, R_HIP, R_INDEX, R_KNEE, R_SHOULDER, R_WRIST, VideoMeta)


# BlazePose-Index → Index der Gegenseite (0 = Nase bleibt)
MIRROR_PERM = np.array([0, 4, 5, 6, 1, 2, 3, 8, 7, 10, 9] + [i + 1 if i % 2 else i - 1 for i in range(11, 33)])


def mirror_balls(balls: dict) -> dict:
    """Ball-Positionen (normiert) passend zu :meth:`PoseTrack.mirrored` spiegeln."""
    return {k: (dict(b, x=1.0 - b["x"]) if b else b) for k, b in (balls or {}).items()}


def interpolate_nan(arr: np.ndarray, max_gap: int) -> np.ndarray:
    """Lineare Interpolation über die Zeitachse (axis 0), nur für Lücken ≤ max_gap Frames."""
    out = arr.copy()
    flat = out.reshape(out.shape[0], -1)
    t = np.arange(flat.shape[0])
    for c in range(flat.shape[1]):
        col = flat[:, c]
        good = ~np.isnan(col)
        if good.sum() < 2:
            continue
        filled = np.interp(t, t[good], col[good])
        # Lücken > max_gap und Ränder ohne Daten wieder auf NaN setzen
        idx = np.where(good)[0]
        mask = np.zeros_like(good)
        mask[idx[0]: idx[-1] + 1] = True
        gaps = np.diff(idx)
        for a, g in zip(idx[:-1], gaps):
            if g > max_gap:
                mask[a + 1: a + g] = False
        col[mask] = filled[mask]
        flat[:, c] = col
    return out


def smooth(arr: np.ndarray, window: int) -> np.ndarray:
    """Zentrierter gleitender Mittelwert über axis 0, NaN-tolerant."""
    if window <= 1:
        return arr.copy()
    k = window
    pad = k // 2
    a = np.nan_to_num(arr, nan=0.0)
    w = (~np.isnan(arr)).astype(np.float64)
    shape = (arr.shape[0] + 2 * pad,) + arr.shape[1:]
    ap, wp = np.zeros(shape), np.zeros(shape)
    ap[pad: pad + arr.shape[0]], wp[pad: pad + arr.shape[0]] = a, w
    cs_a, cs_w = np.cumsum(ap, axis=0), np.cumsum(wp, axis=0)
    cs_a = np.concatenate([np.zeros((1,) + arr.shape[1:]), cs_a])
    cs_w = np.concatenate([np.zeros((1,) + arr.shape[1:]), cs_w])
    s_a, s_w = cs_a[k:] - cs_a[:-k], cs_w[k:] - cs_w[:-k]
    with np.errstate(invalid="ignore", divide="ignore"):
        res = s_a / s_w
    res = res[: arr.shape[0]]
    res[np.isnan(arr)] = np.nan
    return res


@dataclass
class PoseTrack:
    meta: VideoMeta
    lm: np.ndarray          # (F, 33, 4) normierte Bildkoordinaten, NaN = keine Daten
    world: np.ndarray       # (F, 33, 3)
    detected: np.ndarray    # (F,) bool – Frame wurde tatsächlich analysiert & Pose gefunden
    analyzed: np.ndarray    # (F,) bool – Frame wurde analysiert (mit/ohne Treffer)
    club: np.ndarray = field(default=None)  # (F, 4) gx, gy, hx, hy normiert
    club_src: np.ndarray = field(default=None)  # (F,) 0=keine, 1=Heuristik, 2=Bilderkennung, 3=im Bild gesehen (geglättet), 4=kurz verdeckt, aus der Bahn geschätzt, -1=nicht zu sehen (wird nicht aufgefüllt)
    spread: np.ndarray = field(default=None)    # (F, 33) Streuung der Pose-Durchläufe (Bildhöhen), NaN = unbekannt
    cam: np.ndarray = field(default=None)       # (F, 2, 3) Kamerabewegung: Pixel im Frame → Pixel im Bezugsbild, None = steht still

    # ---------- Konstruktion ----------
    @classmethod
    def empty(cls, meta: VideoMeta) -> "PoseTrack":
        F = meta.frame_count
        return cls(meta=meta,
                   lm=np.full((F, N_LANDMARKS, 4), np.nan, dtype=np.float32),
                   world=np.full((F, N_LANDMARKS, 3), np.nan, dtype=np.float32),
                   detected=np.zeros(F, dtype=bool), analyzed=np.zeros(F, dtype=bool),
                   club=np.full((F, 4), np.nan, dtype=np.float32), club_src=np.zeros(F, dtype=np.int8),
                   spread=np.full((F, N_LANDMARKS), np.nan, dtype=np.float32))

    def filled(self, max_gap_s: float = 0.5, smooth_window: int = 3) -> "PoseTrack":
        """Geglättete, lückengefüllte Kopie (Grundlage für Metriken & Rendering).

        Seitentausch-Korrektur, Knochenlängen-Plausibilität und Kalman-RTS-Glättung
        (siehe ``smoothing.py``). Ergebnis wird am Objekt zwischengespeichert.
        """
        gap = max(2, int(round(max_gap_s * self.meta.fps)))
        club = interpolate_nan(self.club, gap) if self.club is not None else None
        if club is not None and self.club_src is not None:
            club[self.club_src == -1] = np.nan
        if getattr(self, "is_smoothed", False):
            out = PoseTrack(self.meta, self.lm, self.world, self.detected, self.analyzed, club, self.club_src,
                            cam=self.cam)
            out.is_smoothed = True
            out.smoothing_info = getattr(self, "smoothing_info", {})
            return out
        key = self._fingerprint(max_gap_s)
        cached = getattr(self, "_filled_cache", None)
        if cached is not None and cached[0] == key:
            out = PoseTrack(self.meta, cached[1].lm, cached[1].world, self.detected, self.analyzed, club,
                            self.club_src, cam=self.cam)
            out.is_smoothed = True
            out.smoothing_info = cached[1].smoothing_info
            return out
        from .smoothing import smooth_pose
        torso = float(np.nanmedian(self.torso_len_px())) if np.isfinite(self.torso_len_px()).any() else 0.0
        if self.detected.sum() < 3 or not torso:
            lm = interpolate_nan(self.lm, gap)
            world = interpolate_nan(self.world, gap)
            info = {}
        else:
            lm, world, info = smooth_pose(self.lm, self.world, self.detected, self.meta.fps, gap, torso,
                                          self.meta.width, self.meta.height,
                                          spread=self.spread)
        out = PoseTrack(self.meta, lm.astype(np.float32), world.astype(np.float32), self.detected,
                        self.analyzed, club, self.club_src, cam=self.cam)
        out.smoothing_info = info
        out.is_smoothed = True
        self._filled_cache = (key, out)
        return out

    def _fingerprint(self, max_gap_s: float) -> tuple:
        return (max_gap_s, int(self.detected.sum()), float(np.nansum(self.lm[..., :2])))

    def mirrored(self) -> "PoseTrack":
        """Spiegelung an der Hochachse (Bild links ↔ rechts, linke ↔ rechte Körperseite).

        Damit wird ein Linkshänder-Schwung zu einem Rechtshänder-Schwung: Messung und Pro-Vergleich
        laufen immer in der Rechtshänder-Norm, Exporte können optional gespiegelt gezeigt werden.
        """
        lm = self.lm[:, MIRROR_PERM].copy()
        lm[..., 0] = 1.0 - lm[..., 0]
        world = self.world[:, MIRROR_PERM].copy()
        world[..., 0] = -world[..., 0]
        club = None
        if self.club is not None:
            club = self.club.copy()
            club[:, 0] = 1.0 - club[:, 0]
            club[:, 2] = 1.0 - club[:, 2]
        cam = None
        if self.cam is not None:        # x → W − x davor und danach
            W = self.meta.width
            cam = self.cam.copy()
            cam[:, 0, 1], cam[:, 1, 0] = -self.cam[:, 0, 1], -self.cam[:, 1, 0]
            cam[:, 0, 2] = W - W * self.cam[:, 0, 0] - self.cam[:, 0, 2]
            cam[:, 1, 2] = self.cam[:, 1, 2] + W * self.cam[:, 1, 0]
        out = PoseTrack(self.meta, lm, world, self.detected, self.analyzed, club, self.club_src,
                        None if self.spread is None else self.spread[:, MIRROR_PERM], cam)
        out.is_smoothed = getattr(self, "is_smoothed", False)  # Spiegeln braucht keine neue Glättung
        return out

    # ---------- Persistenz ----------
    def spread_or_nan(self) -> np.ndarray:
        return self.spread if self.spread is not None else np.full(self.lm.shape[:2], np.nan, np.float32)

    def to_bytes(self) -> bytes:
        buf = io.BytesIO()
        np.savez_compressed(buf, lm=self.lm, world=self.world, detected=self.detected, analyzed=self.analyzed,
                            club=self.club, club_src=self.club_src, spread=self.spread_or_nan(),
                            cam=self.cam if self.cam is not None else np.zeros((0, 2, 3)),
                            smoothed=np.array([bool(getattr(self, "is_smoothed", False))]),
                            meta=np.array([self.meta.fps, self.meta.frame_count, self.meta.width,
                                           self.meta.height]))
        return buf.getvalue()

    @classmethod
    def from_bytes(cls, data: bytes) -> "PoseTrack":
        z = np.load(io.BytesIO(data))
        m = z["meta"]
        meta = VideoMeta(float(m[0]), int(m[1]), int(m[2]), int(m[3]))
        t = cls(meta, z["lm"], z["world"], z["detected"], z["analyzed"], z["club"], z["club_src"],
                z["spread"] if "spread" in z.files else None,
                z["cam"] if "cam" in z.files and len(z["cam"]) else None)
        t.is_smoothed = bool(z["smoothed"][0]) if "smoothed" in z.files else False
        return t

    # ---------- Hilfen (Pixelkoordinaten) ----------
    @property
    def F(self) -> int:
        return self.lm.shape[0]

    def px(self, idx: int | np.ndarray) -> np.ndarray:
        """Landmark(s) in Pixeln: (F, 2) bzw. (2,)"""
        p = self.lm[:, idx, :2] if isinstance(idx, int) else self.lm[:, idx, :2]
        return p * np.array([self.meta.width, self.meta.height])

    def mid_px(self, a: int, b: int) -> np.ndarray:
        return (self.px(a) + self.px(b)) / 2

    def hands_px(self) -> np.ndarray:
        """Griffpunkt ≈ nach Sichtbarkeit gewichtetes Mittel aus Handgelenken und Zeigefingern.

        Die verdeckte hintere Hand ist oft ungenau – die gut sichtbare Führungshand zählt mehr.
        """
        ids = (L_WRIST, R_WRIST, L_INDEX, R_INDEX)
        pts = np.stack([self.px(i) for i in ids])                       # (4, F, 2)
        vis = np.stack([self.lm[:, i, 3] for i in ids])                 # (4, F)
        w = np.clip(np.nan_to_num(vis, nan=0.0), 0.05, 1.0) ** 2
        w = np.where(np.isfinite(pts).all(axis=2), w, 0.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            out = np.nansum(pts * w[..., None], axis=0) / w.sum(axis=0)[:, None]
        out[w.sum(axis=0) == 0] = np.nan
        return out

    def steady(self, p: np.ndarray, frames: np.ndarray | int | None = None) -> np.ndarray:
        """Bildpunkte (n, 2) aus ``frames`` (Standard: Zeile = Frame) ohne Kamerabewegung, im Bezugsbild."""
        if self.cam is None:
            return p
        c = self.cam if frames is None else self.cam[frames]
        return np.einsum("...ij,...j->...i", c[..., :2], p) + c[..., 2]

    def at_frame(self, p: np.ndarray, f: int) -> np.ndarray:
        """Umkehrung von :meth:`steady`: Punkte (n, 2) des Bezugsbilds dorthin legen, wo sie in Frame f zu sehen sind."""
        if self.cam is None:
            return p
        c = self.cam[f]
        return np.linalg.solve(c[:, :2], (p - c[:, 2]).T).T

    def shoulders_px(self) -> np.ndarray:
        return self.mid_px(L_SHOULDER, R_SHOULDER)

    def hips_px(self) -> np.ndarray:
        return self.mid_px(L_HIP, R_HIP)

    def head_px(self) -> np.ndarray:
        return self.mid_px(L_EAR, R_EAR)

    def leg_len_px(self) -> np.ndarray:
        def seg(a, b):
            return np.linalg.norm(self.px(a) - self.px(b), axis=-1)
        left = seg(L_HIP, L_KNEE) + seg(L_KNEE, L_ANKLE)
        right = seg(R_HIP, R_KNEE) + seg(R_KNEE, R_ANKLE)
        return np.fmax(left, right)

    def torso_len_px(self) -> np.ndarray:
        return np.linalg.norm(self.shoulders_px() - self.hips_px(), axis=-1)
