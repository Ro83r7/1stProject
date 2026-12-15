"""MOCK-Pose-Provider – synthetischer Golfer (kein echtes Tracking!).

Zweck:
* Die App bleibt voll bedienbar, wenn MediaPipe nicht installiert/ladbar ist.
* Demo & automatisierte Tests mit reproduzierbaren Schwüngen (Tempo, Hüftdrehung,
  Kopfbewegung usw. variieren pro Schwung, deterministisch).

Die Bildinhalte des Videos werden ignoriert. UI und Exporte kennzeichnen
Ergebnisse dieses Providers deutlich als „MOCK“.
"""
from __future__ import annotations

import math

import numpy as np

from .base import (L_ANKLE, L_EAR, L_ELBOW, L_FOOT, L_HEEL, L_HIP, L_INDEX, L_KNEE, L_SHOULDER, L_WRIST,
                   NOSE, R_ANKLE, R_EAR, R_ELBOW, R_FOOT, R_HEEL, R_HIP, R_INDEX, R_KNEE, R_SHOULDER, R_WRIST,
                   PoseProvider, PoseSample, VideoMeta)

H_M = 1.80  # synthetische Körpergröße in Metern
PHI_TOP = math.radians(150)
PHI_FINISH = math.radians(165)

_LR_PAIRS = [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16), (17, 18),
             (19, 20), (21, 22), (23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]


def _ease_in_out(u: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, u)))


class MockProvider(PoseProvider):
    name = "mock"
    label = "MOCK – synthetischer Golfer (Demo)"
    is_mock = True

    def start(self, meta: VideoMeta, context: dict) -> None:
        self.meta = meta
        self.perspective = context.get("perspective", "face_on")
        self.lefty = context.get("handedness", "right") == "left"
        dur = max(meta.duration_s, 1.0)
        rng = np.random.default_rng(1234 + meta.frame_count)
        if context.get("mode") == "range_session":
            period = 7.0
            starts = list(np.arange(1.5, max(dur - 5.0, 1.6), period))
        else:
            starts = [min(1.2, dur * 0.2)]
        self.swings = []
        n = len(starts)
        for i, t0 in enumerate(starts):
            learn = i / max(n - 1, 1)  # leichte Verbesserung im Verlauf der Session
            self.swings.append(dict(
                t0=float(t0),
                tb=float(rng.uniform(0.78, 1.0)),
                ratio=float(np.clip(rng.normal(2.5 + 0.5 * learn, 0.35), 1.8, 3.8)),
                sway=float(np.clip(rng.normal(0.09 - 0.04 * learn, 0.025), 0.01, 0.18)),
                hip=math.radians(float(np.clip(rng.normal(42, 8), 22, 65))),
                sh=math.radians(float(np.clip(rng.normal(84 + 6 * learn, 8), 60, 110))),
                tilt=math.radians(float(np.clip(rng.normal(36, 4), 25, 48))),
                dtilt=math.radians(float(np.clip(rng.normal(9 - 4 * learn, 3), 0, 18))),
                knee=math.radians(float(np.clip(rng.normal(22, 5), 8, 38))),
            ))
        if not self.swings:
            self.swings = [dict(t0=0.3, tb=0.85, ratio=3.0, sway=0.05, hip=math.radians(45),
                                sh=math.radians(90), tilt=math.radians(35), dtilt=math.radians(4),
                                knee=math.radians(22))]
        self.rng = np.random.default_rng(99)
        w, h = meta.width or 720, meta.height or 1280
        self.ppm = min(0.70 * h, 1.3 * w) / H_M
        self.cx, self.ground = 0.5 * w, 0.93 * h
        self.w, self.h = w, h

    # ---------- Kinematik ----------
    def _state(self, t: float):
        sw = self.swings[0]
        for s in self.swings:
            if t >= s["t0"] - 2.0:
                sw = s
        tb, td = sw["tb"], sw["tb"] / sw["ratio"]
        u = t - sw["t0"]
        phi, frac_b, frac_f, tilt_off = 0.0, 0.0, 0.0, 0.0
        sway = 0.0
        if u <= 0:
            pass
        elif u <= tb:  # Rückschwung
            frac_b = _ease_in_out(u / tb)
            phi = -PHI_TOP * frac_b
            sway = -sw["sway"] * frac_b
        elif u <= tb + td:  # Abschwung (beschleunigt)
            k = (u - tb) / td
            frac_b = 1 - k * k
            phi = -PHI_TOP * frac_b
            sway = -sw["sway"] * (0.3 + 0.7 * frac_b)
            tilt_off = sw["dtilt"] * k
        elif u <= tb + td + 0.35:  # Durchschwung
            k = math.sin(0.5 * math.pi * (u - tb - td) / 0.35)
            frac_f = k
            phi = PHI_FINISH * k
            sway = -sw["sway"] * 0.3 * (1 - k)
            tilt_off = sw["dtilt"] + (sw["tilt"] - sw["dtilt"] - math.radians(8)) * k
        elif u <= tb + td + 1.6:  # Finish halten
            frac_f, phi = 1.0, PHI_FINISH
            tilt_off = sw["tilt"] - math.radians(8)
        elif u <= tb + td + 2.8:  # entspannen
            k = _ease_in_out((u - tb - td - 1.6) / 1.2)
            frac_f, phi = 1 - k, PHI_FINISH * (1 - k)
            tilt_off = (sw["tilt"] - math.radians(8)) * (1 - k)
        alpha_h = sw["hip"] * frac_b - math.radians(80) * frac_f
        alpha_s = sw["sh"] * frac_b - math.radians(100) * frac_f
        return sw, phi, alpha_h, alpha_s, sw["tilt"] - tilt_off, sway

    def _points(self, t: float) -> np.ndarray:
        sw, phi, ah, a_s, tilt, sway = self._state(t)
        P = np.zeros((33, 3))
        knee = sw["knee"]
        shin, thigh, torso = 0.246 * H_M, 0.245 * H_M, 0.288 * H_M
        for side, (ia, ik, ih, ihe, ift) in {1: (L_ANKLE, L_KNEE, L_HIP, L_HEEL, L_FOOT),
                                              -1: (R_ANKLE, R_KNEE, R_HIP, R_HEEL, R_FOOT)}.items():
            ankle = np.array([0.17 * side, 0.08, 0.0])
            kn = ankle + shin * np.array([-0.02 * side, math.cos(knee / 2), -math.sin(knee / 2)])
            P[ia], P[ik] = ankle, kn
            P[ihe] = ankle + np.array([0, -0.05, 0.06])
            P[ift] = ankle + np.array([0.02 * side, -0.06, -0.14])
        pelvis = (P[L_KNEE] + P[R_KNEE]) / 2 + thigh * np.array([0, math.cos(knee / 2), math.sin(knee / 2)])
        pelvis[0] += sway * 0.4
        P[L_HIP] = pelvis + np.array([0.09 * math.cos(ah), 0, -0.09 * math.sin(ah)])
        P[R_HIP] = pelvis + np.array([-0.09 * math.cos(ah), 0, 0.09 * math.sin(ah)])
        spine = np.array([0, math.cos(tilt), -math.sin(tilt)])
        sc = pelvis + torso * spine + np.array([sway * 0.6, 0, 0])
        P[L_SHOULDER] = sc + np.array([0.2 * math.cos(a_s), 0, -0.2 * math.sin(a_s)])
        P[R_SHOULDER] = sc + np.array([-0.2 * math.cos(a_s), 0, 0.2 * math.sin(a_s)])
        head = sc + 0.2 * spine + np.array([sway * 0.4, 0, -0.04])
        P[NOSE] = head + np.array([0, -0.02, -0.1])
        P[L_EAR] = head + np.array([0.07, 0, 0])
        P[R_EAR] = head + np.array([-0.07, 0, 0])
        for i in range(1, 7):
            P[i] = head + np.array([0.03 * (1 if i <= 3 else -1), 0.02, -0.08])
        P[9], P[10] = head + np.array([0.025, -0.06, -0.09]), head + np.array([-0.025, -0.06, -0.09])
        arm_dir = np.array([math.sin(phi), -math.cos(phi), 0.0])
        hands = sc + 0.62 * arm_dir + np.array([0, 0, -0.28 * max(math.cos(phi), 0.0) - 0.05])
        for sh_i, el_i, wr_i, ix_i, off in ((L_SHOULDER, L_ELBOW, L_WRIST, L_INDEX, 0.025),
                                            (R_SHOULDER, R_ELBOW, R_WRIST, R_INDEX, -0.025)):
            wr = hands + off * arm_dir
            P[wr_i] = wr
            P[el_i] = (P[sh_i] + wr) / 2 + np.array([0.03 * np.sign(off), -0.02, 0.02])
            P[ix_i] = wr + 0.07 * arm_dir
            P[ix_i + 2] = P[ix_i] + np.array([0.01, 0, 0])  # pinky/thumb Platzhalter
        P[17], P[18] = P[L_INDEX] + [0.01, 0.01, 0], P[R_INDEX] + [-0.01, 0.01, 0]
        return P

    def _sample(self, frame_idx: int) -> PoseSample:
        t = frame_idx / (self.meta.fps or 30.0)
        P = self._points(t)
        if self.lefty:
            P[:, 0] *= -1
            for a, b in _LR_PAIRS:
                P[[a, b]] = P[[b, a]]
        if self.perspective == "down_the_line":
            img_x, depth = -P[:, 2] * (-1 if self.lefty else 1), P[:, 0]
            world = np.stack([-P[:, 2], -P[:, 1], P[:, 0]], axis=1)
        else:
            img_x, depth = P[:, 0], P[:, 2]
            world = np.stack([P[:, 0], -P[:, 1], P[:, 2]], axis=1)
        hip_c = (world[L_HIP] + world[R_HIP]) / 2
        world = world - hip_c
        x = (self.cx + img_x * self.ppm) / self.w
        y = (self.ground - P[:, 1] * self.ppm) / self.h
        noise = self.rng.normal(0, 0.0015, size=(33, 2))
        lm = np.zeros((33, 4), dtype=np.float32)
        lm[:, 0], lm[:, 1] = x + noise[:, 0], y + noise[:, 1]
        lm[:, 2], lm[:, 3] = depth * 0.5, 0.95
        return PoseSample(lm=lm, world=world.astype(np.float32))

    def detect(self, frame_rgb, frame_idx, ts_ms):
        return self._sample(frame_idx)

    def detect_single(self, frame_rgb, frame_idx):
        return self._sample(frame_idx)

    def detect_seq(self, frame_rgb, frame_idx, ts_ms):
        return self._sample(frame_idx)
