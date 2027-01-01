"""Construction de la mosaïque MNT + masque mer à partir des dalles Copernicus GLO-30.

- Stream des dalles via /vsicurl/ (COG, range requests HTTP) : pas de stockage local des sources.
- Reprojection en Lambert-93 (EPSG:2154) à 30 m.
- Encodage uint16 décimètres borné [-10 m, +80 m] ; 65535 = mer (WBM==1 ou zone sans dalle).
- Les zones de la bbox non couvertes par une dalle restent à la sentinelle => mer.

Usage :
  python3 build_mosaic.py --lon-min -2.6 --lat-min 48.3 --lon-max 0.6 --lat-max 49.9 \
      --out ../data/mosaic_pilote.tif [--limit N]
"""
import argparse
import json
import time

import numpy as np
import rasterio
from affine import Affine
from rasterio.warp import reproject, transform_bounds
from rasterio.enums import Resampling

import common as C


def open_remote(url):
    return rasterio.open(f"/vsicurl/{url}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lon-min", type=float, required=True)
    ap.add_argument("--lat-min", type=float, required=True)
    ap.add_argument("--lon-max", type=float, required=True)
    ap.add_argument("--lat-max", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0, help="ne traiter que les N premières dalles (test)")
    ap.add_argument("--log", default=None, help="fichier JSON de log")
    args = ap.parse_args()

    transform, W, H, bounds = C.mosaic_grid(
        args.lon_min, args.lat_min, args.lon_max, args.lat_max
    )
    print(f"Grille mosaïque : {W} x {H} px (@30 m) = {W*H/1e6:.1f} Mpx, bounds {bounds}", flush=True)

    tiles = C.tiles_for_bbox(args.lon_min, args.lat_min, args.lon_max, args.lat_max)
    if args.limit:
        tiles = tiles[: args.limit]
    print(f"{len(tiles)} dalles candidates", flush=True)

    profile = dict(
        driver="GTiff", width=W, height=H, count=1, dtype="uint16",
        crs=C.MOSAIC_CRS, transform=transform,
        tiled=True, blockxsize=512, blockysize=512,
        compress="DEFLATE", predictor=2, BIGTIFF="IF_SAFER",
    )
    log = {"bbox": [args.lon_min, args.lat_min, args.lon_max, args.lat_max],
           "grid": {"width": W, "height": H, "bounds": bounds}, "tiles": []}

    t0 = time.time()
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                      CPL_VSIL_CURL_CHUNK_SIZE=10485760):
        with rasterio.open(args.out, "w+", **profile) as dst:
            # init sentinelle mer, par bandes
            strip = 1024
            fill = np.full((min(strip, H), W), C.SENTINEL_SEA, dtype=np.uint16)
            for r0 in range(0, H, strip):
                h = min(strip, H - r0)
                dst.write(fill[:h], 1, window=((r0, r0 + h), (0, W)))
            print(f"init sentinelle fait ({time.time()-t0:.1f}s)", flush=True)

            for i, (lat, lon) in enumerate(tiles):
                name = f"{C.lat_code(lat)}_{C.lon_code(lon)}"
                t_tile = time.time()
                rec = {"tile": name}
                try:
                    src = open_remote(C.dem_url(lat, lon))
                except rasterio.errors.RasterioIOError as e:
                    rec["status"] = "absente (océan)"
                    log["tiles"].append(rec)
                    print(f"[{i+1}/{len(tiles)}] {name} : absente (océan)", flush=True)
                    continue

                with src:
                    sb = src.bounds  # 4326
                    minx, miny, maxx, maxy = transform_bounds(
                        src.crs, C.MOSAIC_CRS, sb.left, sb.bottom, sb.right, sb.top, densify_pts=21)
                    # fenêtre dans la grille mosaïque, avec marge de 3 px pour
                    # garantir le chevauchement entre dalles voisines (pas de gap)
                    M = 3
                    col0 = int(round((minx - bounds[0]) / C.MOSAIC_RES)) - M
                    col1 = int(round((maxx - bounds[0]) / C.MOSAIC_RES)) + M
                    row0 = int(round((bounds[3] - maxy) / C.MOSAIC_RES)) - M
                    row1 = int(round((bounds[3] - miny) / C.MOSAIC_RES)) + M
                    c0, c1 = max(0, col0), min(W, col1)
                    r0, r1 = max(0, row0), min(H, row1)
                    if c1 <= c0 or r1 <= r0:
                        rec["status"] = "hors grille"
                        log["tiles"].append(rec)
                        print(f"[{i+1}/{len(tiles)}] {name} : hors grille", flush=True)
                        continue
                    win_w, win_h = c1 - c0, r1 - r0
                    win_transform = transform * Affine.translation(c0, r0)

                    elev = src.read(1)  # float32 3600x3600
                    try:
                        wbm_src = open_remote(C.wbm_url(lat, lon))
                        with wbm_src:
                            wbm = wbm_src.read(1)
                        sea_src = (wbm == 1)
                        rec["wbm"] = "ok"
                    except rasterio.errors.RasterioIOError:
                        sea_src = (elev == 0.0)
                        rec["wbm"] = "absent, sea=elev==0"

                    # masque de validité : pixels réellement couverts par la source
                    ones = np.ones(elev.shape, dtype=np.uint8)
                    valid_dst = np.zeros((win_h, win_w), dtype=np.uint8)
                    reproject(ones, valid_dst, src_transform=src.transform, src_crs=src.crs,
                              dst_transform=win_transform, dst_crs=C.MOSAIC_CRS,
                              resampling=Resampling.nearest)

                    elev_dst = np.full((win_h, win_w), np.nan, dtype=np.float32)
                    elev_near = np.full((win_h, win_w), np.nan, dtype=np.float32)
                    sea_dst = np.ones((win_h, win_w), dtype=np.uint8)  # défaut : mer
                    reproject(elev, elev_dst, src_transform=src.transform, src_crs=src.crs,
                              dst_transform=win_transform, dst_crs=C.MOSAIC_CRS,
                              resampling=Resampling.bilinear)
                    reproject(elev, elev_near, src_transform=src.transform, src_crs=src.crs,
                              dst_transform=win_transform, dst_crs=C.MOSAIC_CRS,
                              resampling=Resampling.nearest)
                    reproject(sea_src.astype(np.uint8), sea_dst, src_transform=src.transform,
                              src_crs=src.crs, dst_transform=win_transform, dst_crs=C.MOSAIC_CRS,
                              resampling=Resampling.nearest)

                    # aux bords où le bilinéaire n'écrit pas, on bascule sur nearest
                    elev_final = np.where(np.isnan(elev_dst), elev_near, elev_dst)
                    write_mask = valid_dst.astype(bool) & ~np.isnan(elev_final)
                    elev_filled = np.nan_to_num(elev_final, nan=0.0)
                    new = np.where(sea_dst.astype(bool), C.SENTINEL_SEA,
                                   C.encode_elev(elev_filled)).astype(np.uint16)
                    # fusion avec l'existant : on n'écrit que les pixels couverts
                    old = dst.read(1, window=((r0, r1), (c0, c1)))
                    final = np.where(write_mask, new, old)
                    dst.write(final, 1, window=((r0, r1), (c0, c1)))

                    land = write_mask & ~sea_dst.astype(bool)
                    rec.update(status="ok", window=[r0, r1, c0, c1],
                               land_min_m=round(float(elev_filled[land].min()), 2) if land.any() else None,
                               land_max_m=round(float(elev_filled[land].max()), 2) if land.any() else None,
                               sea_frac=round(float((write_mask & sea_dst.astype(bool)).sum() / max(1, write_mask.sum())), 3),
                               seconds=round(time.time() - t_tile, 1))
                    log["tiles"].append(rec)
                    print(f"[{i+1}/{len(tiles)}] {name} : ok fenetre {win_h}x{win_w} "
                          f"terre[{rec['land_min_m']};{rec['land_max_m']}] m "
                          f"mer={rec['sea_frac']} ({rec['seconds']}s)", flush=True)

    log["total_seconds"] = round(time.time() - t0, 1)
    if args.log:
        with open(args.log, "w") as f:
            json.dump(log, f, indent=1)
    print(f"Terminé en {log['total_seconds']}s -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
