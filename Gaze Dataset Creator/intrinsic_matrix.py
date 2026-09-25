import bpy
import bpy_extras
from mathutils import Matrix
from mathutils import Vector

#---------------------------------------------------------------
# 3x4 P matrix from Blender camera
#---------------------------------------------------------------

# Build intrinsic camera parameters from Blender camera data
#
# See notes on this in 
# blender.stackexchange.com/questions/15102/what-is-blenders-camera-projection-matrix-model
def get_calibration_matrix_K(camd):
    if camd is None or camd.type != 'CAMERA':
        raise ValueError(f"get_calibration_matrix_K: expected a camera object, got {camd!r}")
    # lunghezza focale in mm
    f_in_mm = camd.data.lens
    scene = bpy.context.scene
    scale = scene.render.resolution_percentage / 100
    
    # Numero di pixel in x ed y dell'immagine risultante
    resolution_width = scene.render.resolution_x * scale
    resolution_height = scene.render.resolution_y * scale
    
    # Aspect Ratio dell'immagine risultante
    image_aspect_ratio = resolution_width / resolution_height
    
    # Dimensioni del sensore
    sensor_width_in_mm = camd.data.sensor_width
    sensor_height_in_mm = camd.data.sensor_height
    
    # Distinzione in base a fitting verticale o orizzontale
    if (camd.data.sensor_fit == 'VERTICAL'):
        # il fitting è verticale, quindi la height è fissa, mentre la width viene scalata in base all'Aspect Ratio
        sensor_height = sensor_height_in_mm
        sensor_width = sensor_height * image_aspect_ratio
        # la dimensione in mm del pixel è data dal rapporto tra la dimensione del sensore in mm ed il numero di pixel (mm/px)
        s_u = sensor_width / resolution_width * scale
        s_v = sensor_height / resolution_height * scale
        
    else: # 'HORIZONTAL' and 'AUTO'
        # il fitting è orizzontale, quindi la width è fissa, mentre la height viene scalata in base all'Aspect Ratio
        sensor_width = sensor_width_in_mm
        sensor_height = sensor_width / image_aspect_ratio
        # la dimensione in mm del pixel è data dal rapporto tra la dimensione del sensore in mm ed il numero di pixel (mm/px)
        s_u = sensor_width / resolution_width * scale
        s_v = sensor_height / resolution_height * scale
    
    # alpha_u ed alpha_v sono dati dal rapporto tra la focale dell'immagine in mm e la dimensione del pixel in mm
    alpha_u = f_in_mm / s_u
    alpha_v = f_in_mm / s_v
    # le coordinate del centro sono a metà risoluzione x e risoluzione y, perchè non è considerato shifting
    u_0 = resolution_width * scale / 2
    v_0 = resolution_height * scale / 2
    # lo skew in blender è sempre 0, perchè non implementa forme diverse da quelle rettangolari/quadrate
    skew = 0

    return alpha_u, alpha_v, u_0, v_0, skew