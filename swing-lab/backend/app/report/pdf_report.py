"""One-Page Player Report (PDF, A4) – klare Sprache für Spieler ab ca. 12 Jahren.

Aufbau
  Oben:   Spielername, Sportart, Datum, großer Session-Score
  Mitte:  Vergleichstabelle gegen Pros + kleines Session-Chart, 3 Standbilder mit Linien
  Unten:  2 Stärken, 1 Haupt-Fix, 3 Drills inkl. Wiederholungen für nächste Woche
  Footer: Brand-Name des Mandanten
"""
from __future__ import annotations

import io
from datetime import datetime

from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

TXT = HexColor("#1B1F24")
MUTED = HexColor("#6B7380")
LINE = HexColor("#E3E6EA")
SOFT = HexColor("#F4F6F8")
RATING = {"green": HexColor("#2ECC71"), "yellow": HexColor("#F1C40F"), "red": HexColor("#E74C3C"),
          "na": HexColor("#B8BEC6")}
LABEL = {"Good": RATING["green"], "Okay": RATING["yellow"], "Poor": RATING["red"]}
RATING_WORD = {"green": "super", "yellow": "fast", "red": "üben", "na": "–"}


def _p(text: str, size: float = 9.5, color=TXT, bold: bool = False, leading: float | None = None) -> Paragraph:
    st = ParagraphStyle("p", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                        leading=leading or size * 1.3, textColor=color)
    return Paragraph(text, st)


def _draw_par(c, text, x, y_top, width, **kw) -> float:
    p = _p(text, **kw)
    _, h = p.wrap(width, 1000)
    p.drawOn(c, x, y_top - h)
    return h


def build_report(*, evaluation: dict, player: str, sport: str, brand: str, accent: str, date: datetime,
                 stills: list[tuple[str, bytes]], is_mock: bool, perspective: str, fmt,
                 role_model: dict | None = None, handedness: str = "right", mirrored: bool = False) -> bytes:
    buf = io.BytesIO()
    W, H = A4
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Spieler-Report {player}")
    c.setAuthor(brand)
    acc = HexColor(accent if accent.startswith("#") else "#1FB57A")
    m = 30
    session = evaluation.get("session", {})
    fb = evaluation.get("feedback", {})

    # ---------------- Kopf ----------------
    top_h = 104
    c.setFillColor(acc)
    c.roundRect(m, H - m - top_h, W - 2 * m, top_h, 14, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 25)
    c.drawString(m + 22, H - m - 42, player[:32])
    c.setFont("Helvetica", 11.5)
    persp = {"face_on": "Face-On", "down_the_line": "Down-the-Line"}.get(perspective, "Video")
    n = session.get("swing_count", 0)
    c.drawString(m + 22, H - m - 62, f"{sport}  ·  {date.strftime('%d.%m.%Y')}  ·  {persp}  ·  "
                                     f"{n} {'Schwung' if n == 1 else 'Schwünge'}"
                                     + ("  ·  Linkshänder" if handedness == "left" else ""))
    c.setFont("Helvetica", 9.5)
    c.drawString(m + 22, H - m - 84, "Dein Schwung-Report – was du schon gut machst und was du als Nächstes übst.")
    # Score-Kreis
    cx, cy, r = W - m - 66, H - m - top_h / 2, 42
    c.setFillColor(white)
    c.circle(cx, cy, r, fill=1, stroke=0)
    score, lab = session.get("score"), session.get("label", "–")
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 6.5)
    c.drawCentredString(cx, cy + 20, "SESSION-SCORE")
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 30)
    c.drawCentredString(cx, cy - 8, "–" if score is None else f"{int(score + 0.5)}")
    c.setFillColor(LABEL.get(lab, MUTED))
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(cx, cy - 25, lab)
    if is_mock:
        c.setFillColor(RATING["red"])
        c.roundRect(W - m - 250, H - m - 28, 110, 18, 9, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(W - m - 195, H - m - 22, "MOCK-DATEN (Demo)")

    y = H - m - top_h - 18

    # ---------------- Vergleichstabelle ----------------
    tab_w = 340
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(m, y, "Du im Vergleich zu den Profis")
    y -= 8
    cols = [m, m + 168, m + 228, m + 292]
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(MUTED)
    yy = y - 12
    for x, t in zip(cols, ["WAS WIR MESSEN", "DU", "PROFIS", "AMPEL"]):
        c.drawString(x, yy, t)
    yy -= 6
    metrics = {md["id"]: md for md in evaluation.get("metrics", [])}
    ratings = evaluation.get("session_ratings", {})
    values = evaluation.get("session_values", {})
    short_names = {"spine_angle": "Rückenwinkel (Ansprechen)", "spine_change": "Haltung halten",
                   "knee_flex": "Kniebeugung", "head_move": "Kopfbewegung", "hip_turn": "Hüftdrehung",
                   "shoulder_turn": "Schulterdrehung", "tempo_ratio": "Rhythmus (Tempo)"}
    row_h = 17.5
    pms = [s_.get("plus_minus", {}) for s_ in evaluation.get("swings", [])]
    pm_of = {k: sorted(p_[k] for p_ in pms if k in p_)[sum(k in p_ for p_ in pms) // 2] for k in ratings
             if any(k in p_ for p_ in pms)}
    for mid, r in ratings.items():
        yy -= row_h
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(m, yy - 4, m + tab_w, yy - 4)
        c.setFillColor(TXT)
        c.setFont("Helvetica", 9.5)
        c.drawString(cols[0], yy + 1, short_names.get(mid, metrics.get(mid, {}).get("short", mid)))
        c.setFont("Helvetica-Bold", 9.5)
        val = fmt(mid, values.get(mid))
        c.drawString(cols[1], yy + 1, val)
        pm = pm_of.get(mid)
        if pm is not None and values.get(mid) is not None:
            dec = metrics.get(mid, {}).get("decimals", 0)
            step = 0.5 * 10 ** -dec
            c.setFont("Helvetica", 7)
            c.setFillColor(MUTED)
            c.drawString(cols[1] + c.stringWidth(val, "Helvetica-Bold", 9.5) + 3, yy + 1,
                         "± " + f"{max(pm, step):.{max(dec, 1) if pm < 1 else dec}f}".replace(".", ","))
        c.setFont("Helvetica", 9.5)
        c.setFillColor(MUTED)
        c.drawString(cols[2], yy + 1, fmt(mid, r.get("pro")))
        c.setFillColor(RATING.get(r["rating"], RATING["na"]))
        c.circle(cols[3] + 5, yy + 4.5, 5, fill=1, stroke=0)
        c.setFillColor(TXT)
        c.setFont("Helvetica", 8.5)
        c.drawString(cols[3] + 14, yy + 1.5, RATING_WORD.get(r["rating"], "–"))
    if any(v is not None for v in pm_of.values()):
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(m, yy - 14, "± heißt: So stark schwankt der Wert, wenn man dasselbe Video noch einmal misst.")
        yy -= 8
    table_bottom = yy - 10

    # ---------------- Session-Chart ----------------
    chx, chw = m + tab_w + 22, W - 2 * m - tab_w - 22
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(chx, y, "Deine Session")
    swings = evaluation.get("swings", [])
    ch_top, ch_h = y - 18, (58 if role_model else 96)
    c.setFillColor(SOFT)
    c.roundRect(chx, ch_top - ch_h - 8, chw, ch_h + 8, 8, fill=1, stroke=0)
    if swings:
        nb = len(swings)
        bw = (chw - 20) / nb
        base = ch_top - ch_h + 4
        for i, s in enumerate(swings):
            v = s.get("score") or 0
            h = (ch_h - 14) * v / 100
            c.setFillColor(LABEL.get(s.get("label"), RATING["na"]))
            c.rect(chx + 10 + i * bw + bw * 0.15, base, max(1.5, bw * 0.7), h, fill=1, stroke=0)
        c.setStrokeColor(MUTED)
        c.line(chx + 8, base, chx + chw - 8, base)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    cnt = session.get("counts", {})
    c.drawString(chx, ch_top - ch_h - 22,
                 f"Good {cnt.get('Good', 0)} · Okay {cnt.get('Okay', 0)} · Poor {cnt.get('Poor', 0)} · "
                 f"Beste Serie {session.get('best_streak', 0)}")
    fl = session.get("first_vs_last", {})
    if fl.get("first") is not None:
        c.drawString(chx, ch_top - ch_h - 33, f"{fl['label'].capitalize()}: {fl['first']:.0f} → {fl['last']:.0f}")

    # ---------------- Vorbild (Körperbau-Match) ----------------
    if role_model:
        pro = role_model["pro"]
        bx_top = ch_top - ch_h - 42
        bh = 58
        c.setFillColor(HexColor("#EEF3FB"))
        c.roundRect(chx, bx_top - bh, chw, bh, 8, fill=1, stroke=0)
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", 7)
        c.drawString(chx + 9, bx_top - 12, f"DEIN VORBILD · {role_model['match']} % KÖRPERBAU-MATCH")
        c.setFillColor(TXT)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(chx + 9, bx_top - 26, pro["name"][:26])
        _draw_par(c, pro.get("summary", ""), chx + 9, bx_top - 31, chw - 18, size=6.8, color=MUTED, leading=8)

    # ---------------- Standbilder ----------------
    y = min(table_bottom, ch_top - ch_h - (104 if role_model else 40)) - 6
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 12)
    best = evaluation.get("best_swing")
    c.drawString(m, y, "So sieht dein Schwung aus" + (f" (Schwung #{best['index'] + 1})" if best and len(swings) > 1 else "")
                 + ("  – gespiegelt wie ein Rechtshänder" if mirrored and handedness == "left" else
                    "  – gespiegelt" if mirrored else ""))
    y -= 8
    gap = 10
    sw = (W - 2 * m - 2 * gap) / 3
    sh = sw * 4 / 3
    sh = min(sh, 212)
    for i, (label, jpg) in enumerate(stills[:3]):
        x = m + i * (sw + gap)
        img = ImageReader(io.BytesIO(jpg))
        iw, ih = img.getSize()
        s = min(sw / iw, sh / ih)
        dw, dh = iw * s, ih * s
        c.setFillColor(HexColor("#101418"))
        c.roundRect(x, y - sh, sw, sh, 8, fill=1, stroke=0)
        c.drawImage(img, x + (sw - dw) / 2, y - sh + (sh - dh) / 2, dw, dh)
        c.setFillColor(Color(0, 0, 0, alpha=0.6))
        c.roundRect(x + 6, y - 24, c.stringWidth(label, "Helvetica-Bold", 9) + 14, 17, 8, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 13, y - 19, label)
    y -= sh + 16

    # ---------------- Stärken & Fix ----------------
    colw = (W - 2 * m - 14) / 2
    box_h = 92
    c.setFillColor(HexColor("#EAF8F0"))
    c.roundRect(m, y - box_h, colw, box_h, 10, fill=1, stroke=0)
    c.setFillColor(HexColor("#FDF3E7"))
    c.roundRect(m + colw + 14, y - box_h, colw, box_h, 10, fill=1, stroke=0)
    c.setFillColor(HexColor("#1E8E4E"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(m + 12, y - 18, "Das kannst du schon richtig gut")
    yy = y - 26
    for s_ in fb.get("strengths", [])[:2]:
        yy -= _draw_par(c, f"<b>✓</b>&nbsp; {s_['text']}".replace("✓", "+"), m + 12, yy, colw - 24, size=9.5) + 5
    c.setFillColor(HexColor("#C0660F"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(m + colw + 26, y - 18, "Dein wichtigster Tipp")
    fix = fb.get("fix") or {}
    _draw_par(c, fix.get("text", ""), m + colw + 26, y - 28, colw - 24, size=10.5, bold=True)
    y -= box_h + 16

    # ---------------- Drills ----------------
    c.setFillColor(TXT)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(m, y, "Deine 3 Übungen für nächste Woche")
    y -= 8
    dw_ = (W - 2 * m - 2 * gap) / 3
    dh_ = 104
    for i, d in enumerate(fb.get("drills", [])[:3]):
        x = m + i * (dw_ + gap)
        c.setFillColor(SOFT)
        c.roundRect(x, y - dh_, dw_, dh_, 10, fill=1, stroke=0)
        c.setFillColor(acc)
        c.circle(x + 16, y - 16, 9, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(x + 16, y - 19.5, str(i + 1))
        _draw_par(c, d["name"], x + 30, y - 9, dw_ - 38, size=9.5, bold=True)
        hh = _draw_par(c, d["how"], x + 10, y - 30, dw_ - 20, size=7.8, color=MUTED, leading=9.6)
        del hh
        c.setFillColor(TXT)
        c.setFont("Helvetica-Bold", 8.3)
        c.drawString(x + 10, y - dh_ + 9, d["reps"][:46])
    y -= dh_ + 10

    # ---------------- Footer ----------------
    c.setStrokeColor(LINE)
    c.line(m, 40, W - m, 40)
    c.setFillColor(acc)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(m, 24, brand)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7.5)
    c.drawRightString(W - m, 26, "Erstellt mit Swing Lab · Werte sind Schätzungen aus einer Videoanalyse · "
                                 "keine medizinische Beratung")
    c.showPage()
    c.save()
    return buf.getvalue()
