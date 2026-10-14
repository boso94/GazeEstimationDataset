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
    """fx, fy, cx, cy (pixels) and skew of the rendered image.

    resolution_percentage is applied once, to get the size of the image that is actually
    rendered; everything else is computed from that size. Until addon 4.1.1 it was applied a
    second time to the pixel size and to the centre, so at any percentage other than 100
    fx, fy were those of the full-size image and cx, cy were scaled twice; and the AUTO
    sensor fit was treated as horizontal, wrong for portrait images. The landmark
    projection was not affected.

    Assumes square pixels (pixel_aspect_x == pixel_aspect_y) and no lens shift.
    """
    if camd is None or camd.type != 'CAMERA':
        raise ValueError(f"get_calibration_matrix_K: expected a camera object, got {camd!r}")
    # lunghezza focale in mm
    f_in_mm = camd.data.lens
    scene = bpy.context.scene
    scale = scene.render.resolution_percentage / 100

    # Numero di pixel in x ed y dell'immagine renderizzata
    resolution_width = scene.render.resolution_x * scale
    resolution_height = scene.render.resolution_y * scale

    # Which image dimension the sensor size refers to. AUTO, Blender's default, fits the
    # sensor width to the larger dimension: the image height for a portrait image.
    sensor_fit = camd.data.sensor_fit
    if sensor_fit == 'AUTO':
        sensor_size = camd.data.sensor_width
        pixels = max(resolution_width, resolution_height)
    elif sensor_fit == 'VERTICAL':
        sensor_size, pixels = camd.data.sensor_height, resolution_height
    else:  # 'HORIZONTAL'
        sensor_size, pixels = camd.data.sensor_width, resolution_width

    # la dimensione in mm del pixel è data dal rapporto tra la dimensione del sensore in mm ed il
    # numero di pixel (mm/px); i pixel sono quadrati, quindi è la stessa sui due assi
    pixel_size = sensor_size / pixels

    # alpha_u ed alpha_v sono dati dal rapporto tra la focale dell'immagine in mm e la dimensione del pixel in mm
    alpha_u = f_in_mm / pixel_size
    alpha_v = f_in_mm / pixel_size
    # le coordinate del centro sono a metà risoluzione x e risoluzione y, perchè non è considerato shifting
    u_0 = resolution_width / 2
    v_0 = resolution_height / 2
    # lo skew in blender è sempre 0, perchè non implementa forme diverse da quelle rettangolari/quadrate
    skew = 0

    return alpha_u, alpha_v, u_0, v_0, skew
