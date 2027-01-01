"""Constantes et helpers partagés du pipeline Élevation Mer.

ConventionCopernicus DEM GLO-30 Public (bucket S3 public, eu-central-1) :
- dalle 1°x1°, nom = coin SUD-OUEST, ex. N48_E002 = lat 48-49 / lon 2-3
- longitudes ouest : W005 (pas E-5)
- océan : pas de dalle si 100 % océan ; dans les dalles côtières, océan = 0.0 exact
- WBM (water body mask) en AUXFILES : 1 = océan, 0 = terre, 2/3 = lac/rivière
"""
import math
import os

# Garde-fou mémoire : limite le cache de blocs GDAL (défaut ~5 % de la RAM
# par processus — catastrophique avec des workers multiples). Doit être défini
# avant la première ouverture de dataset.
os.environ.setdefault("GDAL_CACHEMAX", "128")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

S3_BASE = "https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com"

# Niveaux de hausse du niveau marin (m) — annexe B du brief
LEVELS = [0.5, 1, 2, 3, 5, 10, 20, 30, 40, 50, 60, 66]

# Encodage de la mosaïque : uint16, décimètres, borné à [-100 m, +6400 m]
# (couvre bathymétrie d'estuaire et tous les sommets des Alpes du bbox ;
# 65535 = sentinelle MER reste libre).
SENTINEL_SEA = 65535
CLIP_MIN_M = -100.0
CLIP_MAX_M = 6400.0
SCALE = 10  # décimètres

MOSAIC_RES = 30.0  # mètres, Lambert-93 (EPSG:2154)
MOSAIC_CRS = "EPSG:2154"
PIXEL_AREA_M2 = MOSAIC_RES * MOSAIC_RES  # 900 m²


def encode_elev(elev_m):
    """float m -> uint16 stocké (sans sentinelle)."""
    import numpy as np
    v = np.round((np.asarray(elev_m, dtype=np.float64) - CLIP_MIN_M) * SCALE)
    return np.clip(v, 0, (CLIP_MAX_M - CLIP_MIN_M) * SCALE).astype(np.uint16)


def level_to_stored(level_m):
    """niveau en m -> valeur stockée équivalente (pour comparaison <=)."""
    return int(round((level_m - CLIP_MIN_M) * SCALE))


def decode_elev(stored):
    """uint16 stocké -> float m (sentinelle -> nan)."""
    import numpy as np
    a = np.asarray(stored, dtype=np.float64)
    out = a / SCALE + CLIP_MIN_M
    out = np.where(a == SENTINEL_SEA, np.nan, out)
    return out


def lon_code(lon):
    """-5 -> 'W005', 2 -> 'E002'."""
    if lon < 0:
        return f"W{abs(lon):03d}"
    return f"E{lon:03d}"


def lat_code(lat):
    if lat < 0:
        return f"S{abs(lat):02d}"
    return f"N{lat:02d}"


def tile_base(lat, lon):
    return f"Copernicus_DSM_COG_10_{lat_code(lat)}_00_{lon_code(lon)}_00_DEM"


def dem_url(lat, lon):
    b = tile_base(lat, lon)
    return f"{S3_BASE}/{b}/{b}.tif"


def wbm_url(lat, lon):
    b = tile_base(lat, lon)            # ex. ..._N48_00_W002_00_DEM
    stem = b[: -len("_DEM")]           # ex. ..._N48_00_W002_00
    return f"{S3_BASE}/{b}/AUXFILES/{stem}_WBM.tif"


def tiles_for_bbox(lon_min, lat_min, lon_max, lat_max):
    """Liste des coins SO (lat, lon) des dalles 1° intersectant la bbox."""
    tiles = []
    for lat in range(math.floor(lat_min), math.ceil(lat_max)):
        for lon in range(math.floor(lon_min), math.ceil(lon_max)):
            tiles.append((lat, lon))
    return tiles


def mosaic_grid(lon_min, lat_min, lon_max, lat_max, res=MOSAIC_RES):
    """Grille Lambert-93 alignée sur res mètres, couvrant la bbox 4326.

    Retourne (transform, width, height, bounds_2154).
    """
    from affine import Affine
    from rasterio.warp import transform_bounds

    minx, miny, maxx, maxy = transform_bounds(
        "EPSG:4326", MOSAIC_CRS, lon_min, lat_min, lon_max, lat_max, densify_pts=21
    )
    x0 = math.floor(minx / res) * res
    y0 = math.floor(miny / res) * res
    x1 = math.ceil(maxx / res) * res
    y1 = math.ceil(maxy / res) * res
    width = int(round((x1 - x0) / res))
    height = int(round((y1 - y0) / res))
    transform = Affine(res, 0, x0, 0, -res, y1)
    return transform, width, height, (x0, y0, x1, y1)


def level_dir(level):
    """Nom de dossier pour un niveau : 0.5 -> '0.5', 1 -> '1', 66 -> '66'."""
    return f"{level:g}"


def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p
