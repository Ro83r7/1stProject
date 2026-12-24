# ShaftNet – eigenes Schläger-Modell

Kleines neuronales Netz (0,44 Mio. Parameter, 1,8 MB ONNX), das in jedem Bild Schlägerkopf, Austritt des Schafts aus
den Händen und die Schaftlinie findet. Es läuft in der App über OpenCV auf der CPU
(`backend/app/pipeline/objects/shaft_net.py`). Dieser Ordner wird nur zum **Nachtrainieren** gebraucht.

## Aufbau

- Encoder: MobileNetV2 (α = 0,5), vortrainierte Keras-Gewichte (ImageNet, Apache-2.0); leichter U-Net-Decoder.
- Eingabe 320 × 320 px um die Hände (± 0,8 Körperhöhen), Ausgabe drei Karten 80 × 80.

## Trainingsdaten

| Teil | Menge | Herkunft |
|---|---|---|
| Synthetisch | 26.000 Bilder | gezeichnete Schläger (Holz, Eisen, Bewegungsunschärfe, Verdeckung) auf 2.018 echten Personenfotos aus Open Images V7; als Golf markierte Fotos sind dort ausgeschlossen |
| Echt | 158 Training + 32 Prüfung | Golferfotos aus Open Images V7; Kopf und Griff von Hand geprüft bzw. korrigiert (`real_labels.json`) |
| Videos | 421 Training + 49 + 44 Prüfung | 56 Golfvideos von Flickr aus YFCC100M (AWS Open Data), nur CC BY 2.0 und CC BY-SA 2.0; Kopf von Hand geprüft bzw. korrigiert. Urheber, Seite und Lizenz je Video stehen in `video_labels.json` |

Bei den Videos sind Training und Prüfung nach Urheber getrennt: Wer in der Prüfung vorkommt, kommt im Training nicht
vor. `video_labels.py` lädt die Videos und schneidet die beschrifteten Bilder aus.

Open Images: Anmerkungen CC BY 4.0 (Google LLC), Fotos laut Datensatz CC BY 2.0. **Im Repo liegen keine Fotos und keine Videos**, nur die
Bild-IDs mit den Koordinaten im 400-px-Ausschnitt. Die Prüfclips, an denen der Schläger-Fehler in cm gemessen wird,
sind nicht im Training. Einschränkung: Die 32 Prüffotos stammen aus demselben Datensatz wie die Trainingsfotos, einzelne
Serien (gleicher Fotograf, gleicher Platz) können auf beide Teile verteilt sein.

## Ablauf (in einem Arbeitsordner)

```bash
pip install torch h5py opencv-python-headless mediapipe onnx
# Fotos nach oi/raw/<Typ>_<Bild-ID>.jpg laden (A/B = Golf, G = Personen ohne Golf),
# Golf-IDs nach oi/golf_val.csv und oi/golf_test.csv, Keras-Gewichte MobileNetV2 0.5 (no top) als mnv2_05.h5
T=/pfad/zu/swing-lab/tools/shaftnet
export POSE_MODEL=/pfad/zu/swing-lab/models/pose_landmarker_full.task
python $T/prep.py                 # Pose + Maske → crop/, crops.json
python $T/gen.py 130              # synthetische Bilder → syn/
python $T/recrop.py && python $T/labels.py          # echte Fotos → real_tr.pkl, real_va.pkl
python $T/train.py --it 1250 --out v1.pt
python $T/train.py --it 2500 --init v1_1250.pt --real real_tr.pkl --preal 0.4 --lr 1.5e-3 --out v2.pt
python $T/video_labels.py                           # Videos laden, Bilder ausschneiden → real_tr2.pkl, vid_va*.pkl
python $T/train.py --it 1750 --init v2_1250.pt --real real_tr2.pkl --rva real_va.pkl vid_va.pkl --preal 0.6 --lr 1.2e-3 --out v3.pt
python $T/train.py --it 1250 --init v3_500.pt --real real_tr2.pkl --rva real_va.pkl vid_va.pkl vid_va2.pkl --preal 0.65 --lr 1.2e-3 --out v4.pt
python $T/export.py v4_750.pt shaftnet.onnx         # → backend/app/pipeline/objects/
```

Eingebaut ist `v4_750.pt`. `train.py` sichert alle 250 Schritte eine eigene Datei. Der dritte Lauf (v3) wurde nach 500
Schritten beendet und kannte nur die 205 Videobilder der ersten Beschriftungsrunde; der vierte lief mit allen 421 weiter.

Schlägerkopf näher als 12 px (im 320-px-Ausschnitt, ohne Verfolgung):

| Prüfmenge | v2 (ohne Videos) | v4 (eingebaut) |
|---|---|---|
| 32 Fotos | 88 % | **94 %** |
| 49 Videobilder, fremde Urheber | 65 % | **80 %** |
| 44 weitere Videobilder derselben Urheber | 80 % | 82 % |

Zur Einordnung: Viele Markierungen sind geprüfte Vorschläge eines Netzes, bei den 49 Bildern von v2 (bevorzugt eher das
alte), bei den 44 von v3 (bevorzugt eher das neue). Unklare Bilder wurden weggelassen, ganz schwere Fälle fehlen also.
Das nachtrainierte Netz ist insgesamt sicherer. Deshalb gilt der Kopf in `club_track.py` jetzt erst ab 0,25 statt 0,16
als belegt, sonst würde am Top ein verdeckter Schläger gezeichnet.
