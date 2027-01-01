"""Masque France (métropolitaine + Corse) rasterisé sur la grille de la mosaïque.

Source : Natural Earth 10m admin_0_countries (domaine public).
Le polygone France inclut l'outre-mer, hors bbox => sans effet.

Usage : python3 make_france_mask.py --mosaic ../data/mosaic_pilote_v3.tif \
            --ne-zip ../data/ne_10m_admin_0_countries.zip --out ../data/france_pilote.tif
"""
import argparse
import zipfile

import numpy as np
import rasterio
from rasterio.features import rasterize
import shapefile  # pyshp


def france_rings(ne_zip):
    with zipfile.ZipFile(ne_zip) as z:
        base = [n for n in z.namelist() if n.endswith(".shp")][0][:-4]
        with z.open(base + ".shp") as fshp, z.open(base + ".dbf") as fdbf, \
                z.open(base + ".shx") as fshx:
            r = shapefile.Reader(shp=fshp, dbf=fdbf, shx=fshx)
            fields = [fld[0] for fld in r.fields[1:]]
            idx = fields.index("ADMIN")
            for sr in r.iterShapeRecords():
                if sr.record[idx] == "France":
                    shp = sr.shape
                    pts = shp.points
                    parts = list(shp.parts) + [len(pts)]
                    rings = []
                    for i in range(len(parts) - 1):
                        ring = [tuple(p) for p in pts[parts[i]:parts[i + 1]]]
                        if len(ring) >= 4:
                            rings.append(ring)
                    return rings
    raise RuntimeError("France non trouvée dans Natural Earth")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mosaic", required=True)
    ap.add_argument("--ne-zip", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    rings = france_rings(args.ne_zip)
    print(f"{len(rings)} anneaux France (métropole + Corse + outre-mer)")

    with rasterio.open(args.mosaic) as src:
        W, H, transform, crs = src.width, src.height, src.transform, src.crs

    # reprojection des anneaux 4326 -> CRS de la grille
    from rasterio.warp import transform as warp_transform
    rings_proj = []
    for ring in rings:
        lons = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        xs, ys = warp_transform("EPSG:4326", crs, lons, lats)
        rings_proj.append(list(zip(xs, ys)))

    profile = dict(driver="GTiff", width=W, height=H, count=1, dtype="uint8",
                   crs=crs, transform=transform, tiled=True,
                   blockxsize=512, blockysize=512, compress="DEFLATE")
    geoms = [({"type": "Polygon", "coordinates": [ring]}, 1) for ring in rings_proj]

    total = 0
    with rasterio.open(args.out, "w", **profile) as dst:
        strip = 2048
        for r0 in range(0, H, strip):
            h = min(strip, H - r0)
            win_transform = transform * rasterio.Affine.translation(0, r0)
            arr = rasterize(geoms, out_shape=(h, W), transform=win_transform,
                            fill=0, dtype="uint8")
            dst.write(arr, 1, window=((r0, r0 + h), (0, W)))
            total += int(arr.sum())
    km2 = total * 900 / 1e6
    print(f"France (dans bbox) : {total} px = {km2:,.0f} km² (réf. métro+Corse ~552 000 km²)")


if __name__ == "__main__":
    main()
