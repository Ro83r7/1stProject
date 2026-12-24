"""Schläger-Verfolgung, Pose-Ensemble, P-Positionen: geprüft an Bewegungen, deren Sollwerte bekannt sind."""
import numpy as np
import pytest

from app.pipeline.objects.club_track import SRC_GAP, SRC_HIDDEN, SRC_SEEN, track_club_net
from app.pipeline.objects.shaft_net import ClubCandidate, ShaftNet
from app.pipeline.pose.base import PoseSample, VideoMeta
from app.pipeline.pose.ensemble import merge
from app.pipeline.smoothing import rts_smooth
from app.pipeline.track import PoseTrack
from app.sports.base import Segment
from app.sports.golf import positions

FPS, W, H, BODY = 60.0, 1080, 1920, 900.0


def _swing(n=120):
    """Kopf läuft auf einem Kreis um ruhige Hände, erst langsam, dann schnell."""
    t = np.linspace(0, 1, n)
    ang = np.pi / 2 + 4.0 * t ** 2
    grip = np.tile([540.0, 1000.0], (n, 1))
    return grip, grip + 0.55 * BODY * np.stack([np.cos(ang), np.sin(ang)], 1)


def _cands(grip, head, noise=3.0, seed=0):
    r = np.random.default_rng(seed)
    return {f: [ClubCandidate(grip[f] + r.normal(0, noise, 2), head[f] + r.normal(0, noise, 2), .7, .7, .7)]
            for f in range(len(grip))}


def _err(club, head):
    return np.linalg.norm(club[:, 2:] * [W, H] - head, axis=1) / BODY


def test_club_follows_head_and_ignores_false_hits():
    grip, head = _swing()
    c = _cands(grip, head)
    for f in range(5, 115, 11):          # falscher Treffer, sogar mit höherer Sicherheit als der echte
        c[f].insert(0, ClubCandidate(grip[f], grip[f] - (head[f] - grip[f]), .8, .8, .8))
    club, src, info = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 119)])
    assert not info["fallback"]
    assert np.nanmax(_err(club, head)) < 0.03
    assert (src == SRC_SEEN).all()


def test_club_gap_short_is_estimated_long_stays_empty():
    grip, head = _swing()
    c = _cands(grip, head)
    for f in [*range(20, 27), *range(50, 85)]:
        c[f] = []
    club, src, _ = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 119)])
    assert (src[22:25] == SRC_GAP).all() and _err(club, head)[22:25].max() < 0.05
    assert np.isnan(club[55:80]).all()                      # lange Lücke: nichts erfunden
    assert not np.isin(src[55:80], [SRC_SEEN, SRC_GAP]).any()


def test_club_guess_without_clear_head_is_not_called_seen():
    """Verdeckter Schläger: Das Netz rät eine Stelle mit kaum Kopf-Sicherheit → nicht als gesehen ausgeben."""
    grip, head = _swing()
    c = _cands(grip, head)
    for f in range(5, 30):
        c[f] = [ClubCandidate(grip[f], head[f], .08, .25, .4)]
    c[60] = [ClubCandidate(grip[60], head[60], .08, .25, .4)]      # einzelner schwacher Treffer passt zur Bewegung
    club, src, info = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 119)])
    assert info["hidden_removed"] == 25
    assert not (src[8:27] == SRC_SEEN).any()
    assert src[60] == SRC_SEEN


def test_club_head_sits_at_end_of_shaft(monkeypatch):
    """Verwischter Schläger: Der „Kopf“ rutscht den Schaft hinunter, dahinter geht der Schaft klar weiter."""
    from app.pipeline.objects import club_track
    grip, head = _swing()

    def worst():
        c = _cands(grip, head)
        for f in range(60, 72):
            end = c[f][0]
            c[f] = [ClubCandidate(end.grip, end.grip + (end.head - end.grip) * (1 - (f - 59) * .05), .5, .7, .8),
                    ClubCandidate(end.grip, end.head, .3, .7, .7)]
        club, _, _ = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 119)])
        return np.nanmax(_err(club, head)[60:72])

    assert worst() < 0.05
    monkeypatch.setattr(club_track, "MID_SHAFT_COST", 0.0)       # Gegenprobe: ohne die Regel ginge es schief
    assert worst() > 0.10


def test_club_fast_gap_is_not_guessed():
    grip, head = _swing(60)                                        # doppelt so schnell
    c = _cands(grip, head)
    for f in range(45, 54):
        c[f] = []
    club, src, _ = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 59)])
    assert np.isnan(club[47:52]).all()


def test_club_reports_fallback_when_hardly_seen():
    grip, head = _swing()
    c = {f: v for f, v in _cands(grip, head).items() if f % 12 == 0}
    club, _, info = track_club_net(c, grip, BODY, FPS, (W, H), [(0, 119)])
    assert club is None and info["fallback"]


@pytest.mark.skipif(not ShaftNet.available(), reason="Netzdatei fehlt")
def test_shaftnet_finds_drawn_club():
    import cv2
    img = np.full((800, 800, 3), (70, 130, 80), np.uint8)
    grip, head = np.array([400, 330]), np.array([520, 610])
    cv2.line(img, (380, 200), tuple(grip.tolist()), (150, 170, 210), 26, cv2.LINE_AA)       # Arm
    cv2.circle(img, tuple(grip.tolist()), 16, (150, 170, 210), -1, cv2.LINE_AA)             # Hände
    cv2.line(img, tuple(grip.tolist()), tuple(head.tolist()), (215, 215, 215), 4, cv2.LINE_AA)
    cv2.ellipse(img, tuple(head.tolist()), (17, 11), 20, 0, 360, (25, 25, 25), -1, cv2.LINE_AA)
    c = ShaftNet().detect(img, np.array([400.0, 330.0]), 480.0)
    assert c and np.linalg.norm(c[0].head - head) < 0.05 * 480


def _sample(shift=0.0, swap=False):
    lm = np.zeros((33, 4), np.float32)
    lm[:, 0] = np.where(np.arange(33) % 2 == 1, 0.3, 0.7) + shift
    lm[:, 1] = np.linspace(0.1, 0.9, 33)
    lm[:, 3] = 1.0
    if swap:
        i = np.arange(11, 33)
        lm[i] = lm[np.where(i % 2 == 1, i + 1, i - 1)]
    return PoseSample(lm, np.zeros((33, 3), np.float32))


def test_ensemble_outvotes_one_wrong_pass_and_reports_spread():
    ref = _sample()
    bad = _sample()
    bad.lm[15, :2] = [0.9, 0.2]                              # ein Durchlauf setzt das Handgelenk völlig falsch
    m = merge([ref, _sample(0.004), bad], 0.5)
    assert np.linalg.norm(m.lm[15, :2] - ref.lm[15, :2]) < 0.02
    assert m.spread[15] > 5 * m.spread[27]


def test_ensemble_aligns_swapped_sides_and_handles_missing():
    ref = _sample()
    m = merge([ref, _sample(swap=True), None], 0.5)
    assert np.allclose(m.lm[11:, 0], ref.lm[11:, 0], atol=0.01)
    assert merge([None, None], 0.5) is None


def test_rts_accepts_process_noise_per_frame():
    rng = np.random.default_rng(2)
    z = rng.normal(0, 0.1, (100, 1))
    q = np.full((100, 1), 1e1)
    q[50:] = 1e8                                             # zweite Hälfte: Messung folgen
    out = rts_smooth(z, np.full((100, 1), 0.1), q, 1 / 60, 5, gate=np.inf)
    assert np.abs(np.diff(out[5:45, 0], 2)).mean() < 0.2 * np.abs(np.diff(out[55:95, 0], 2)).mean()


def test_spread_and_hidden_club_survive_roundtrip():
    tr = PoseTrack.empty(VideoMeta(FPS, 30, W, H))
    tr.spread[3, 15] = 0.02
    tr.club[:] = 0.5
    tr.club_src[:] = SRC_SEEN
    tr.club[10:13], tr.club_src[10:13] = np.nan, SRC_HIDDEN
    back = PoseTrack.from_bytes(tr.to_bytes()) if hasattr(tr, "to_bytes") else tr
    assert back.spread[3, 15] == pytest.approx(0.02)
    club = back.filled().club
    assert np.isnan(club[10:13]).all()                       # verdeckt bleibt leer, obwohl die Lücke kurz ist
    assert np.isfinite(club[13:]).all()


def test_p_positions_hit_known_times():
    n = 200
    tr = PoseTrack.empty(VideoMeta(FPS, n, W, H))
    e = dict(address=20, takeaway=30, top=100, impact=130, finish=180)
    knots = [0, 30, 100, 130, 180, n - 1]
    arm = np.interp(np.arange(n), knots, [-80, -80, 60, -80, 70, 70])         # Armwinkel über der Waagerechten (°)
    shaft = np.interp(np.arange(n), knots, [-88, -88, 140, -88, 100, 100])
    tr.lm[:, :, :2] = 0.5
    px = lambda a, r: np.stack([np.cos(np.radians(a)), -np.sin(np.radians(a))], 1) * r / np.array([W, H])  # noqa: E731
    tr.lm[:, 15, :2] = tr.lm[:, 11, :2] + px(arm, 300)
    tr.club[:, :2] = tr.lm[:, 15, :2]
    tr.club[:, 2:] = tr.club[:, :2] + px(shaft, 500)
    tr.club_src[:] = SRC_SEEN
    seg = Segment(1, "full_swing", e) if "kind" in Segment.__dataclass_fields__ else Segment(1, e)
    seg.fine = {"impact": 130.4}
    P = positions.find(tr, seg)
    assert list(P) == positions.ORDER
    truth = {"P2": 30 + 70 * 88 / 228, "P3": 30 + 70 * 80 / 140, "P5": 100 + 30 * 60 / 140,
             "P6": 100 + 30 * 140 / 228, "P8": 130 + 50 * 88 / 188, "P9": 130 + 50 * 80 / 150}
    for k, v in truth.items():
        assert P[k]["t"] * FPS == pytest.approx(v, abs=0.6), k
    assert P["P7"]["t"] == pytest.approx(130.4 / FPS, abs=0.001)
    tr.club_src[:] = 1                                       # nur Heuristik → keine Schaft-Positionen behaupten
    assert not {"P2", "P6", "P8"} & set(positions.find(tr, seg))
