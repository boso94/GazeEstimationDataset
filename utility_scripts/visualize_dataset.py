"""
visualize_dataset.py
--------------------
Script standalone (no Blender) per verificare visivamente il dataset CSV.

Per ogni riga del CSV genera un frame con:
  - Pallino verde per ogni landmark 2D
  - Freccia rossa per la direzione dello sguardo (proiettata in 2D)
  - Sfondo nero oppure, se disponibili, i render PNG corrispondenti

Dipendenze:  pip install matplotlib pandas Pillow
Uso:         python visualize_dataset.py
"""

import os
import re
import math
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

# ============================================================
#  CONFIGURAZIONE  –  modifica questi percorsi se necessario
# ============================================================

CSV_PATH    = "dataset_gaze.csv"

# Cartella in cui salvare i frame generati
OUTPUT_DIR  = "visualize_output"

# Cartella dei render PNG (opzionale).
# Se il file corrispondente alla riga non esiste, lo sfondo sarà nero.
# Lascia NONE per disabilitare completamente i background.
PNG_DIR     = None   # es. "/Users/thomas/Results/PNG"

# Lunghezza della freccia del gaze in pixel
ARROW_LEN   = 120

# Dimensione dei pallini landmark (punti matplotlib)
DOT_SIZE    = 18

# Mostra l'indice MediaPipe accanto a ogni landmark?
SHOW_LANDMARK_LABELS = True
LABEL_FONTSIZE       = 4    # riduci se i numeri si sovrappongono
LABEL_COLOR          = "#ffff00"

# Sottoinsieme di indici landmark da visualizzare (None = tutti)
LANDMARK_FILTER = {1, 9, 33, 133, 145, 159, 246, 263, 362, 374, 386, 468, 469, 470, 471, 472, 473, 474, 475, 476, 477}

# Salva un collage (griglia) riassuntivo oltre ai frame singoli?
SAVE_COLLAGE        = True
COLLAGE_COLS        = 8        # quante colonne nel collage
COLLAGE_THUMB_SIZE  = (240, 135)   # dimensione di ogni thumbnail nel collage

# ============================================================
#  FINE CONFIGURAZIONE
# ============================================================


def load_csv(path):
    df = pd.read_csv(path, sep=";")
    # Rimuove eventuali colonne vuote generate dal ';' finale
    df = df.loc[:, ~df.columns.str.fullmatch(r"\s*")]
    return df


def detect_landmark_columns(df):
    """
    Restituisce una lista di (idx_str, col_x, col_y) per ogni coppia di
    colonne landmark del tipo '{numero}_x' / '{numero}_y'.
    """
    x_cols = [c for c in df.columns if re.fullmatch(r"\d+_x", c)]
    pairs = []
    for col_x in x_cols:
        idx = col_x[:-2]           # rimuove '_x'
        col_y = idx + "_y"
        if col_y in df.columns:
            pairs.append((idx, col_x, col_y))
    return pairs


def find_png(row_index, png_dir):
    """
    Prova a trovare un PNG corrispondente alla riga.
    Strategie (in ordine):
      1) Cerca file il cui nome contiene f'pose{row_index}'
      2) Prende il file ordinato alfabeticamente all'indice row_index
    Ritorna il path completo o None.
    """
    if png_dir is None or not os.path.isdir(png_dir):
        return None
    files = sorted(f for f in os.listdir(png_dir) if f.lower().endswith(".png"))
    # Strategia 1: nome contenente l'indice
    for f in files:
        if f"pose{row_index}" in f or f"_{row_index}." in f:
            return os.path.join(png_dir, f)
    # Strategia 2: ordine posizionale
    if row_index < len(files):
        return os.path.join(png_dir, files[row_index])
    return None


def _draw_arrow(draw, x0, y0, x1, y1, color, width=2, head=12):
    """Disegna una freccia con PIL da (x0,y0) a (x1,y1)."""
    draw.line([x0, y0, x1, y1], fill=color, width=width)
    angle = math.atan2(y1 - y0, x1 - x0)
    spread = math.pi / 6
    for side in (+1, -1):
        ax = x1 - head * math.cos(angle - side * spread)
        ay = y1 - head * math.sin(angle - side * spread)
        draw.line([x1, y1, int(ax), int(ay)], fill=color, width=width)


def draw_frame(row, landmark_pairs, row_index, img_w, img_h):
    """
    Crea e ritorna un'immagine PIL centrata e zoomata sul bounding box dei landmark.
    """
    xs = [row[col_x] for (_, col_x, _) in landmark_pairs]
    ys = [row[col_y] for (_, _, col_y) in landmark_pairs]

    # Bounding box + margine 15%
    pad_x = (max(xs) - min(xs)) * 0.15 or 50
    pad_y = (max(ys) - min(ys)) * 0.15 or 50
    bx0 = max(0,     min(xs) - pad_x)
    bx1 = min(img_w, max(xs) + pad_x)
    by0 = max(0,     min(ys) - pad_y)
    by1 = min(img_h, max(ys) + pad_y)
    crop_w = bx1 - bx0
    crop_h = by1 - by0

    OUT_W = 1000
    OUT_H = int(OUT_W * crop_h / crop_w) if crop_w > 0 else 600
    sx = OUT_W / crop_w
    sy = OUT_H / crop_h

    def to_px(x, y):
        return (int((x - bx0) * sx), int((y - by0) * sy))

    # --- Sfondo ---
    png_path = find_png(row_index, PNG_DIR)
    if png_path:
        try:
            bg = Image.open(png_path).convert("RGB")
            # Crop alla regione del volto, poi scala all'output
            region = bg.crop((int(bx0), int(by0), int(bx1), int(by1)))
            img = region.resize((OUT_W, OUT_H), Image.LANCZOS)
        except Exception as e:
            print(f"  [warn] impossibile caricare {png_path}: {e}")
            img = Image.new("RGB", (OUT_W, OUT_H), (0, 0, 0))
    else:
        img = Image.new("RGB", (OUT_W, OUT_H), (0, 0, 0))

    draw = ImageDraw.Draw(img)

    # --- Landmark dots + etichette ---
    dot_r = max(3, int(DOT_SIZE ** 0.5))
    for (idx_str, col_x, col_y) in landmark_pairs:
        ox, oy = to_px(row[col_x], row[col_y])
        draw.ellipse([ox - dot_r, oy - dot_r, ox + dot_r, oy + dot_r],
                     fill=(0, 255, 136))
        if SHOW_LANDMARK_LABELS:
            draw.text((ox + dot_r + 1, oy - dot_r - 1), idx_str,
                      fill=(255, 255, 0))

    # --- Freccia gaze ---
    gaze_x = float(row["gaze_x"])
    gaze_y = float(row["gaze_y"])
    cx, cy = to_px(sum(xs) / len(xs), sum(ys) / len(ys))
    norm = math.sqrt(gaze_x ** 2 + gaze_y ** 2)
    if norm > 1e-6:
        arrow_px = int(ARROW_LEN * min(sx, sy))
        ex = cx + int((gaze_x / norm) * arrow_px)
        ey = cy + int((-gaze_y / norm) * arrow_px)   # Y flipped
        _draw_arrow(draw, cx, cy, ex, ey, color=(255, 68, 68), width=3, head=14)

    # --- Testo info ---
    gz = float(row.get("gaze_z", 0))
    info = f"row {row_index}  |  gaze ({gaze_x:+.3f}, {gaze_y:+.3f}, {gz:+.3f})"
    draw.text((8, 8), info, fill=(255, 255, 255))

    return img


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Carico CSV: {CSV_PATH}")
    df = load_csv(CSV_PATH)
    n_rows = len(df)
    print(f"  {n_rows} righe trovate")

    landmark_pairs = detect_landmark_columns(df)
    if LANDMARK_FILTER is not None:
        landmark_pairs = [(idx, cx, cy) for (idx, cx, cy) in landmark_pairs
                          if int(idx) in LANDMARK_FILTER]
    print(f"  {len(landmark_pairs)} coppie landmark selezionate: "
          f"{[p[0] for p in landmark_pairs]}")

    frame_paths = []

    for i, (_, row) in enumerate(df.iterrows()):
        img_w = int(float(row.get("width",  1920)))
        img_h = int(float(row.get("height", 1080)))

        img = draw_frame(row, landmark_pairs, i, img_w, img_h)

        out_path = os.path.join(OUTPUT_DIR, f"frame_{i:04d}.png")
        img.save(out_path)
        frame_paths.append(out_path)

        if (i + 1) % 10 == 0 or (i + 1) == n_rows:
            print(f"  {i + 1}/{n_rows} frame salvati")

    print(f"\nFrame salvati in: {OUTPUT_DIR}")

    # --- Collage riassuntivo ---
    if SAVE_COLLAGE and frame_paths:
        n     = len(frame_paths)
        cols  = min(COLLAGE_COLS, n)
        rows  = math.ceil(n / cols)
        tw, th = COLLAGE_THUMB_SIZE
        collage = Image.new("RGB", (cols * tw, rows * th), (20, 20, 20))

        for idx, fp in enumerate(frame_paths):
            r, c = divmod(idx, cols)
            thumb = Image.open(fp).convert("RGB").resize((tw, th), Image.LANCZOS)
            collage.paste(thumb, (c * tw, r * th))

        collage_path = os.path.join(OUTPUT_DIR, "collage.png")
        collage.save(collage_path)
        print(f"Collage salvato in: {collage_path}")


if __name__ == "__main__":
    main()
