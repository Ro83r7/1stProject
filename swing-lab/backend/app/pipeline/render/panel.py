"""Dunkles Seitenpanel (rechts) und Summary-Screen für die MP4-Exporte – gezeichnet mit Pillow."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from .text import fit_size, font, hex_to_rgb

BG = (17, 20, 24)
CARD = (30, 35, 42)
MUTED = (150, 158, 170)
WHITE = (240, 243, 246)
COL = {"green": (46, 204, 113), "yellow": (241, 196, 15), "red": (231, 76, 60), "na": (90, 96, 105)}
LABEL_COL = {"Good": COL["green"], "Okay": COL["yellow"], "Poor": COL["red"]}


def _dot(d: ImageDraw.ImageDraw, x: int, y: int, r: int, c) -> None:
    d.ellipse((x - r, y - r, x + r, y + r), fill=c)


def _pill(d, x, y, text, size, bg, fg=(15, 15, 15)):
    f = font(size, "bold")
    w = d.textlength(text, font=f)
    d.rounded_rectangle((x, y, x + w + 24, y + size + 14), radius=(size + 14) // 2, fill=bg)
    d.text((x + 12, y + 6), text, font=f, fill=fg)
    return int(w + 24)


def coach_panel(width: int, height: int, *, brand: str, accent: str, sport: str, title: str, phase: str,
                live: list[tuple[str, str]], checks: list[tuple[str, str, str]], footer: str,
                is_mock: bool, swing_label: str | None = None,
                session: dict | None = None, last_result: tuple[str, float | None] | None = None) -> np.ndarray:
    """live: [(Label, Wert)], checks: [(Label, Wert, rating)] → BGR-Array."""
    acc = hex_to_rgb(accent)
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    pad = 28
    y = 30
    d.text((pad, y), brand.upper(), font=font(20, "bold"), fill=acc)
    y += 34
    d.text((pad, y), sport.upper(), font=font(52, "bold"), fill=WHITE)
    y += 64
    d.text((pad, y), title, font=font(22), fill=MUTED)
    y += 44
    if is_mock:
        _pill(d, pad, y, "MOCK-DATEN", 18, COL["red"], WHITE)
        y += 46
    if swing_label:
        d.text((pad, y), swing_label, font=font(fit_size(swing_label, width - 2 * pad, 38, "bold"), "bold"),
               fill=WHITE)
        y += 56
    _pill(d, pad, y, phase, 22, acc)
    y += 62

    if session is not None:
        # laufender Session-Score
        d.rounded_rectangle((pad - 8, y, width - pad + 8, y + 170), radius=16, fill=CARD)
        d.text((pad + 6, y + 12), "SESSION-SCORE", font=font(18, "bold"), fill=MUTED)
        avg = session.get("avg")
        d.text((pad + 6, y + 38), "–" if avg is None else f"{avg:.0f}", font=font(64, "bold"), fill=WHITE)
        bx = pad + 140
        for i, lab in enumerate(("Good", "Okay", "Poor")):
            yy = y + 44 + i * 36
            _dot(d, bx, yy + 12, 9, LABEL_COL[lab])
            d.text((bx + 18, yy), f"{lab}: {session.get(lab, 0)}", font=font(24, "bold"), fill=WHITE)
        y += 190
        if last_result:
            lab, sc = last_result
            d.text((pad, y), "LETZTER SCHWUNG", font=font(18, "bold"), fill=MUTED)
            y += 28
            _pill(d, pad, y, f"{lab}  {sc:.0f}" if sc is not None else lab, 26, LABEL_COL.get(lab, COL["na"]))
            y += 62

    if live:
        d.text((pad, y), "LIVE-WERTE", font=font(18, "bold"), fill=MUTED)
        y += 32
        for lab, val in live:
            d.text((pad, y), lab, font=font(26), fill=WHITE)
            vw = d.textlength(val, font=font(30, "bold"))
            d.text((width - pad - vw, y - 2), val, font=font(30, "bold"), fill=WHITE)
            y += 44
        y += 12

    if checks:
        d.text((pad, y), "CHECKS", font=font(18, "bold"), fill=MUTED)
        y += 32
        for lab, val, rating in checks:
            _dot(d, pad + 10, y + 15, 11, COL.get(rating, COL["na"]))
            d.text((pad + 32, y), lab, font=font(25), fill=WHITE if rating != "na" else MUTED)
            vw = d.textlength(val, font=font(25, "bold"))
            d.text((width - pad - vw, y), val, font=font(25, "bold"), fill=WHITE if rating != "na" else MUTED)
            y += 42

    d.text((pad, height - 44), footer, font=font(18), fill=MUTED)
    return np.asarray(img)[:, :, ::-1].copy()


def summary_screen(width: int, height: int, *, brand: str, accent: str, sport: str, player: str,
                   session: dict, swings: list[dict], is_mock: bool) -> np.ndarray:
    acc = hex_to_rgb(accent)
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    pad = 70
    y = 70
    d.text((pad, y), brand.upper(), font=font(26, "bold"), fill=acc)
    y += 50
    d.text((pad, y), "Session-Zusammenfassung", font=font(56, "bold"), fill=WHITE)
    y += 76
    d.text((pad, y), f"{player} · {sport}", font=font(30), fill=MUTED)
    y += 70
    if is_mock:
        _pill(d, pad, y - 20, "MOCK-DATEN", 22, COL["red"], WHITE)
        y += 40
    # großer Score
    sc, lab = session.get("score"), session.get("label", "–")
    d.rounded_rectangle((pad, y, width - pad, y + 230), radius=28, fill=CARD)
    d.text((pad + 40, y + 28), "SESSION-SCORE", font=font(26, "bold"), fill=MUTED)
    d.text((pad + 40, y + 64), "–" if sc is None else f"{sc:.0f}", font=font(130, "bold"), fill=WHITE)
    _pill(d, pad + 330, y + 110, lab, 44, LABEL_COL.get(lab, COL["na"]))
    y += 270
    # Kennzahlen
    c = session.get("counts", {})
    stats = [("Schwünge", str(session.get("swing_count", 0))),
             ("Good / Okay / Poor", f"{c.get('Good', 0)} / {c.get('Okay', 0)} / {c.get('Poor', 0)}"),
             ("Beste Serie (Good in Folge)", str(session.get("best_streak", 0)))]
    fl = session.get("first_vs_last", {})
    if fl.get("first") is not None:
        delta = fl.get("delta") or 0
        arrow = "↑" if delta > 0 else ("↓" if delta < 0 else "→")
        stats.append((fl.get("label", "Anfang vs. Ende").capitalize(),
                      f"{fl['first']:.0f} {arrow} {fl['last']:.0f}"))
    for k, v in stats:
        d.text((pad, y), k, font=font(32), fill=MUTED)
        vw = d.textlength(v, font=font(38, "bold"))
        d.text((width - pad - vw, y - 4), v, font=font(38, "bold"), fill=WHITE)
        y += 64
    # Mini-Chart
    y += 20
    d.text((pad, y), "Score pro Schwung", font=font(26, "bold"), fill=MUTED)
    y += 46
    ch = 220
    scores = [(s.get("score") or 0, s.get("label")) for s in swings]
    if scores:
        n = len(scores)
        bw = (width - 2 * pad) / n
        for i, (v, lab) in enumerate(scores):
            hgt = ch * v / 100
            x0 = pad + i * bw + bw * 0.15
            d.rounded_rectangle((x0, y + ch - hgt, x0 + bw * 0.7, y + ch), radius=min(6, int(bw * 0.2)),
                                fill=LABEL_COL.get(lab, COL["na"]))
        d.line((pad, y + ch, width - pad, y + ch), fill=MUTED, width=2)
    d.text((pad, height - 70), f"{brand} · Swing Lab", font=font(24), fill=MUTED)
    return np.asarray(img)[:, :, ::-1].copy()
