# Gaze Dataset Creator

Addon per Blender che genera **dataset sintetici per la stima dello sguardo** (*gaze estimation*).

Un manichino 3D (MetaHuman oppure MB-Lab) viene messo in posa con diverse rotazioni della testa e direzioni dello sguardo e osservato da più camere. Per ogni combinazione l'addon registra in un CSV:

- la direzione dello sguardo nello spazio della camera;
- la posa della testa (rotazione e traslazione) rispetto alla camera;
- i parametri intrinseci della camera;
- le coordinate 2D in pixel dei landmark facciali, con gli indici di [MediaPipe Face Mesh](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker).

Le annotazioni sono esatte per costruzione, perché calcolate dalla geometria della scena, e il numero di combinazioni è limitato solo dal tempo di calcolo.

## Caratteristiche

- **Multi-vista.** Ogni posa (testa + sguardo) viene calcolata una volta sola e proiettata su tutte le camere: 25 posizioni su una sfera attorno al volto, oppure una sola camera fissa.
- **Generazione parallela.** Il lavoro viene distribuito su più processi Blender in background, uno per core. Sul pannello si sceglie il numero di core; il massimo dipende dalla macchina.
- **Pausa e ripresa.** Una generazione si può mettere in pausa e riprendere dal punto in cui si era fermata, anche dopo giorni, dopo aver chiuso Blender o dopo un crash.
- **Modalità headless.** La generazione si lancia da terminale senza interfaccia grafica, per esempio su un server o una VM con molti core.
- **Riproducibilità.** Ogni run ha un *seed* registrato nel suo manifest. Stesse impostazioni, stessa scena e stesso seed producono lo stesso CSV, identico byte per byte, qualunque sia il numero di core usati e anche se la generazione è stata interrotta e ripresa.
- **Render opzionali.** Si possono salvare anche le immagini PNG (EEVEE) corrispondenti alle pose.

## Requisiti

- **Blender 5.1** o successivo.
- Per i personaggi **MetaHuman**: l'estensione **`character_dna`**, installata e abilitata. Gestisce la deformazione del volto (RigLogic): senza di essa gli occhi non si muovono e l'addon si ferma con un errore esplicito.
- Per i personaggi **MB-Lab**: [CharMorph](https://github.com/Upliner/CharMorph) (testato con la 0.4.0) e l'addon **Rigify** abilitato (*Edit → Preferences → Add-ons → Rigify*).

## Struttura del repository

```
Gaze Dataset Creator/      l'addon (la cartella da installare in Blender)
  __init__.py              pannello, operatori e proprietà dell'interfaccia
  config.py                indici dei vertici e parametri dei rig per ogni personaggio
  setup.py                 preparazione della scena (vertex group, sfera, camera, luci)
  runAnalysis.py           calcolo delle pose e delle righe del CSV
  runstore.py              cartella della run: manifest, unità di lavoro, CSV finale
  orchestrator.py          avvio e controllo dei processi worker
  worker.py                processo worker (Blender in background)
  run_headless.py          generazione da terminale
  intrinsic_matrix.py      parametri intrinseci della camera
utility_scripts/           script di supporto (verifica visiva del dataset, indici dei landmark)
```

## Installazione

1. Crea lo zip dell'addon dalla cartella del repository:

   ```bash
   zip -r gaze_dataset_creator.zip "Gaze Dataset Creator" -x "*/__pycache__/*" "*/.DS_Store"
   ```

   Su Windows: tasto destro sulla cartella `Gaze Dataset Creator` → *Comprimi in file ZIP*.

2. In Blender: **Edit → Preferences → Add-ons → Install from Disk** e scegli lo zip. Se è installata una versione precedente, disattivala e rimuovila prima.
3. Il pannello compare in **Vista 3D → Sidebar (tasto N) → Gaze Dataset Creator**.

Per l'installazione da riga di comando, senza interfaccia, vedi [Installazione su un server](#installazione-su-un-server-senza-interfaccia).

## Preparazione della scena

### Personaggi supportati

Nel campo **Mesh** del pannello va indicato:

| Personaggio | Valore del campo *Mesh* | Oggetti attesi nella scena |
|---|---|---|
| **MetaHuman** | `<nome>_head_lod0_mesh`, per esempio `Ada_head_lod0_mesh` | mesh `<nome>_head_lod0_mesh`, `<nome>_eyeLeft_lod0_mesh`, `<nome>_eyeRight_lod0_mesh`; armature `<nome>_face_gui` (con l'osso `CTRL_C_eye`) e `<nome>_body_rig` (con l'osso `head`) |
| **MB-Lab** | `mb_male` oppure `mb_female` | mesh `mb_male`/`mb_female` e armatura `<nome>_rig` (ossa `eyes` e `head`) |

Per aggiungere un nuovo tipo di personaggio bisogna aggiungere un `case` a tutte le funzioni `load*` di `config.py` e la creazione dei vertex group in `setup.py` (`setupCharacter`).

**MetaHuman.** Il personaggio dev'essere gestito da `character_dna`, che deve averne registrato il *rig instance*. Se la generazione segnala *"character_dna rig instance not found"*, seleziona `<nome>_face_gui` nella vista 3D, entra una volta in Pose Mode e riprova.

**MB-Lab (CharMorph).**
- Scegli la base "MB-Lab male" o "MB-Lab female" e clicca *Import character*.
- Imposta a piacimento *Type*, *Presets*, *Age*, *Mass* e *Tone* nella scheda *Morphing*. La scheda *Randomize* serve a variare i parametri.
- Nella scheda *Rig*, verifica che sia selezionato *Tweaked*.
- Nella scheda *Finalization*:
  - imposta *Apply morphs* su *Full apply* e *Expressions* su *Character*;
  - spunta *Smooth morphing*;
  - clicca *Finalize*.

### Pulsanti di setup

Una volta per ogni scena, nella sezione **Setup** del pannello e in quest'ordine:

1. **Setup Character.** Crea sulle mesh i vertex group dei landmark, degli occhi e delle pupille, poi sposta l'origine della mesh della testa al centro del volto.
2. **Setup Sphere.** Crea l'oggetto `SferaCamere`, con le 25 posizioni delle camere (gruppo `PosizioniCamera`) e la posizione della camera fissa (gruppo `FixedCamera`).
3. **Setup Camera.** Aggiunge alla camera `Camera` un vincolo *Track To* verso il volto, imposta la focale a 100 mm e, se la scena non ha una camera attiva, rende attiva `Camera`.
4. **Setup Lights.** ⚠️ Elimina tutte le luci della scena e crea due luci puntiformi.

La scena deve avere una **camera attiva**. Se manca, la generazione si ferma con un messaggio che spiega come impostarla (Ctrl+Numpad0).

## Generazione dal pannello

### Parametri

| Parametro | Significato |
|---|---|
| **Gaze columns / rows** | Griglia delle direzioni dello sguardo: *columns* × *rows* posizioni del controllo degli occhi per ogni posa della testa (default 24 × 18 = 432) |
| **Uniform Gaze Sampling** | Invece della griglia, *columns* × *rows* direzioni estratte a caso in modo uniforme |
| **Gaze rand. (Grid)** | Variazione casuale delle posizioni della griglia (frazione, 0 = nessuna) |
| **Yaw / Pitch Range** | Ampiezza in gradi delle rotazioni della testa (default 80°, cioè da −40° a +40°) |
| **Yaw / Pitch steps** | Numero di rotazioni per asse (default 10 × 10 = 100 pose della testa) |
| **Head rand.** | Variazione casuale delle rotazioni della testa (frazione) |
| **Fixed camera** | Usa una sola camera invece delle 25 posizioni sulla sfera |
| **Render** | Salva anche i PNG. Con **Pre-pose Rendering** viene fatto un render per camera e posa della testa; senza, un render per ogni combinazione |
| **Workers** | Processi paralleli (core) da usare; vedi sotto |

Il numero di righe del CSV è *camere × pose della testa × direzioni dello sguardo*. Con i valori di default e le 25 camere: 25 × 100 × 432 = **1.080.000 righe**, circa 1,4 GB con un MetaHuman.

Con la randomizzazione attiva, **tutte le camere vedono le stesse pose**: ogni posa casuale viene ripresa da tutte le posizioni (dataset multi-vista).

### Workers (core)

Il menù **Workers** va da 1 al numero di CPU della macchina. Il valore consigliato è segnato come *(recommended)*:
- sui Mac con processore Apple, il numero di core *performance*;
- altrove, metà delle CPU logiche, che sui processori x86 corrisponde di solito ai core fisici.

Con **Render** attivo si usa sempre un solo worker. Se i worker scelti rischiano di non stare nella memoria disponibile (circa 0,5 GB l'uno con un MetaHuman), compare un avviso.

### Avvio, pausa e ripresa

- **Generate Dataset** avvia una nuova run. **Blender resta utilizzabile** durante la generazione, e il pannello mostra:
  - la barra di avanzamento con il tempo stimato;
  - **Pause:** i worker si fermano dopo l'unità di lavoro in corso, e la run resta riprendibile;
  - **Stop now:** i worker vengono terminati subito; le unità che stavano calcolando verranno ricalcolate alla ripresa;
  - **Open folder:** apre la cartella della run.
- Le run non completate compaiono nel riquadro **Incomplete runs**, con la percentuale e il pulsante **Resume**. Una run si può riprendere solo con **le stesse impostazioni e la stessa scena** (camera, risoluzione, posizioni delle camere, geometria del personaggio, versione dell'addon). Se qualcosa è cambiato, il pulsante diventa *Settings differ* e cliccandolo vedi cosa è cambiato, per esempio `setting 'yaw_cols': 10 -> 12`.
- Se chiudi Blender durante una run, i worker si fermano dopo l'unità in corso e la run resta riprendibile.

**Non serve salvare il `.blend` prima di generare**, basta che sia stato salvato almeno una volta: i risultati vengono scritti accanto al file. A ogni avvio o ripresa l'addon salva una copia della scena nella cartella della run (`scene.blend`) e i worker usano quella. Il file su cui stai lavorando non viene modificato.

## Generazione headless (da terminale)

La generazione si può lanciare senza interfaccia grafica, per esempio su un server con molti core. Le impostazioni sono quelle **salvate nel pannello del `.blend`**, quindi prepara e salva la scena in Blender come al solito, poi lancia:

```bash
blender -b scena.blend --python-exit-code 1 --python "<cartella addon>/run_headless.py" -- --new --workers 8
```

- `-b` avvia Blender in background, senza interfaccia.
- `--python-exit-code 1` fa uscire Blender con codice 1 se lo script incontra un errore; senza, Blender esce sempre con 0.
- Gli argomenti dopo `--` sono quelli di `run_headless.py`.

### Opzioni

| Opzione | Significato |
|---|---|
| `--new` | Avvia una nuova run |
| `--resume` | Riprende la run incompleta più recente con le stesse impostazioni e la stessa scena. Se non ce n'è una compatibile, spiega cosa è diverso |
| `--workers N` | Numero di processi paralleli. Default: core performance sui Mac Apple, metà delle CPU altrove |
| `--results-dir CARTELLA` | Dove creare le run (default: cartella `Results` accanto al `.blend`) |

È obbligatorio indicare **esattamente uno** tra `--new` e `--resume`: la scelta tra ricominciare e riprendere è sempre esplicita. Con `--new`, se esiste già una run incompleta compatibile, viene segnalato (*"use --resume to continue it instead"*), ma si avvia comunque una nuova run.

Per vedere l'aiuto completo:

```bash
blender -b scena.blend --python "<cartella addon>/run_headless.py" -- --help
```

### Dove si trovano `blender` e `run_headless.py`

`<cartella addon>` è la cartella in cui Blender ha installato l'addon. In alternativa puoi usare la cartella `Gaze Dataset Creator` di questo repository: lo script usa sempre il codice che si trova accanto a lui. L'addon deve comunque essere installato e abilitato, perché serve a leggere le impostazioni del pannello dal `.blend`.

| Sistema | Eseguibile di Blender | Cartella dell'addon installato |
|---|---|---|
| macOS | `/Applications/Blender.app/Contents/MacOS/Blender` | `~/Library/Application Support/Blender/5.1/scripts/addons/Gaze Dataset Creator` |
| Windows | `C:\Program Files\Blender Foundation\Blender 5.1\blender.exe` | `%APPDATA%\Blender Foundation\Blender\5.1\scripts\addons\Gaze Dataset Creator` |
| Linux | `blender` nella cartella in cui hai estratto l'archivio | `~/.config/blender/5.1/scripts/addons/Gaze Dataset Creator` |

### Esempi

**macOS**

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b ~/progetti/ada.blend --python-exit-code 1 --python ~/"Library/Application Support/Blender/5.1/scripts/addons/Gaze Dataset Creator/run_headless.py" -- --new --workers 8
```

**Windows** (PowerShell)

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.1\blender.exe" -b "D:\progetti\ada.blend" --python-exit-code 1 --python "$env:APPDATA\Blender Foundation\Blender\5.1\scripts\addons\Gaze Dataset Creator\run_headless.py" -- --new --workers 8
```

**Linux**

```bash
~/blender-5.1.1-linux-x64/blender -b ~/progetti/ada.blend --python-exit-code 1 --python ~/.config/blender/5.1/scripts/addons/"Gaze Dataset Creator"/run_headless.py -- --new --workers 32
```

Per **riprendere** una run interrotta si usa lo stesso comando con `--resume` al posto di `--new`. Il numero di worker può essere diverso da quello della sessione precedente.

### Avanzamento, pausa e log

Durante la generazione il terminale mostra l'avanzamento:

```
[Gaze Dataset Creator] 1800/1800 units to compute with 8 worker(s). Logs: .../Results/20261008-111112_a7130aed/logs
  412/1800 units (22.9%), elapsed 1m02s, ETA 3m29s
```

- **Ctrl+C** mette in pausa: i worker finiscono l'unità in corso e si fermano. Un secondo Ctrl+C li termina subito. In entrambi i casi la run si riprende con `--resume`.
- **Pausa senza terminale:** crea un file vuoto chiamato `STOP` nella cartella della run. I worker si fermano dopo l'unità in corso, proprio come con Ctrl+C. È il modo più semplice quando la generazione gira in background, e funziona su tutti i sistemi.
- Ogni worker scrive il proprio log in `logs/worker_<n>.log`, nella cartella della run. Se un worker si blocca per un errore, il terminale mostra le ultime righe del suo log.

**Codici di uscita**:

| Codice | Significato |
|---|---|
| `0` | Run completata: il CSV finale è pronto |
| `1` | Errore dello script (con `--python-exit-code 1`), per esempio scena non valida |
| `2` | Argomenti non validi, oppure `--resume` senza una run compatibile da riprendere |
| `3` | Run interrotta (pausa, worker terminati o in errore): si riprende con `--resume` |

### Run lunghe su un server

Per non legare la generazione alla sessione SSH, lanciala dentro `tmux` (o `screen`), oppure con `nohup` redirigendo l'output su un file:

```bash
nohup blender -b ada.blend --python-exit-code 1 --python ~/.config/blender/5.1/scripts/addons/"Gaze Dataset Creator"/run_headless.py -- --new --workers 32 > generazione.log 2>&1 &
tail -f generazione.log
```

L'avanzamento viene scritto nel log riga per riga. Per mettere in pausa una generazione lanciata con `nohup`:
- `kill -INT <pid>`, equivalente a Ctrl+C;
- oppure crea il file `STOP` nella cartella della run.

### Installazione su un server senza interfaccia

Su un server o una VM Linux non serve un desktop: basta estrarre l'archivio di Blender per Linux. L'eseguibile richiede comunque alcune librerie grafiche di sistema anche in modalità `-b` (per esempio `libGL`, `libX11`, `libXi`, `libXrender`, `libxkbcommon`, `libSM`), da installare con il gestore di pacchetti della distribuzione.

Addon ed estensione si installano da riga di comando:

```bash
# Gaze Dataset Creator (zip creato come in "Installazione")
blender -b --python-expr "import bpy; bpy.ops.preferences.addon_install(filepath='/percorso/gaze_dataset_creator.zip', enable_on_install=True); bpy.ops.wm.save_userpref()"

# character_dna (estensione, solo per i MetaHuman)
blender -c extension install-file -r user_default -e /percorso/character_dna.zip
```

Per verificare che l'addon sia attivo:

```bash
blender -b --python-expr "import addon_utils; print(addon_utils.check('Gaze Dataset Creator'))"
```

Deve stampare `(True, True)`.

> ⚠️ **Spostare una scena MetaHuman su un'altra macchina richiede attenzione.** Il rig instance di `character_dna` contiene i percorsi **assoluti** dei file `head.dna` e `body.dna`, e il `.blend` collega la libreria `face_board.blend` dalla cartella dell'estensione con un percorso assoluto. *File → External Data → Pack Resources* **non** include questi file. Sulla macchina di destinazione vanno copiati i `.dna` e i percorsi vanno aggiornati. Questo scenario non è ancora stato verificato: vedi [Limitazioni note](#limitazioni-note).

## Output

Ogni generazione crea una cartella propria in `Results/`, accanto al `.blend` (o in `--results-dir`):

```
Results/
  20261008-111112_a7130aed/        <data-ora>_<impronta di impostazioni e scena>
    dataset_gaze.csv               il dataset (presente quando la run è completa)
    manifest.json                  impostazioni, seed, descrizione della scena, sessioni
    scene.blend                    copia della scena usata dai worker
    logs/worker_<n>.log            log dei worker
    PNG/                           render (solo con Render attivo)
    units/                         unità di lavoro completate (rimosse a run completata)
```

I render si chiamano `cam<c>_head<h>.png` (pre-pose) oppure `cam<c>_head<h>_pose<i>.png`.

### Colonne del CSV

Il separatore è `;` e ogni riga è una combinazione *camera × posa della testa × direzione dello sguardo*. Le righe sono ordinate per camera, poi per posa della testa, poi per direzione dello sguardo.

| Colonne | Contenuto |
|---|---|
| `gaze_x`, `gaze_y`, `gaze_z` | Direzione dello sguardo (vettore unitario, media dei due occhi) nello spazio della camera. Convenzione di Blender: X a destra, Y in alto, la camera guarda verso −Z |
| `head_tvec_x/y/z` | Posizione dell'osso della testa nello spazio della camera (unità di Blender, cioè metri) |
| `width`, `height` | Risoluzione dell'immagine in pixel |
| `fx`, `fy`, `cx`, `cy` | Parametri intrinseci della camera in pixel |
| `head_mat_1` … `head_mat_9` | Rotazione della testa nello spazio della camera: matrice 3×3 per colonne (colonna 1, poi 2, poi 3) |
| `<indice>_x`, `<indice>_y` | Coordinate in pixel di ogni landmark, origine in alto a sinistra. `<indice>` è l'indice MediaPipe Face Mesh; 468–477 sono i punti delle iridi |

Impostando `USE_MAT_REPRESENTATION = False` in `runAnalysis.py`, la rotazione della testa viene scritta come quaternione (`head_qw`, `head_qx`, `head_qy`, `head_qz`) invece che come matrice.

### Riproducibilità

Il seed di ogni run viene estratto a caso e salvato in `manifest.json`. Con le stesse impostazioni, la stessa scena e lo stesso seed, il CSV è identico byte per byte, indipendentemente dal numero di worker e dalle interruzioni. Con la randomizzazione a 0 il risultato non dipende dal seed.

## Prestazioni

Misurate su un MacBook Pro M4 Pro (8 core performance + 4 efficiency), con il MetaHuman Ada, 25 camere e 1000 unità di lavoro (300.000 righe). Il tempo comprende l'avvio dei processi e la scrittura del CSV finale.

| Worker | 1 | 2 | 4 | 8 | 10 | 12 |
|---|---|---|---|---|---|---|
| Tempo | 327 s | 176 s | 92 s | 62 s | 55 s | 52 s |
| Accelerazione | 1× | 1,9× | 3,6× | 5,3× | 5,9× | 6,3× |

Ogni worker occupa circa 450 MB di RAM. Calcolare una posa costa molto più che proiettarla, quindi il tempo dipende soprattutto dal numero di pose (teste × sguardi) e poco dal numero di camere.

## Script di utilità

- **`utility_scripts/visualize_dataset.py`**: verifica visiva del dataset fuori da Blender (`pip install matplotlib pandas Pillow`). Per ogni riga disegna i landmark e la freccia dello sguardo, opzionalmente sopra i render PNG, e crea un collage riassuntivo. I percorsi (`CSV_PATH`, `OUTPUT_DIR`, `PNG_DIR`) si impostano in cima al file. Si lancia con `python visualize_dataset.py`.
- **`utility_scripts/landmark_metahuman`**, **`vertexGroups.txt`**: elenchi di indici di vertici e landmark usati per costruire `config.py`.
- **`utility_scripts/checkCentri.py`**, **`head_rotation.py`**, **`printer.py`**: piccoli script da eseguire nell'editor di testo di Blender per controllare vertex group e rotazioni della testa.

## Limitazioni note

- **Spostare una scena MetaHuman su un'altra macchina** (per esempio una VM Linux): i percorsi assoluti dei file `.dna` e della libreria `face_board.blend` devono essere validi sulla macchina di destinazione. Non è ancora stato verificato.
- **Rendering**: usa EEVEE, che richiede un contesto grafico (GPU). Su un server senza interfaccia conviene generare solo il CSV.
- La modalità headless e la generazione parallela sono state verificate su macOS. Windows e Linux sono supportati dal codice ma non ancora verificati sul campo; in particolare Ctrl+C su Windows non è stato provato, mentre il file `STOP` funziona su tutti i sistemi.
- Una run iniziata con una versione dell'addon **non si può riprendere con una versione diversa**: è una scelta voluta, per non mescolare nello stesso dataset dati prodotti da codice diverso.
