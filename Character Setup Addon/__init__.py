bl_info = {
    "name": "Character Setup",
    "author": "Thomas Agostinelli",
    "version": (1, 0),
    "blender": (4, 3, 2),
    "location": "View3D > Sidebar > Character Setup",
    "description": "Setup character, camera, and run dataset analysis",
    "category": "Object"
}

import bpy
import importlib
import os
import sys
from typing import List, Union
from mathutils import Vector, Matrix
import math
import bmesh

# ------------------------------------------------------------------------
#  IMPORT runAnalysis (stesso percorso dell'addon)
# ------------------------------------------------------------------------

addon_dir = os.path.dirname(__file__)
if addon_dir not in sys.path:
    sys.path.append(addon_dir)

try:
    import runAnalysis
    importlib.reload(runAnalysis)
except Exception as e:
    print(f"[Character Setup Addon] Impossibile importare runAnalysis: {e}")
    runAnalysis = None


# ------------------------------------------------------------------------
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

# Liste di indici per la creazione dei vertex group sulla sfera
camera_pos_id_list = [92, 95, 98, 126, 129, 132, 154, 155, 160, 163, 166, 188, 189, 194, 197, 200, 222, 223, 228, 231, 234, 256, 257, 262, 265, 268, 290, 291, 296, 299, 302, 324, 325, 330, 333, 336, 359, 364, 367, 370, 375, 393, 398, 401, 404, 409, 427, 432, 435, 438, 443, 461, 477, 495, 511]
camera_pos_test_id_list = [229, 231, 263, 265]
# ------------------------------------------------------------------------

def setupCharacter(human):
    print(f"SetupCharacter called on: {human}")
    match human:
        case "mb_male":
            # Liste di indici per la creazione dei vertex group sul manichino
            landmark_completo_id_list = [1214, 1218, 1222, 1226, 1230, 1829, 1832, 1842, 1856, 1860, 1861, 1865, 1895, 1897, 1928, 1951, 2121, 2343, 2380, 2393, 2445, 2569, 2573, 2575, 2584, 2586, 2589, 2590, 2592, 2593, 2601, 2640, 2645, 2769, 2791, 2834, 7166, 7170, 7174, 7178, 7182, 7750, 7753, 7764, 7770, 7774, 16222, 16256, 16259, 16269, 16283, 16287, 16288, 16292, 16322, 16324, 16355, 16378, 16548, 16770, 16807, 16820, 16872, 16996, 17000, 17002, 17011, 17013, 17016, 17017, 17019, 17020, 17028, 17067, 17072, 17196, 17218, 17261, 17729, 17735, 17739, 17742, 17754, 17760, 17764, 17767] 
            interno_occhio_destro_id_list = [6573, 6574, 6575, 6576, 6577, 6578, 6579, 6580, 6581, 6582, 6583, 6584, 6585, 6586, 6587, 6588, 6589, 6590, 6591, 6592, 6593, 6594, 6595, 6596, 6597, 6598, 6599, 6600, 6601, 6602, 6603, 6604, 6605, 6606, 6607, 6608, 6609, 6610, 6611, 6612, 6613, 6614, 6615, 6616, 6617, 6618, 6619, 6620, 6621, 6622, 6623, 6624, 6625, 6626, 6627, 6628, 6629, 6630, 6631, 6632, 6633, 6634, 6635, 6636, 6637, 6638, 6639, 6640, 6641, 6642, 6643, 6644, 6645, 6646, 6647, 6648, 6649, 6650, 6651, 6652, 6653, 6654, 6655, 6656, 6657, 6658, 6659, 6660, 6661, 6662, 6663, 6664, 6665, 6666, 6667, 6668, 6669, 6670, 6671, 6672, 6673, 6674, 6675, 6676, 6677, 6678, 6679, 6680, 6681, 6682, 6683, 6684, 6685, 6686, 6687, 6688, 6689, 6690, 6691, 6692, 6693, 6694, 6695, 6696, 6697, 6698, 6699, 6700, 6701, 6702, 6703, 6704, 6705, 6706, 6707, 6708, 6709, 6710, 6711, 6712, 6713, 6714, 6715, 6716, 6717, 6718, 6719, 6720, 6721, 6722, 6723, 6724, 6725, 6726, 6727, 6728, 6729, 6730, 6731, 6732, 6733, 6734, 6735, 6736, 6737, 6738, 6739, 6740, 6741, 6742, 6743, 6744, 6745, 6746, 6747, 6748, 6749, 6750, 6751, 6752, 6753, 6754, 6755, 6756, 6757, 6758, 6759, 6760, 6761, 6762, 6763, 6764, 6765, 6766, 6767, 6768, 6769, 6770, 6771, 6772, 6773, 6774, 6775, 6776, 6777, 6778, 6779, 6780, 6781, 6782, 6783, 6784, 6785, 6786, 6787, 6788, 6789, 6790, 6791, 6792, 6793, 6794, 6795, 6796, 6797, 6798, 6799, 6800, 6801, 6802, 6803, 6804, 6805, 6806, 6807, 6808, 6809, 6810, 6811, 6812, 6813, 6814, 6815, 6816, 6817, 6818, 6819, 6820, 6821, 6822, 6823, 6824, 6825, 6826, 6827, 6828, 6829, 6830, 6831, 6832, 6833, 6834, 6835, 6836, 6837, 6838, 6839, 6840, 6841, 6842, 6843, 6844, 6845, 6846, 6847, 6848, 6849, 6850, 6851, 6852, 6853, 6854, 6855, 6856, 6857, 6858, 6859, 6860, 6861, 6862, 6863, 6864, 6865, 6866, 6867, 6868, 6869, 6870, 6871, 6872, 6873, 6874, 6875, 6876, 6877, 6878, 6879, 6880, 6881, 6882, 6883, 6884, 6885, 6886, 6887, 6888, 6889, 6890, 6891, 6892, 6893, 6894, 6895, 6896, 6897, 6898, 6899, 6900, 6901, 6902, 6903, 6904, 6905, 6906, 6907, 6908, 6909, 6910, 6911, 6912, 6913, 6914, 6915, 6916, 6917, 6918, 6919, 6920, 6921, 6922, 6923, 6924, 6925, 6926, 6927, 6928, 6929, 6930, 6931, 6932, 6933, 6934, 6935, 6936, 6937, 6938, 6939, 6940, 6941, 6942, 6943, 6944, 6945, 6946, 6947, 6948, 6949, 6950, 6951, 6952, 6953, 6954, 6955, 6956, 6957, 6958, 6959, 6960, 6961, 6962, 6963, 6964, 6965, 6966, 6967, 6968, 6969, 6970, 6971, 6972, 6973, 6974, 6975, 6976, 6977, 6978, 6979, 6980, 6981, 6982, 6983, 6984, 6985, 6986, 6987, 6988, 6989, 6990, 6991, 6992, 6993, 6994, 6995, 6996, 6997, 6998, 6999, 7000, 7001, 7002, 7003, 7004, 7005, 7006, 7007, 7008, 7009, 7010, 7011, 7012, 7013, 7014, 7015, 7016, 7017, 7018, 7019, 7020, 7021, 7022, 7023, 7024, 7025, 7026, 7027, 7028, 7029, 7030, 7031, 7032, 7033, 7034, 7035, 7036, 7037, 7038, 7039, 7040, 7041, 7042, 7043, 7044, 7045, 7046, 7047, 7048, 7049, 7050, 7051, 7052, 7053, 7054, 7055, 7056, 7057, 7058, 7059, 7060, 7061, 7062, 7063, 7064, 7065, 7066, 7067, 7068, 7069, 7070, 7071, 7072, 7073, 7074, 7075, 7076, 7077, 7078, 7079, 7080, 7081, 7082, 7083, 7084, 7085, 7086, 7087, 7088, 7089, 7090, 7091, 7092, 7093, 7094, 7095, 7096, 7097, 7098, 7099, 7100, 7101, 7102, 7103, 7104, 7105, 7106, 7107, 7108, 7109, 7110, 7111, 7112, 7113, 7114, 7115, 7116, 7117, 7118, 7119, 7120, 7121, 7122, 7123, 7124, 7125, 7126, 7127, 7128, 7129, 7130, 7131, 7132, 7133, 7134, 7135, 7136, 7137, 7138, 7139, 7140, 7141, 7142, 7143, 7144, 7145, 7146, 7147, 7148, 7149, 7150, 7151, 7152, 7153, 7154, 7155, 7156, 7157, 7158, 7159, 7160, 7161, 7162, 7163, 7164, 7165, 7166, 7167, 7168, 7169, 7170, 7171, 7172, 7173, 7174, 7175, 7176, 7177, 7178, 7179, 7180, 7181, 7182, 7183, 7184, 7185, 7186, 7187, 7188, 11238, 11239, 11240, 11241, 11242, 11243, 11244, 11245, 11246, 11247, 11248, 11249, 11250, 11251, 11252, 11253]
            interno_occhio_sinistro_id_list = [621, 622, 623, 624, 625, 626, 627, 628, 629, 630, 631, 632, 633, 634, 635, 636, 637, 638, 639, 640, 641, 642, 643, 644, 645, 646, 647, 648, 649, 650, 651, 652, 653, 654, 655, 656, 657, 658, 659, 660, 661, 662, 663, 664, 665, 666, 667, 668, 669, 670, 671, 672, 673, 674, 675, 676, 677, 678, 679, 680, 681, 682, 683, 684, 685, 686, 687, 688, 689, 690, 691, 692, 693, 694, 695, 696, 697, 698, 699, 700, 701, 702, 703, 704, 705, 706, 707, 708, 709, 710, 711, 712, 713, 714, 715, 716, 717, 718, 719, 720, 721, 722, 723, 724, 725, 726, 727, 728, 729, 730, 731, 732, 733, 734, 735, 736, 737, 738, 739, 740, 741, 742, 743, 744, 745, 746, 747, 748, 749, 750, 751, 752, 753, 754, 755, 756, 757, 758, 759, 760, 761, 762, 763, 764, 765, 766, 767, 768, 769, 770, 771, 772, 773, 774, 775, 776, 777, 778, 779, 780, 781, 782, 783, 784, 785, 786, 787, 788, 789, 790, 791, 792, 793, 794, 795, 796, 797, 798, 799, 800, 801, 802, 803, 804, 805, 806, 807, 808, 809, 810, 811, 812, 813, 814, 815, 816, 817, 818, 819, 820, 821, 822, 823, 824, 825, 826, 827, 828, 829, 830, 831, 832, 833, 834, 835, 836, 837, 838, 839, 840, 841, 842, 843, 844, 845, 846, 847, 848, 849, 850, 851, 852, 853, 854, 855, 856, 857, 858, 859, 860, 861, 862, 863, 864, 865, 866, 867, 868, 869, 870, 871, 872, 873, 874, 875, 876, 877, 878, 879, 880, 881, 882, 883, 884, 885, 886, 887, 888, 889, 890, 891, 892, 893, 894, 895, 896, 897, 898, 899, 900, 901, 902, 903, 904, 905, 906, 907, 908, 909, 910, 911, 912, 913, 914, 915, 916, 917, 918, 919, 920, 921, 922, 923, 924, 925, 926, 927, 928, 929, 930, 931, 932, 933, 934, 935, 936, 937, 938, 939, 940, 941, 942, 943, 944, 945, 946, 947, 948, 949, 950, 951, 952, 953, 954, 955, 956, 957, 958, 959, 960, 961, 962, 963, 964, 965, 966, 967, 968, 969, 970, 971, 972, 973, 974, 975, 976, 977, 978, 979, 980, 981, 982, 983, 984, 985, 986, 987, 988, 989, 990, 991, 992, 993, 994, 995, 996, 997, 998, 999, 1000, 1001, 1002, 1003, 1004, 1005, 1006, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014, 1015, 1016, 1017, 1018, 1019, 1020, 1021, 1022, 1023, 1024, 1025, 1026, 1027, 1028, 1029, 1030, 1031, 1032, 1033, 1034, 1035, 1036, 1037, 1038, 1039, 1040, 1041, 1042, 1043, 1044, 1045, 1046, 1047, 1048, 1049, 1050, 1051, 1052, 1053, 1054, 1055, 1056, 1057, 1058, 1059, 1060, 1061, 1062, 1063, 1064, 1065, 1066, 1067, 1068, 1069, 1070, 1071, 1072, 1073, 1074, 1075, 1076, 1077, 1078, 1079, 1080, 1081, 1082, 1083, 1084, 1085, 1086, 1087, 1088, 1089, 1090, 1091, 1092, 1093, 1094, 1095, 1096, 1097, 1098, 1099, 1100, 1101, 1102, 1103, 1104, 1105, 1106, 1107, 1108, 1109, 1110, 1111, 1112, 1113, 1114, 1115, 1116, 1117, 1118, 1119, 1120, 1121, 1122, 1123, 1124, 1125, 1126, 1127, 1128, 1129, 1130, 1131, 1132, 1133, 1134, 1135, 1136, 1137, 1138, 1139, 1140, 1141, 1142, 1143, 1144, 1145, 1146, 1147, 1148, 1149, 1150, 1151, 1152, 1153, 1154, 1155, 1156, 1157, 1158, 1159, 1160, 1161, 1162, 1163, 1164, 1165, 1166, 1167, 1168, 1169, 1170, 1171, 1172, 1173, 1174, 1175, 1176, 1177, 1178, 1179, 1180, 1181, 1182, 1183, 1184, 1185, 1186, 1187, 1188, 1189, 1190, 1191, 1192, 1193, 1194, 1195, 1196, 1197, 1198, 1199, 1200, 1201, 1202, 1203, 1204, 1205, 1206, 1207, 1208, 1209, 1210, 1211, 1212, 1213, 1214, 1215, 1216, 1217, 1218, 1219, 1220, 1221, 1222, 1223, 1224, 1225, 1226, 1227, 1228, 1229, 1230, 1231, 1232, 1233, 1234, 1235, 1236, 6557, 6558, 6559, 6560, 6561, 6562, 6563, 6564, 6565, 6566, 6567, 6568, 6569, 6570, 6571, 6572]
            pupilla_destra_id_list = [7166, 7170, 7174, 7178, 7182]
            pupilla_sinistra_id_list = [1214, 1218, 1222, 1226, 1230]
            extra_occhio_destro_id_list = [16269, 16283, 16288, 16292, 16322, 16324, 16378, 16770, 16807, 16820, 17028, 17072]
            extra_occhio_sinistro_id_list = [1842, 1856, 1861, 1865, 1895, 1897, 1951, 2343, 2380, 2393, 2601, 2645]
            riferimento_volto_id_list = [1928, 2121, 2445, 2640, 2769, 2791, 2834, 7750, 7753, 7764, 7770, 7774, 16222, 16355, 16548, 16872, 17067, 17196, 17218, 17261]
            centro_camere_id_list = [7750]
            # Lista di indici MediaPipe tracciati
        case "mb_female":
            landmark_completo_id_list = [593, 597, 601, 605, 609, 1176, 1177, 1184, 1186, 1212, 1222, 1226, 1237, 1241, 1242, 1246, 1276, 1278, 1310, 1505, 1605, 1838, 1876, 1889, 1942, 1964, 2141, 2292, 2314, 2349, 6941, 6945, 6949, 6953, 6957, 7525, 7528, 7539, 7545, 7549, 16254, 16262, 16263, 16270, 16272, 16298, 16308, 16312, 16323, 16327, 16328, 16332, 16362, 16364, 16396, 16591, 16691, 16826, 16864, 16877, 16930, 16952, 17129, 17280, 17302, 17337, 17961, 17962, 17963, 17965, 17967, 17968, 17972, 17976, 17980, 17981, 17986, 17987, 17988, 17990, 17992, 17993, 17997, 18001, 18005, 18006] 
            interno_occhio_destro_id_list = [6348, 6349, 6350, 6351, 6352, 6353, 6354, 6355, 6356, 6357, 6358, 6359, 6360, 6361, 6362, 6363, 6364, 6365, 6366, 6367, 6368, 6369, 6370, 6371, 6372, 6373, 6374, 6375, 6376, 6377, 6378, 6379, 6380, 6381, 6382, 6383, 6384, 6385, 6386, 6387, 6388, 6389, 6390, 6391, 6392, 6393, 6394, 6395, 6396, 6397, 6398, 6399, 6400, 6401, 6402, 6403, 6404, 6405, 6406, 6407, 6408, 6409, 6410, 6411, 6412, 6413, 6414, 6415, 6416, 6417, 6418, 6419, 6420, 6421, 6422, 6423, 6424, 6425, 6426, 6427, 6428, 6429, 6430, 6431, 6432, 6433, 6434, 6435, 6436, 6437, 6438, 6439, 6440, 6441, 6442, 6443, 6444, 6445, 6446, 6447, 6448, 6449, 6450, 6451, 6452, 6453, 6454, 6455, 6456, 6457, 6458, 6459, 6460, 6461, 6462, 6463, 6464, 6465, 6466, 6467, 6468, 6469, 6470, 6471, 6472, 6473, 6474, 6475, 6476, 6477, 6478, 6479, 6480, 6481, 6482, 6483, 6484, 6485, 6486, 6487, 6488, 6489, 6490, 6491, 6492, 6493, 6494, 6495, 6496, 6497, 6498, 6499, 6500, 6501, 6502, 6503, 6504, 6505, 6506, 6507, 6508, 6509, 6510, 6511, 6512, 6513, 6514, 6515, 6516, 6517, 6518, 6519, 6520, 6521, 6522, 6523, 6524, 6525, 6526, 6527, 6528, 6529, 6530, 6531, 6532, 6533, 6534, 6535, 6536, 6537, 6538, 6539, 6540, 6541, 6542, 6543, 6544, 6545, 6546, 6547, 6548, 6549, 6550, 6551, 6552, 6553, 6554, 6555, 6556, 6557, 6558, 6559, 6560, 6561, 6562, 6563, 6564, 6565, 6566, 6567, 6568, 6569, 6570, 6571, 6572, 6573, 6574, 6575, 6576, 6577, 6578, 6579, 6580, 6581, 6582, 6583, 6584, 6585, 6586, 6587, 6588, 6589, 6590, 6591, 6592, 6593, 6594, 6595, 6596, 6597, 6598, 6599, 6600, 6601, 6602, 6603, 6604, 6605, 6606, 6607, 6608, 6609, 6610, 6611, 6612, 6613, 6614, 6615, 6616, 6617, 6618, 6619, 6620, 6621, 6622, 6623, 6624, 6625, 6626, 6627, 6628, 6629, 6630, 6631, 6632, 6633, 6634, 6635, 6636, 6637, 6638, 6639, 6640, 6641, 6642, 6643, 6644, 6645, 6646, 6647, 6648, 6649, 6650, 6651, 6652, 6653, 6654, 6655, 6656, 6657, 6658, 6659, 6660, 6661, 6662, 6663, 6664, 6665, 6666, 6667, 6668, 6669, 6670, 6671, 6672, 6673, 6674, 6675, 6676, 6677, 6678, 6679, 6680, 6681, 6682, 6683, 6684, 6685, 6686, 6687, 6688, 6689, 6690, 6691, 6692, 6693, 6694, 6695, 6696, 6697, 6698, 6699, 6700, 6701, 6702, 6703, 6704, 6705, 6706, 6707, 6708, 6709, 6710, 6711, 6712, 6713, 6714, 6715, 6716, 6717, 6718, 6719, 6720, 6721, 6722, 6723, 6724, 6725, 6726, 6727, 6728, 6729, 6730, 6731, 6732, 6733, 6734, 6735, 6736, 6737, 6738, 6739, 6740, 6741, 6742, 6743, 6744, 6745, 6746, 6747, 6748, 6749, 6750, 6751, 6752, 6753, 6754, 6755, 6756, 6757, 6758, 6759, 6760, 6761, 6762, 6763, 6764, 6765, 6766, 6767, 6768, 6769, 6770, 6771, 6772, 6773, 6774, 6775, 6776, 6777, 6778, 6779, 6780, 6781, 6782, 6783, 6784, 6785, 6786, 6787, 6788, 6789, 6790, 6791, 6792, 6793, 6794, 6795, 6796, 6797, 6798, 6799, 6800, 6801, 6802, 6803, 6804, 6805, 6806, 6807, 6808, 6809, 6810, 6811, 6812, 6813, 6814, 6815, 6816, 6817, 6818, 6819, 6820, 6821, 6822, 6823, 6824, 6825, 6826, 6827, 6828, 6829, 6830, 6831, 6832, 6833, 6834, 6835, 6836, 6837, 6838, 6839, 6840, 6841, 6842, 6843, 6844, 6845, 6846, 6847, 6848, 6849, 6850, 6851, 6852, 6853, 6854, 6855, 6856, 6857, 6858, 6859, 6860, 6861, 6862, 6863, 6864, 6865, 6866, 6867, 6868, 6869, 6870, 6871, 6872, 6873, 6874, 6875, 6876, 6877, 6878, 6879, 6880, 6881, 6882, 6883, 6884, 6885, 6886, 6887, 6888, 6889, 6890, 6891, 6892, 6893, 6894, 6895, 6896, 6897, 6898, 6899, 6900, 6901, 6902, 6903, 6904, 6905, 6906, 6907, 6908, 6909, 6910, 6911, 6912, 6913, 6914, 6915, 6916, 6917, 6918, 6919, 6920, 6921, 6922, 6923, 6924, 6925, 6926, 6927, 6928, 6929, 6930, 6931, 6932, 6933, 6934, 6935, 6936, 6937, 6938, 6939, 6940, 6941, 6942, 6943, 6944, 6945, 6946, 6947, 6948, 6949, 6950, 6951, 6952, 6953, 6954, 6955, 6956, 6957, 6958, 6959, 6960, 6961, 6962, 6963, 11261, 11262, 11263, 11264, 11265, 11266, 11267, 11268, 11269, 11270, 11271, 11272, 11273, 11274, 11275, 11276]
            interno_occhio_sinistro_id_list = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 144, 145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160, 161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176, 177, 178, 179, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194, 195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 220, 221, 222, 223, 224, 225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240, 241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255, 256, 257, 258, 259, 260, 261, 262, 263, 264, 265, 266, 267, 268, 269, 270, 271, 272, 273, 274, 275, 276, 277, 278, 279, 280, 281, 282, 283, 284, 285, 286, 287, 288, 289, 290, 291, 292, 293, 294, 295, 296, 297, 298, 299, 300, 301, 302, 303, 304, 305, 306, 307, 308, 309, 310, 311, 312, 313, 314, 315, 316, 317, 318, 319, 320, 321, 322, 323, 324, 325, 326, 327, 328, 329, 330, 331, 332, 333, 334, 335, 336, 337, 338, 339, 340, 341, 342, 343, 344, 345, 346, 347, 348, 349, 350, 351, 352, 353, 354, 355, 356, 357, 358, 359, 360, 361, 362, 363, 364, 365, 366, 367, 368, 369, 370, 371, 372, 373, 374, 375, 376, 377, 378, 379, 380, 381, 382, 383, 384, 385, 386, 387, 388, 389, 390, 391, 392, 393, 394, 395, 396, 397, 398, 399, 400, 401, 402, 403, 404, 405, 406, 407, 408, 409, 410, 411, 412, 413, 414, 415, 416, 417, 418, 419, 420, 421, 422, 423, 424, 425, 426, 427, 428, 429, 430, 431, 432, 433, 434, 435, 436, 437, 438, 439, 440, 441, 442, 443, 444, 445, 446, 447, 448, 449, 450, 451, 452, 453, 454, 455, 456, 457, 458, 459, 460, 461, 462, 463, 464, 465, 466, 467, 468, 469, 470, 471, 472, 473, 474, 475, 476, 477, 478, 479, 480, 481, 482, 483, 484, 485, 486, 487, 488, 489, 490, 491, 492, 493, 494, 495, 496, 497, 498, 499, 500, 501, 502, 503, 504, 505, 506, 507, 508, 509, 510, 511, 512, 513, 514, 515, 516, 517, 518, 519, 520, 521, 522, 523, 524, 525, 526, 527, 528, 529, 530, 531, 532, 533, 534, 535, 536, 537, 538, 539, 540, 541, 542, 543, 544, 545, 546, 547, 548, 549, 550, 551, 552, 553, 554, 555, 556, 557, 558, 559, 560, 561, 562, 563, 564, 565, 566, 567, 568, 569, 570, 571, 572, 573, 574, 575, 576, 577, 578, 579, 580, 581, 582, 583, 584, 585, 586, 587, 588, 589, 590, 591, 592, 593, 594, 595, 596, 597, 598, 599, 600, 601, 602, 603, 604, 605, 606, 607, 608, 609, 610, 611, 612, 613, 614, 615, 6332, 6333, 6334, 6335, 6336, 6337, 6338, 6339, 6340, 6341, 6342, 6343, 6344, 6345, 6346, 6347]
            pupilla_destra_id_list = [6941, 6945, 6949, 6953, 6957]
            pupilla_sinistra_id_list = [593, 597, 601, 605, 609]
            extra_occhio_destro_id_list = [16308, 16312, 16323, 16328, 16332, 16362, 16364, 16826, 16864, 16877, 16952, 17129]
            extra_occhio_sinistro_id_list = [1222, 1226, 1237, 1242, 1246, 1276, 1278, 1838, 1876, 1889, 1964, 2141]
            riferimento_volto_id_list = [1310, 1505, 1605, 1942, 2292, 2314, 2349, 7525, 7528, 7539, 7545, 7549, 16254, 16396, 16591, 16691, 16930, 17280, 17302, 17337]
            centro_camere_id_list = [7525]
        
    make_vertex_group(human, "LandmarksCompleto", landmark_completo_id_list)
    make_vertex_group(human, "InternoOcchioDestro", interno_occhio_destro_id_list)
    make_vertex_group(human, "InternoOcchioSinistro", interno_occhio_sinistro_id_list)
    make_vertex_group(human, "PupillaDestra", pupilla_destra_id_list)
    make_vertex_group(human, "PupillaSinistra", pupilla_sinistra_id_list)
    make_vertex_group(human, "ExtraOcchioDestro", extra_occhio_destro_id_list)
    make_vertex_group(human, "ExtraOcchioSinistro", extra_occhio_sinistro_id_list)
    make_vertex_group(human, "RiferimentoVolto", riferimento_volto_id_list)
    make_vertex_group(human, "CentroCamere", centro_camere_id_list)


def createSetupSphere(human):
    print(f"CreateSetupSphere called on: {human}")
    cursor_to_vertex_group_center(human, "CentroCamere")
    sphere = create_sphere_with_multiple_loopcuts( name="SferaCamere", r=1.0, scale=1.956, u_segments=32, v_segments=16, edge_indices=(10, 7), number_cuts=1)
    make_vertex_group(sphere.name, "PosizioniCamera", camera_pos_id_list)
    make_vertex_group(sphere.name, "PosizioniCameraTest", camera_pos_test_id_list)


def setupCamera():
    print("SetupCamera called")
    bpy.context.scene.camera.data.lens = 131


# ------------------------------------------------------------------------
#  SEZIONE: proprietà
# ------------------------------------------------------------------------

class CSProperties(bpy.types.PropertyGroup):
    human: bpy.props.StringProperty(
        name="Mesh Name",
        description="Select a mesh in the scene"
    )

    use_testing: bpy.props.BoolProperty(
        name="USE_TESTING",
        description="Enable testing mode before generating dataset",
        default=False
    )

    render: bpy.props.BoolProperty(
        name="RENDER",
        description="Enable rendering when generating dataset",
        default=False
    )


# ------------------------------------------------------------------------
#  SEZIONE: operatori
# ------------------------------------------------------------------------

class CS_OT_SetupCharacter(bpy.types.Operator):
    bl_idname = "cs.setup_character"
    bl_label = "Setup Character"
    bl_description = "Run setupCharacter on selected mesh"

    def execute(self, context):
        human = context.scene.cs_props.human
        if human not in bpy.data.objects:
            self.report({'ERROR'}, f"Mesh '{human}' not found")
            return {'CANCELLED'}
        setupCharacter(human)
        self.report({'INFO'}, f"setupCharacter executed for '{human}'")
        return {'FINISHED'}


class CS_OT_CreateSphere(bpy.types.Operator):
    bl_idname = "cs.create_sphere"
    bl_label = "Create Setup Sphere"
    bl_description = "Run createSetupSphere on selected mesh"

    def execute(self, context):
        human = context.scene.cs_props.human
        if human not in bpy.data.objects:
            self.report({'ERROR'}, f"Mesh '{human}' not found")
            return {'CANCELLED'}
        createSetupSphere(human)
        self.report({'INFO'}, f"createSetupSphere executed for '{human}'")
        return {'FINISHED'}


class CS_OT_SetupCamera(bpy.types.Operator):
    bl_idname = "cs.setup_camera"
    bl_label = "Setup Camera"
    bl_description = "Run setupCamera"

    def execute(self, context):
        setupCamera()
        self.report({'INFO'}, "setupCamera executed")
        return {'FINISHED'}


class CS_OT_GenerateDataset(bpy.types.Operator):
    bl_idname = "cs.generate_dataset"
    bl_label = "Generate Dataset"
    bl_description = "Run generate_dataset() from runAnalysis.py"

    def execute(self, context):
        props = context.scene.cs_props

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import runAnalysis
            importlib.reload(runAnalysis)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import runAnalysis: {e}")
            return {'CANCELLED'}

        try:
            # Aggiorna i parametri nel modulo
            runAnalysis.USE_TESTING = props.use_testing
            runAnalysis.RENDER = props.render
            runAnalysis.character_name = props.human
            runAnalysis.character_rig = props.human + "_rig"

            # Esegue la funzione
            runAnalysis.generate_dataset()

            self.report({'INFO'}, "Dataset generation complete")
        except Exception as e:
            self.report({'ERROR'}, f"Error running generate_dataset: {e}")
            return {'CANCELLED'}

        return {'FINISHED'}


# ------------------------------------------------------------------------
#  SEZIONE: interfaccia grafica (UI Panel)
# ------------------------------------------------------------------------

class CS_PT_MainPanel(bpy.types.Panel):
    bl_label = "Character Setup"
    bl_idname = "CS_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Character Setup"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        props = scene.cs_props

        # --- COMMON SECTION ---
        box_common = layout.box()
        box_common.label(text="Common")
        box_common.prop_search(props, "human", bpy.data, "objects", text="Mesh")

        # --- SETUP SECTION ---
        box_setup = layout.box()
        box_setup.label(text="Setup")
        box_setup.operator("cs.setup_character", icon='USER')
        box_setup.operator("cs.create_sphere", icon='SPHERE')
        box_setup.operator("cs.setup_camera", icon='CAMERA_DATA')

        # --- ANALYSIS SECTION ---
        box_analysis = layout.box()
        box_analysis.label(text="Analysis")
        box_analysis.prop(props, "use_testing")
        box_analysis.prop(props, "render")
        box_analysis.operator("cs.generate_dataset", icon='PLAY')


# ------------------------------------------------------------------------
#  REGISTRAZIONE ADDON
# ------------------------------------------------------------------------

classes = (
    CSProperties,
    CS_OT_SetupCharacter,
    CS_OT_CreateSphere,
    CS_OT_SetupCamera,
    CS_OT_GenerateDataset,
    CS_PT_MainPanel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.cs_props = bpy.props.PointerProperty(type=CSProperties)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.cs_props

if __name__ == "__main__":
    register()