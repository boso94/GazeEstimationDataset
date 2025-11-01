import bpy

def get_single_vgroup_vertex_world_coords(character, vgroup):

    obj = bpy.data.objects.get(character)

    # Risolvi il vertex group a partire dal nome o dall'oggetto
    if isinstance(vgroup, str):
        if vgroup not in obj.vertex_groups:
            raise ValueError(f"Vertex group '{vgroup}' non trovato su '{obj.name}'.")
        vg = obj.vertex_groups[vgroup]
    else:
        vg = vgroup
        # Verifica che appartenga alla mesh
        if vg.name not in obj.vertex_groups:
            raise ValueError(f"Il vertex group '{vg.name}' non appartiene a '{obj.name}'.")

    vg_index = vg.index

    # Trova gli indici dei vertici che hanno peso > 0 in questo gruppo
    indices = [
        v.index
        for v in obj.data.vertices
        if any(g.group == vg_index and g.weight > 0.0 for g in v.groups)
    ]

    if len(indices) != 1:
        raise ValueError(
            f"Atteso 1 vertice nel gruppo '{vg.name}', trovati {len(indices)}."
        )

    v = obj.data.vertices[indices[0]]
    world_co = obj.matrix_world @ v.co
    return (float(world_co.x), float(world_co.y), float(world_co.z))

coords = get_single_vgroup_vertex_world_coords("mb_male", "CentroCamere")
print(f'Coordinate del vertex group CentroCamere: {coords}')

eye_left_idx = 1214
eye_right_idx = 7166

obj = bpy.data.objects.get("mb_male")
v_left_world = obj.matrix_world @ obj.data.vertices[eye_left_idx].co
v_right_world = obj.matrix_world @ obj.data.vertices[eye_right_idx].co
pupil_center_base = (v_left_world + v_right_world) / 2
print(f'Coordinate del pupil_center_base: {pupil_center_base}')