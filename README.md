Synthetic Gaze Estimation Dataset

Questo progetto utilizza Blender per generare un dataset sintetico per la stima dello sguardo (“gaze estimation”). La generazione di immagini 3D rende possibile creare molteplici variazioni con annotazioni automatiche perfette, superando i limiti dei dataset reali. Qui lo script Python controlla la scena in Blender per produrre diverse direzioni di sguardo e posizioni di camera, registrando tutte le combinazioni in file CSV organizzati secondo i punti chiave (landmark) facciali.

### Caratteristiche del dataset

-**Gaze directions**: 432 diverse direzioni dello sguardo per soggetto.

-**Rotazioni della testa**: .. rotazioni prefissate della testa

-**Combinazioni totali**: 432 * .. = .. combinazioni di sguardo-camera per soggetto.


-**Salvataggio dati**: ogni combinazione generata viene registrata in un file CSV. Ogni riga del CSV corrisponde a una configurazione unica (posizione camera + direzione sguardo), con intestazioni iniziali che identificano i landmark.

-**Landmark MediaPipe**: gli indici dei punti chiave del volto (occhi, ciglia, contorni, ecc.) vengono convertiti dagli indici interni di Blender agli indici standard di MediaPipe Face Mesh (che definisce 468 punti 3D del volto).

### Inserimento nuovo manichino
Testato con CharMorph 0.4.0 (abilitare anche Rigify in Edit --> Preferences --> Add-on --> Rigify)

Dall'addon Charmorph:
- Sciegliere la base "MB-Lab male" o "MB-Lab Female"
- Cliccare "Import character"
- Impostare a piacimento "Type", "Presets", "Age", "Mass" e "Tone" sotto la scheda "Morphing"
- Volendo si può giocare con la scheda "Randomize" per randomizzare un po' i parametri
- Controllare che nella scheda "Rig" sia impostata la voce "Tweaked"
- Sotto la scheda "Finalization" impostare "Apply morphs" su "Full apply" e la voce "Expressions" su "Character"
- Nella stessa scheda, mettere la spunta su "Smooth morphing"
- Cliccare su Finalize
