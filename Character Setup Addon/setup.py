import bpy
from typing import List, Union
from mathutils import Vector, Matrix
import math
import bmesh
import importlib
import os
import sys


# --- IMPORTAZIONE ---
addon_dir = os.path.dirname(__file__)
if addon_dir not in sys.path:
    sys.path.append(addon_dir)

try:
    import config
    importlib.reload(config)
except Exception as e:
    print(f"[Character Setup Addon] Impossibile importare config: {e}")
    
# --- FINE IMPORTAZIONE ---


# --- UTILITIES FUNCTIONS ---

# Crea un vertex group sulla mesh indicata, con il nome dato e secondo una lista di indici indicata
def make_vertex_group(mesh_name: str, group_name: str, vertex_indices: List[int]) -> bpy.types.VertexGroup:
    # Trova oggetto
    try:
        obj = bpy.data.objects[mesh_name]
    except KeyError:
        raise ValueError(f"Oggetto '{mesh_name}' non trovato.")

    if obj.type != 'MESH':
        raise TypeError(f"'{mesh_name}' non è di tipo MESH (è {obj.type}).")

    # Seleziona oggetto e imposta attivo
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    # Assicurati di essere in Object Mode
    if bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    # Pulisci eventuale gruppo esistente con lo stesso nome
    existing = obj.vertex_groups.get(group_name)
    if existing is not None:
        obj.vertex_groups.remove(existing)

    # Crea nuovo gruppo
    vg = obj.vertex_groups.new(name=group_name)

    # Filtra e ordina gli indici validi
    n_verts = len(obj.data.vertices)
    valid_indices = sorted({int(i) for i in vertex_indices if 0 <= int(i) < n_verts})

    # Aggiungi i vertici (peso 1.0, sostituzione)
    if valid_indices:
        vg.add(valid_indices, 1.0, 'REPLACE')

    return vg

# Centra il 3D cursor su un vertex group dato appartenente ad una mesh data
def cursor_to_vertex_group_center(mesh_name: str, group_name: str):
 
    # Trova oggetto
    obj = bpy.data.objects.get(mesh_name)
    if obj is None:
        raise ValueError(f"Oggetto '{mesh_name}' non trovato.")
    if obj.type != 'MESH':
        raise TypeError(f"L'oggetto '{mesh_name}' non è una mesh (è {obj.type}).")

    # Trova vertex group
    vg = obj.vertex_groups.get(group_name)
    if vg is None:
        raise ValueError(f"Vertex group '{group_name}' non trovato su '{mesh_name}'.")

    vg_index = vg.index
    verts = obj.data.vertices

    # Raccogli vertici appartenenti al gruppo
    member_coords = []
    for v in verts:
        for g in v.groups:
            if g.group == vg_index and g.weight > 0.0:
                # coordinate in spazio mondo
                member_coords.append(obj.matrix_world @ v.co)
                break

    if not member_coords:
        raise ValueError(f"Il vertex group '{group_name}' su '{mesh_name}' è vuoto.")

    # Calcola il baricentro
    center = sum(member_coords, Vector((0.0, 0.0, 0.0))) / len(member_coords)

    # Posiziona il cursore 3D
    bpy.context.scene.cursor.location = center

    print(f"Cursore posizionato su {group_name} di {mesh_name} in {tuple(round(c, 4) for c in center)}")

    return center

# Helper per trovare l'elenco di edge in una BMesh
def find_edge_ring(edge):
    visited = set()
    to_visit = [edge]
    while to_visit:
        e = to_visit.pop()
        if e in visited:
            continue
        visited.add(e)

        # attraversa le due facce collegate a questo edge
        for face in e.link_faces:
            # per ogni faccia, prendi l'edge opposto
            if len(face.edges) == 4:  # solo nei quad
                edges = list(face.edges)
                idx = edges.index(e)
                opposite = edges[(idx + 2) % 4]
                if opposite not in visited:
                    to_visit.append(opposite)

    return list(visited)

# Crea una sfera compresa di loopcut
def create_sphere_with_multiple_loopcuts( name="Sfera", r=1.0, scale=1.956, u_segments=32, v_segments=16, edge_indices=(10, 50),number_cuts=1):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u_segments,
                              v_segments=v_segments,
                              radius=r)
    bm.edges.ensure_lookup_table()

    all_rings = []
    for idx in edge_indices:
        if idx >= len(bm.edges):
            print(f"⚠️ Edge index {idx} fuori range (max {len(bm.edges)-1}), salto.")
            continue
        ring = find_edge_ring(bm.edges[idx])
        if not ring:
            print(f"⚠️ Nessun ring trovato per edge {idx}.")
            continue
        all_rings.extend(ring)
        print(f"🌀 Ring da edge {idx}: {len(ring)} edge.")

    if not all_rings:
        raise ValueError("Nessun ring valido trovato per il loopcut.")

    # Esegui un'unica subdivide sugli edge raccolti
    bmesh.ops.subdivide_edges(
        bm,
        edges=list(set(all_rings)),  # evitiamo duplicati
        cuts=number_cuts,
        use_grid_fill=True
    )

    # Converte in mesh e crea oggetto
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = bpy.context.scene.cursor.location.copy()
    obj.scale = (scale, scale, scale)
    bpy.context.collection.objects.link(obj)
    mesh.update()

    print(f"✅ '{name}' creata con {len(mesh.vertices)} vertici, {len(mesh.edges)} edge, {len(edge_indices)} loopcut.")
    return obj

# Recupera gli indici di un vertex group che si trova su una certa mesh
def get_vertex_group_indexes(character, landmark_group):
    
    umano = bpy.data.objects.get(character)
    vg = umano.vertex_groups[landmark_group]
    landmark_indices = []
    
    for v in umano.data.vertices:
        for g in v.groups:
            if g.group == vg.index:
                landmark_indices.append(v.index)
    
    return landmark_indices
    
# --- FINE UTILITIES FUNCTIONS ---

# --- MAIN FUNCTIONS ---

def setupCharacter(human):
    print(f"SetupCharacter called on: {human}")
    
    addon_dir = os.path.dirname(__file__)
    if addon_dir not in sys.path:
        sys.path.append(addon_dir)

    try:
        import config
        importlib.reload(config)
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")
        
    try:
        landmark_completo_id_list, interno_occhio_destro_id_list, interno_occhio_sinistro_id_list, pupilla_destra_id_list, pupilla_sinistra_id_list, extra_occhio_destro_id_list, extra_occhio_sinistro_id_list, riferimento_volto_id_list, centro_camere_id_list = config.loadHumanIndex(human)        
        make_vertex_group(human, "LandmarksCompleto", landmark_completo_id_list)
        make_vertex_group(human, "InternoOcchioDestro", interno_occhio_destro_id_list)
        make_vertex_group(human, "InternoOcchioSinistro", interno_occhio_sinistro_id_list)
        make_vertex_group(human, "PupillaDestra", pupilla_destra_id_list)
        make_vertex_group(human, "PupillaSinistra", pupilla_sinistra_id_list)
        make_vertex_group(human, "ExtraOcchioDestro", extra_occhio_destro_id_list)
        make_vertex_group(human, "ExtraOcchioSinistro", extra_occhio_sinistro_id_list)
        make_vertex_group(human, "RiferimentoVolto", riferimento_volto_id_list)
        make_vertex_group(human, "CentroCamere", centro_camere_id_list)
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")


def createSetupSphere(human):
    print(f"CreateSetupSphere called on: {human}")
    
    addon_dir = os.path.dirname(__file__)
    if addon_dir not in sys.path:
        sys.path.append(addon_dir)

    try:
        import config
        importlib.reload(config)
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")
        
    try:
        cursor_to_vertex_group_center(human, "CentroCamere")
        sphere = create_sphere_with_multiple_loopcuts( name="SferaCamere", r=1.0, scale=1.956, u_segments=32, v_segments=16, edge_indices=(10, 7), number_cuts=1)
        camera_pos_id_list, camera_pos_test_id_list = config.loadCameraIndex()
        make_vertex_group(sphere.name, "PosizioniCamera", camera_pos_id_list)
        make_vertex_group(sphere.name, "PosizioniCameraTest", camera_pos_test_id_list)
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")

def setupCamera():
    print("SetupCamera called")
    
    addon_dir = os.path.dirname(__file__)
    if addon_dir not in sys.path:
        sys.path.append(addon_dir)

    try:
        import config
        importlib.reload(config)
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")
        
    try:
        bpy.context.scene.camera.data.lens = 131
    except Exception as e:
        print(f"[Character Setup Addon] Impossibile importare config: {e}")
    
# --- FINE MAIN FUNCTIONS ---