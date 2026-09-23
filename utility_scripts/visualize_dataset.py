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
import matplotlib
matplotlib.use("Agg")          # rendering senza display
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from PIL import Image

# ============================================================
#  CONFIGURAZIONE  –  modifica questi percorsi se necessario
# ============================================================

CSV_PATH    = "../dataset_gaze_postfix.csv"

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


def draw_frame(row, landmark_pairs, row_index, img_w, img_h):
    """
    Crea e ritorna una figura matplotlib per una riga del CSV.
    """
    fig, ax = plt.subplots(figsize=(img_w / 100, img_h / 100), dpi=100)
    ax.set_xlim(0, img_w)
    ax.set_ylim(img_h, 0)          # asse Y verso il basso (coords immagine)
    ax.set_aspect("equal")
    ax.axis("off")

    # --- Sfondo: PNG render o nero ---
    png_path = find_png(row_index, PNG_DIR)
    if png_path:
        try:
            bg = Image.open(png_path).convert("RGB")
            ax.imshow(bg, extent=[0, img_w, img_h, 0], aspect="auto", zorder=0)
        except Exception as e:
            print(f"  [warn] impossibile caricare {png_path}: {e}")
            ax.set_facecolor("black")
    else:
        ax.set_facecolor("black")
    fig.patch.set_facecolor("black")

    # --- Landmark dots ---
    xs = [row[col_x] for (_, col_x, _) in landmark_pairs]
    ys = [row[col_y] for (_, _, col_y) in landmark_pairs]
    ax.scatter(xs, ys, s=DOT_SIZE, c="#00ff88", linewidths=0,
               zorder=3, label="Landmarks")

    # --- Gaze arrow ---
    # Il vettore gaze è in spazio camera: +X destra, +Y su, +Z verso la cam.
    # In coordinate immagine Y è invertito → usiamo (gaze_x, -gaze_y).
    gaze_x = float(row["gaze_x"])
    gaze_y = float(row["gaze_y"])

    # Origine: centroide dei landmark
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)

    # Normalizza la componente 2D (potrebbero già esserlo, ma per sicurezza)
    norm = math.sqrt(gaze_x**2 + gaze_y**2)
    if norm > 1e-6:
        dx = (gaze_x / norm) * ARROW_LEN
        dy = (-gaze_y / norm) * ARROW_LEN    # Y flipped
    else:
        dx, dy = 0, 0

    ax.annotate(
        "",
        xy=(cx + dx, cy + dy),
        xytext=(cx, cy),
        arrowprops=dict(
            arrowstyle="-|>",
            color="#ff4444",
            lw=2,
            mutation_scale=18
        ),
        zorder=4
    )

    # --- Testo info ---
    gz = float(row.get("gaze_z", 0))
    info = (f"row {row_index}  |  "
            f"gaze ({gaze_x:+.3f}, {gaze_y:+.3f}, {gz:+.3f})")
    ax.text(8, 20, info, color="white", fontsize=7,
            bbox=dict(facecolor="black", alpha=0.5, pad=2), zorder=5)

    fig.tight_layout(pad=0)
    return fig


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Carico CSV: {CSV_PATH}")
    df = load_csv(CSV_PATH)
    n_rows = len(df)
    print(f"  {n_rows} righe trovate")

    landmark_pairs = detect_landmark_columns(df)
    print(f"  {len(landmark_pairs)} coppie landmark rilevate: "
          f"{[p[0] for p in landmark_pairs[:5]]}{'...' if len(landmark_pairs) > 5 else ''}")

    frame_paths = []

    for i, (_, row) in enumerate(df.iterrows()):
        img_w = int(float(row.get("width",  1920)))
        img_h = int(float(row.get("height", 1080)))

        fig = draw_frame(row, landmark_pairs, i, img_w, img_h)

        out_path = os.path.join(OUTPUT_DIR, f"frame_{i:04d}.png")
        fig.savefig(out_path, dpi=100, bbox_inches="tight",
                    facecolor=fig.get_facecolor())
        plt.close(fig)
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
