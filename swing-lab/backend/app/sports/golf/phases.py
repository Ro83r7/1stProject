"""Golfschwung-Erkennung & Phasen (sportspezifisch, aber kameraperspektiven-tolerant).

Signal: Handhöhe relativ zu den Schultern, normiert auf die Rumpflänge
    h(t) = (y_Schulter − y_Hände) / Rumpflänge      (> 0: Hände über den Schultern)
Ein Schwung erzeugt das Muster  tief (Ansprechen) → hoch (Top) → kurz tief (Treffmoment)
→ hoch (Finish). Zwei "Hoch"-Phasen mit kurzer "Tief"-Lücke = ein Schwung.
Damit werden in langen Range-Sessions alle Schwünge gefunden und nummeriert.
"""
from __future__ import annotations

import numpy as np

from ...pipeline.track import PoseTrack, smooth
from ..base import Segment

HIGH_T = -0.25       # Hände etwa auf Schulterhöhe
LOW_T = -0.6         # Hände deutlich unter der Schulter (Treffmoment)
SPEED_STILL = 0.25   # Rumpflängen pro Sekunde – darunter gilt die Hand als ruhig


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def signals(track: PoseTrack) -> dict[str, np.ndarray | float]:
    fps = track.meta.fps
    hands = track.steady(track.hands_px())
    sh = track.steady(track.shoulders_px())
    torso = track.torso_len_px()
    S = float(np.nanmedian(torso)) if np.isfinite(torso).any() else float("nan")
    win = max(1, int(round(0.1 * fps)) | 1)
    h = smooth(((sh[:, 1] - hands[:, 1]) / S)[:, None], win)[:, 0]
    vel = np.zeros(len(hands))
    d = np.linalg.norm(np.diff(hands, axis=0), axis=1) * fps / S
    vel[1:] = d
    vel = smooth(vel[:, None], win)[:, 0]
    return {"h": h, "speed": vel, "hands": hands, "S": S}


def detect_swings(track: PoseTrack) -> list[Segment]:
    fps = track.meta.fps
    sig = signals(track)
    S = sig["S"]
    if not np.isfinite(S) or S <= 0:
        return []
    h, speed, hands = sig["h"], sig["speed"], sig["hands"]
    h_f = np.nan_to_num(h, nan=-9.0)
    runs = [r for r in _runs(h_f > HIGH_T) if (r[1] - r[0] + 1) >= max(2, int(0.06 * fps))]
    swings: list[Segment] = []
    used_until = -1
    i = 0
    while i < len(runs) - 1:
        r1, r2 = runs[i], runs[i + 1]
        if r1[0] <= used_until:
            i += 1
            continue
        seg = _try_pair(r1, r2, h_f, speed, hands, S, fps, used_until)
        if seg is not None:
            seg.index = len(swings)
            swings.append(seg)
            used_until = seg.events["end"]
            i += 2
        else:
            i += 1
    if not swings and runs:
        seg = _single_fallback(runs, h_f, speed, hands, S, fps)
        if seg is not None:
            swings.append(seg)
    return swings


def _takeaway(top: int, rise: int, speed: np.ndarray, fps: float, lower: int) -> tuple[int, bool]:
    """Sucht rückwärts ab dem Anstieg der Hände (``rise``, sicher in Bewegung) die letzte Ruhephase.
    Am Top selbst stehen die Hände kurz still – deshalb nicht dort beginnen."""
    start = min(rise, top)
    lim = max(lower + 1, top - int(3.5 * fps))
    k = max(2, int(round(0.1 * fps)))  # Ruhe muss ~0,1 s anhalten (Waggle-robust)
    for f in range(start, lim - 1, -1):
        if np.nanmean(speed[max(0, f - k + 1): f + 1]) < SPEED_STILL:
            return f, True
    return max(lim, top - int(1.0 * fps)), False


def _top(h: np.ndarray, r: tuple[int, int], eps: float = 0.02) -> int:
    """Top = Übergang: letzter Frame des Plateaus, auf dem die Hände oben verweilen.

    Die Hände bremsen oben früher ab als der Schläger; der Schläger wechselt die Richtung erst,
    wenn die Hände sich wieder senken. Mit der Plateau-*Mitte* wurde das Tempo bei Spielern mit
    kurzer Pause am Top deutlich zu niedrig gemessen (echter Clip: 2,0 statt ~3,1).
    """
    seg = h[r[0]: r[1] + 1]
    peak = int(np.argmax(seg))
    thr = seg[peak] - eps
    end = peak
    while end + 1 < len(seg) and seg[end + 1] >= thr:
        end += 1
    return r[0] + end


def _try_pair(r1, r2, h, speed, hands, S, fps, used_until) -> Segment | None:
    top = _top(h, r1)
    take, still_found = _takeaway(top, r1[0], speed, fps, used_until)
    back = top - take
    if back < 0.3 * fps or back > 4.0 * fps:
        return None
    gap = r2[0] - r1[1]
    if gap > back + 0.15 * fps or gap < 1:
        return None
    if h[r1[1]: r2[0] + 1].min() > LOW_T:
        return None
    addr_lo = max(0, take - int(0.3 * fps))
    addr_hands = np.nanmean(hands[addr_lo: take + 1], axis=0)
    lo, hi = top + 1, min(r2[0] + int(0.1 * fps), len(h) - 1)
    if hi <= lo:
        return None
    dist = np.linalg.norm(hands[lo: hi + 1] - addr_hands, axis=1)
    if np.isnan(dist).all():
        return None
    impact = lo + int(np.nanargmin(dist))
    if impact - top < 2:
        return None
    peak = float(h[r2[0]: r2[1] + 1].max())
    finish = r2[0] + int(np.argmax(h[r2[0]: r2[1] + 1] >= peak - 0.05))
    end = finish
    for f in range(finish, min(len(h), finish + int(1.0 * fps))):
        end = f
        if speed[f] < SPEED_STILL:
            break
    address = max(0, take - int(0.1 * fps))
    notes = [] if still_found else ["Ansprechposition nicht eindeutig (keine Ruhephase vor dem Rückschwung)"]
    conf = 1.0 if still_found else 0.7
    return Segment(index=0, events=dict(address=address, takeaway=take, top=top, impact=impact,
                                        finish=finish, end=end), confidence=conf, notes=notes)


def _single_fallback(runs, h, speed, hands, S, fps) -> Segment | None:
    """Clip ohne klar erkennbares Finish: höchster Handpunkt = Top, danach nächster Punkt zur Ansprechhaltung."""
    r = runs[0]  # erster Hochpunkt = Rückschwung
    top = _top(h, r)
    take, _ = _takeaway(top, r[0], speed, fps, -1)
    addr_hands = np.nanmean(hands[max(0, take - int(0.3 * fps)): take + 1], axis=0)
    hi = min(len(h) - 1, top + int(max(top - take, 0.5 * fps)))
    if hi <= top + 1:
        return None
    dist = np.linalg.norm(hands[top + 1: hi + 1] - addr_hands, axis=1)
    if np.isnan(dist).all():
        return None
    impact = top + 1 + int(np.nanargmin(dist))
    end = min(len(h) - 1, impact + int(0.8 * fps))
    return Segment(index=0, events=dict(address=max(0, take - int(0.1 * fps)), takeaway=take, top=top,
                                        impact=impact, finish=end, end=end), confidence=0.5,
                   notes=["Finish nicht erkannt – Schwungende geschätzt"])


def phase_at(seg: Segment | None, f: int) -> str:
    if seg is None:
        return "–"
    e = seg.events
    if f < e["takeaway"]:
        return "Ansprechen"
    if f < e["top"]:
        return "Rückschwung"
    if f == e["top"]:
        return "Top"
    if f < e["impact"]:
        return "Abschwung"
    if f <= e["impact"] + 1:
        return "Treffmoment"
    if f < e["finish"]:
        return "Durchschwung"
    return "Finish"
