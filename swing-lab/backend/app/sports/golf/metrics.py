"""Golf-Kennzahlen aus der Pose-Zeitreihe.

Wahl der Methode je Perspektive (transparent im Ergebnis vermerkt):
* Down-the-Line: Vorbeuge & Kniebeugung liegen in der Bildebene → 2D-Bildwinkel (genau).
* Face-On: diese Winkel zeigen zur Kamera → 3D-Weltkoordinaten von MediaPipe (Schätzung).
* Hüft-/Schulterdrehung: aus der scheinbaren Breite der Hüft-/Schulterlinie relativ zu
  ihrer wahren Länge (2D, perspektivunabhängig). Die 3D-Tiefe von MediaPipe war im
  Test für Rotationen zu ungenau. Phase 2: Mehrkamera-Fusion (Face-On + DTL).
* Kopfbewegung: 2D-Verschiebung der Ohrmitte, über die Kalibrierung in cm.
"""
from __future__ import annotations

import math
import warnings

import numpy as np

from ...pipeline.calibration import Calibration
from ...pipeline.pose.base import (L_ANKLE, L_HIP, L_KNEE, L_SHOULDER, R_ANKLE, R_HIP, R_KNEE, R_SHOULDER)
from ...pipeline.track import PoseTrack
from ..base import AnalysisContext, Segment
from . import positions as pos


def _angle_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Winkel zwischen Vektoren (…, n)."""
    na, nb = np.linalg.norm(a, axis=-1), np.linalg.norm(b, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.sum(a * b, axis=-1) / (na * nb)
    return np.degrees(np.arccos(np.clip(c, -1, 1)))


def _wrap(deg: np.ndarray) -> np.ndarray:
    return (deg + 180.0) % 360.0 - 180.0


def _nanmed(x: np.ndarray) -> float:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        v = float(np.nanmedian(x)) if x.size else float("nan")
    return v


def series(track: PoseTrack, calib: Calibration, ctx: AnalysisContext) -> dict[str, np.ndarray]:
    W = track.world
    lm2 = track.lm[..., :2] * np.array([track.meta.width, track.meta.height])
    world_ok = bool(np.isfinite(W[:, L_HIP, 0]).mean() > 0.5)
    dtl = ctx.perspective == "down_the_line"

    # Vorbeuge des Oberkörpers (Spine Angle) – Winkel zur Senkrechten
    up3 = np.array([0.0, -1.0, 0.0])
    spine3 = (W[:, L_SHOULDER] + W[:, R_SHOULDER]) / 2 - (W[:, L_HIP] + W[:, R_HIP]) / 2
    tilt3 = _angle_deg(spine3, up3)
    spine2 = (lm2[:, L_SHOULDER] + lm2[:, R_SHOULDER]) / 2 - (lm2[:, L_HIP] + lm2[:, R_HIP]) / 2
    tilt2 = _angle_deg(spine2, np.array([0.0, -1.0]))
    tilt = tilt2 if (dtl or not world_ok) else tilt3

    # Kniebeugung = 180° − Kniewinkel (Mittel beider Beine)
    def knee(P, hip, kn, an):
        return 180.0 - _angle_deg(P[:, hip] - P[:, kn], P[:, an] - P[:, kn])
    k3 = (knee(W, L_HIP, L_KNEE, L_ANKLE) + knee(W, R_HIP, R_KNEE, R_ANKLE)) / 2
    k2 = (knee(lm2, L_HIP, L_KNEE, L_ANKLE) + knee(lm2, R_HIP, R_KNEE, R_ANKLE)) / 2
    knee_flex = k2 if (dtl or not world_ok) else k3

    # Ausrichtung von Hüft- und Schulterlinie um die Senkrechte (x-z-Ebene)
    def yaw(a, b):
        v = W[:, a] - W[:, b]
        return np.degrees(np.arctan2(v[:, 2], v[:, 0]))
    hip_yaw, sh_yaw = yaw(L_HIP, R_HIP), yaw(L_SHOULDER, R_SHOULDER)
    # vorzeichenbehaftete Breite: Vorzeichen = Links/Rechts-Reihenfolge im Bild (kippt bei > 90° Drehung)
    def sw(a, b):
        d = lm2[:, a] - lm2[:, b]
        return np.linalg.norm(d, axis=1) * np.sign(d[:, 0])
    hip_w2, sh_w2 = sw(L_HIP, R_HIP), sw(L_SHOULDER, R_SHOULDER)

    head = track.steady(track.head_px())        # ohne Kamerabewegung
    hands = track.steady(track.hands_px())
    return dict(hands_x=hands[:, 0], hands_y=hands[:, 1], tilt=tilt, tilt2=tilt2, tilt3=tilt3, knee=knee_flex, hip_yaw=hip_yaw, sh_yaw=sh_yaw,
                hip_w2=hip_w2, sh_w2=sh_w2, head_x=head[:, 0], head_y=head[:, 1],
                px_per_cm=np.full(track.F, calib.px_per_cm), world_ok=np.full(track.F, world_ok),
                dtl=np.full(track.F, dtl))


def _win(f: int, fps: float, before_s: float = 0.1, after_s: float = 0.0, F: int | None = None) -> slice:
    a = max(0, f - int(round(before_s * fps)))
    b = f + int(round(after_s * fps)) + 1
    if F is not None:
        b = min(F, b)
    return slice(a, b)


def _theta(s: dict, key: str, L: float, sl: slice) -> np.ndarray:
    """Winkel der Linie relativ zur Bildebene aus der vorzeichenbehafteten Breite: arccos(w/L) in [0°, 180°]."""
    w = s[key][sl]
    th = np.degrees(np.arccos(np.clip(w / L, -1, 1)))
    if len(th) >= 5:  # leicht glätten, damit Rauschen die Weglänge nicht aufbläht
        k = np.ones(5) / 5
        th = np.convolve(np.pad(th, 2, mode="edge"), k, mode="valid")
    return th


def turn_2d(s: dict, key: str, a: int, f: int, L: float) -> float:
    """Drehung zwischen Ansprechen (Frame a) und Frame f als Weglänge des Linienwinkels.

    Die scheinbare Breite w einer Körperlinie (Schultern/Hüfte) ergibt ihren Winkel zur Bildebene.
    Die Summe der Winkeländerungen (totale Variation) ist unabhängig davon, ob die Linie parallel
    (Face-On) oder senkrecht (Down-the-Line) zur Kamera startet, und bleibt jenseits von 90° korrekt.
    """
    if not (L and L > 0) or f <= a:
        return 0.0 if f == a else float("nan")
    th = _theta(s, key, L, slice(a, f + 1))
    th = th[np.isfinite(th)]
    if len(th) < 2:
        return float("nan")
    return float(np.sum(np.abs(np.diff(th))))


def true_width(s: dict, key: str, seg: Segment, fps: float) -> float:
    """Wahre Linienlänge ≈ größte Breite im Schwungfenster (irgendwann steht die Linie parallel zur Kamera)."""
    e = seg.events
    w = np.abs(s[key][e["address"]: e["end"] + int(0.5 * fps) + 1])
    w = w[np.isfinite(w)]
    return float(np.percentile(w, 97)) if len(w) else float("nan")


def compute(track: PoseTrack, seg: Segment, calib: Calibration, ctx: AnalysisContext,
            s: dict[str, np.ndarray]) -> dict:
    fps, F = track.meta.fps, track.F
    e = seg.events
    addr = _win(e["address"], fps, 0.15, 0.0, F)
    top = _win(e["top"], fps, 0.03, 0.03, F)
    imp = _win(e["impact"], fps, 0.0, 0.0, F)
    world_ok, dtl = bool(s["world_ok"][0]), bool(s["dtl"][0])
    methods: dict[str, str] = {}

    tilt_addr = _nanmed(s["tilt"][addr])
    tilt_imp = _nanmed(s["tilt"][imp])
    methods["spine_angle"] = methods["spine_change"] = "2D (Bildebene)" if (dtl or not world_ok) else "3D-Schätzung"
    knee = _nanmed(s["knee"][addr])
    methods["knee_flex"] = "2D (Bildebene)" if (dtl or not world_ok) else "3D-Schätzung"

    hx, hy = s["head_x"], s["head_y"]
    h0 = np.array([_nanmed(hx[addr]), _nanmed(hy[addr])])
    rng = slice(e["address"], e["impact"] + 1)
    disp = np.hypot(hx[rng] - h0[0], hy[rng] - h0[1])
    head_cm = float(np.nanmax(disp)) / calib.px_per_cm if np.isfinite(disp).any() else float("nan")
    methods["head_move"] = "2D-Verschiebung Ohrmitte, kalibriert" + ("" if calib.reliable else " (Fallback-Maßstab)")

    hip_turn = turn_2d(s, "hip_w2", e["address"], e["top"], true_width(s, "hip_w2", seg, fps))
    sh_turn = turn_2d(s, "sh_w2", e["address"], e["top"], true_width(s, "sh_w2", seg, fps))
    methods["hip_turn"] = methods["shoulder_turn"] = "2D-Schätzung über scheinbare Linienbreite (1 Kamera)"

    # Handweg Start → Top (2D-Bogenlänge, kalibriert). Die Tiefe zur Kamera fehlt → eher zu klein.
    hp = np.stack([s["hands_x"][e["takeaway"]: e["top"] + 1], s["hands_y"][e["takeaway"]: e["top"] + 1]], 1)
    hp = hp[np.isfinite(hp).all(1)]
    hand_path = (float(np.sum(np.linalg.norm(np.diff(hp, axis=0), axis=1))) / calib.px_per_cm
                 if len(hp) >= 2 else float("nan"))
    methods["hand_path"] = "2D-Bogenlänge der Hände Start→Top, kalibriert (Tiefe fehlt → Untergrenze)"

    back = (e["top"] - e["takeaway"]) / fps
    down = (seg.fine.get("impact", e["impact"]) - e["top"]) / fps
    ratio = back / down if down > 0 else float("nan")
    methods["tempo"] = "Zeit Rückschwung ÷ Zeit Abschwung" + (" (Treffmoment aus der Schlägerkopf-Bahn)"
                                                              if "impact" in seg.fine else "")

    P = pos.find(track, seg)
    plane_p5 = plane_imp = hip_shift = lag = None
    if dtl:     # nur in der Blickrichtung messbar, in der die Größe in der Bildebene liegt
        el0 = pos.shaft_elevation(track, e["address"], 3)
        plane_imp = pos.shaft_elevation(track, e["impact"], 1) - el0
        if "P5" in P:
            plane_p5 = pos.shaft_elevation(track, P["P5"]["frame"], 1) - el0
        hip = track.steady(track.hips_px())[:, 0]
        toe = np.nanmedian(track.lm[addr][:, [31, 32], 0] - track.lm[addr][:, [29, 30], 0])   # Zehen = Ballseite
        hip_shift = float((_nanmed(hip[_win(e["impact"], fps, 0.02, 0.02, F)]) - _nanmed(hip[addr]))
                          * np.sign(toe) / calib.px_per_cm)
        methods["plane_p5"] = methods["plane_impact"] = "2D-Schaftwinkel im Bild (Down-the-Line), gemessen am Schläger"
        methods["hip_shift"] = "2D-Verschiebung der Hüftmitte zur Ballseite, kalibriert"
    elif "P5" in P:
        lag = pos.wrist_angle(track, P["P5"]["frame"])
        methods["wrist_lag"] = "2D-Winkel Unterarm–Schaft (Face-On)"

    def r(v, d=1):
        return None if v is None or not math.isfinite(v) else round(float(v), d)

    return {
        "values": {
            "spine_angle": r(tilt_addr),
            "spine_change": r(abs(tilt_imp - tilt_addr) if math.isfinite(tilt_imp) and math.isfinite(tilt_addr) else None),
            "knee_flex": r(knee),
            "head_move": r(head_cm),
            "hip_turn": r(hip_turn),
            "shoulder_turn": r(sh_turn),
            "tempo_ratio": r(ratio, 2),
            "backswing_s": r(back, 2),
            "downswing_s": r(down, 2),
            "hand_path": r(hand_path, 0),
            "plane_p5": r(plane_p5),
            "plane_impact": r(plane_imp),
            "hip_shift": r(hip_shift),
            "wrist_lag": r(lag),
        },
        "positions": P,
        "notes": (["Das Video ist vermutlich eine Zeitlupe: Die Sekunden-Werte gelten nicht. Das Tempo-Verhältnis stimmt "
                   "nur, wenn der ganze Clip gleich stark verlangsamt ist."] if math.isfinite(down) and down > 0.5 else []),
        "methods": methods,
    }


def live(s: dict[str, np.ndarray], f: int, seg: Segment | None, fps: float = 30.0) -> dict[str, float]:
    out = {"spine_angle": float(s["tilt"][f]), "knee_flex": float(s["knee"][f])}
    if seg is not None:
        a = slice(max(0, seg.events["address"] - 3), seg.events["address"] + 1)
        hx0, hy0 = _nanmed(s["head_x"][a]), _nanmed(s["head_y"][a])
        out["head_move"] = float(math.hypot(s["head_x"][f] - hx0, s["head_y"][f] - hy0) / s["px_per_cm"][f])
        cache = s.setdefault("_L", {})
        if seg.index not in cache:
            cache[seg.index] = (true_width(s, "hip_w2", seg, fps), true_width(s, "sh_w2", seg, fps))
        Lh, Ls = cache[seg.index]
        a0, top = seg.events["address"], seg.events["top"]

        def live_turn(key, L):  # bis zum Top aufdrehen, danach zurückdrehen
            up = turn_2d(s, key, a0, min(f, top), L) if f > a0 else 0.0
            back = turn_2d(s, key, top, f, L) if f > top else 0.0
            return abs(up - back)
        out["hip_turn"] = live_turn("hip_w2", Lh)
        out["shoulder_turn"] = live_turn("sh_w2", Ls)
    return out
