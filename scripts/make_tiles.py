"""Génération des tuiles PNG Web Mercator (slippy map) depuis les masques d'inondation.

- zoom max (--zmax) : reprojection directe du masque source (Lambert-93) par tuile 256×256
- zooms inférieurs : pooling 2×2 (max) des tuiles filles -> préserve les chenaux fins
- les tuiles sans pixel inondé ne sont pas écrites (404 côté client, tuile blanche)
- parallélisme multi-processus (--workers)

Usage :
  python3 make_tiles.py --floods-dir ../data/floods_pilote_v2 \
      --mosaic ../data/mosaic_pilote_v5.tif --out-dir ../web/tiles --zmax 12 --workers 8
"""
import argparse
import math
import os
from multiprocessing import Pool

import numpy as np
import rasterio
from affine import Affine
from PIL import Image
from rasterio.warp import reproject, transform_bounds
from rasterio.enums import Resampling

import common as C

ORIGIN = 20037508.342789244  # demi-tour du monde en EPSG:3857
FLOOD_RGBA = (30, 100, 210, 150)

_G = {}  # globals par worker


def init_worker(mask_path, mosaic_bounds_2154):
    os.environ["GDAL_CACHEMAX"] = "64"  # cache GDAL borné par worker
    _G["mask"] = rasterio.open(mask_path)
    _G["mbounds"] = mosaic_bounds_2154


def zoom_res(z):
    return 2 * ORIGIN / (256 * 2 ** z)


def tile_range(bounds_3857, z):
    minx, miny, maxx, maxy = bounds_3857
    res = zoom_res(z)
    n = 2 ** z
    x0 = max(0, int(math.floor((minx + ORIGIN) / (256 * res))))
    x1 = min(n - 1, int(math.floor((maxx + ORIGIN) / (256 * res))))
    y0 = max(0, int(math.floor((ORIGIN - maxy) / (256 * res))))
    y1 = min(n - 1, int(math.floor((ORIGIN - miny) / (256 * res))))
    return x0, x1, y0, y1


def tile_bounds_3857(x, y, z):
    res = zoom_res(z)
    left = -ORIGIN + x * 256 * res
    top = ORIGIN - y * 256 * res
    return left, top - 256 * res, left + 256 * res, top  # minx, miny, maxx, maxy


def render_tile_from_source(task):
    """Reprojection directe du masque source pour une tuile (z, x, y)."""
    z, x, y, out_dir = task
    out_path = os.path.join(out_dir, str(z), str(x), f"{y}.png")
    if os.path.exists(out_path):
        return 0
    ds = _G["mask"]
    left, bottom, right, top = tile_bounds_3857(x, y, z)
    # fenêtre source dans le masque (Lambert-93), marge 2 px
    minx, miny, maxx, maxy = transform_bounds("EPSG:3857", ds.crs, left, bottom, right, top,
                                              densify_pts=21)
    mb = _G["mbounds"]
    res = C.MOSAIC_RES
    c0 = int(math.floor((minx - mb[0]) / res)) - 2
    c1 = int(math.ceil((maxx - mb[0]) / res)) + 2
    r0 = int(math.floor((mb[3] - maxy) / res)) - 2
    r1 = int(math.ceil((mb[3] - miny) / res)) + 2
    c0, c1 = max(0, c0), min(ds.width, c1)
    r0, r1 = max(0, r0), min(ds.height, r1)
    if c1 <= c0 or r1 <= r0:
        return 0
    arr = ds.read(1, window=((r0, r1), (c0, c1)))
    if not arr.any():
        return 0  # tuile vide : pas de PNG
    src_transform = ds.transform * Affine.translation(c0, r0)
    res_z = zoom_res(z)
    dst_transform = Affine(res_z, 0, left, 0, -res_z, top)
    dst = np.zeros((256, 256), dtype=np.uint8)
    reproject(arr, dst, src_transform=src_transform, src_crs=ds.crs,
              dst_transform=dst_transform, dst_crs="EPSG:3857",
              resampling=Resampling.nearest)
    if not dst.any():
        return 0
    rgba = np.zeros((256, 256, 4), dtype=np.uint8)
    rgba[dst > 0] = FLOOD_RGBA
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(out_path, optimize=True)
    return 1


def render_tile_pooled(task):
    """Tuile de zoom z obtenue par pooling max 2x2 des 4 tuiles filles (z+1)."""
    z, x, y, out_dir = task
    out_path = os.path.join(out_dir, str(z), str(x), f"{y}.png")
    if os.path.exists(out_path):
        return 0
    child_dir = os.path.join(out_dir, str(z + 1))
    parent = np.zeros((256, 256), dtype=bool)
    for dx in (0, 1):
        for dy in (0, 1):
            p = os.path.join(child_dir, str(2 * x + dx), f"{2 * y + dy}.png")
            if not os.path.exists(p):
                continue
            im = np.array(Image.open(p).convert("RGBA"))
            flooded = im[..., 3] > 0
            # downsample 2x2 max -> 128x128
            small = flooded.reshape(128, 2, 128, 2).max(axis=(1, 3))
            parent[dy * 128:(dy + 1) * 128, dx * 128:(dx + 1) * 128] = small
    if not parent.any():
        return 0
    rgba = np.zeros((256, 256, 4), dtype=np.uint8)
    rgba[parent] = FLOOD_RGBA
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(out_path, optimize=True)
    return 1


def process_mask(mask_path, out_dir, mosaic_bounds_2154, zmin, zmax, workers):
    mode_level = os.path.basename(mask_path).replace(".tif", "")
    mode, level = mode_level.split("_", 1)
    tile_dir = os.path.join(out_dir, mode, level)
    bounds_3857 = transform_bounds(mosaic_bounds_2154[4], "EPSG:3857",
                                   *mosaic_bounds_2154[:4], densify_pts=21)
    total = 0
    with Pool(workers, initializer=init_worker,
              initargs=(mask_path, mosaic_bounds_2154)) as pool:
        for z in range(zmax, zmin - 1, -1):
            x0, x1, y0, y1 = tile_range(bounds_3857, z)
            tasks = [(z, x, y, tile_dir)
                     for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
            if z == zmax:
                fn = render_tile_from_source
            else:
                fn = render_tile_pooled
            written = sum(pool.map(fn, tasks, chunksize=64))
            total += written
            print(f"  {mode_level} z{z}: {len(tasks)} tuiles candidates, {written} écrites",
                  flush=True)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--floods-dir", required=True)
    ap.add_argument("--mosaic", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--zmin", type=int, default=3)
    ap.add_argument("--zmax", type=int, default=12)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--only", default=None, help="filtre ex. 'connectivity_5'")
    args = ap.parse_args()

    with rasterio.open(args.mosaic) as m:
        b = m.bounds
        mosaic_bounds = (b.left, b.bottom, b.right, b.top, m.crs)

    masks = sorted(f for f in os.listdir(args.floods_dir) if f.endswith(".tif"))
    if args.only:
        masks = [f for f in masks if args.only in f]
    print(f"{len(masks)} masques à tuiler (z{args.zmin}..z{args.zmax})", flush=True)
    grand = 0
    for f in masks:
        n = process_mask(os.path.join(args.floods_dir, f), args.out_dir,
                         mosaic_bounds, args.zmin, args.zmax, args.workers)
        grand += n
        print(f"{f}: {n} tuiles", flush=True)
    # stats.json pour le front
    import shutil
    src_stats = os.path.join(args.floods_dir, "stats.json")
    if os.path.exists(src_stats):
        shutil.copy(src_stats, os.path.join(args.out_dir, "stats.json"))
    print(f"Total {grand} tuiles écrites.", flush=True)


if __name__ == "__main__":
    main()
