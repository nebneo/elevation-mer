"""Calcul des masques de submersion par niveau, modes baignoire et connectivité.

- baignoire      : toute cellule terre dont l'altitude <= niveau est inondée
                   (surestime : inonde aussi les dépressions non connectées à la mer)
- connectivité   : seules les cellules <= niveau ET connectées à l'océan (8-connexité)
                   sont inondées. Algorithme : labeling par bandes horizontales avec
                   fusion des étiquettes aux frontières de bandes (union-find),
                   en 2 passes (mémoire bornée).

La mer (sentinelle 65535) est toujours « inondable » et sert de graine.
On écrit et on statistique uniquement la TERRE inondée (hors mer).

Usage :
  python3 compute_floods.py --mosaic ../data/mosaic_pilote_v3.tif \
      --france-mask ../data/france_pilote.tif --out-dir ../data/floods_pilote \
      --snapshots-dir ../data/snapshots_pilote --snapshot-downsample 1
"""
import argparse
import gc
import json
import os
import time

import numpy as np
import rasterio
from scipy import ndimage

import common as C

STRUCT8 = np.ones((3, 3), dtype=int)


class UF:
    """Union-find paresseux (dictionnaire)."""

    def __init__(self):
        self.parent = {}

    def find(self, x):
        p = self.parent
        root = x
        while True:
            nxt = p.get(root, root)
            if nxt == root:
                break
            root = nxt
        # compression de chemin
        while True:
            nxt = p.get(x, x)
            if nxt == x or nxt == root:
                break
            p[x] = root
            x = nxt
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def chunks(H, chunk_rows):
    for r0 in range(0, H, chunk_rows):
        yield r0, min(r0 + chunk_rows, H)


def read_strip(ds, r0, r1):
    return ds.read(1, window=((r0, r1), (0, ds.width)))


def run_bathtub(mosaic, france, out_path, level_stored, W, H, chunk_rows, stats):
    profile = dict(driver="GTiff", width=W, height=H, count=1, dtype="uint8",
                   crs=mosaic.crs, transform=mosaic.transform, tiled=True,
                   blockxsize=512, blockysize=512, compress="DEFLATE",
                   nbits=1)
    flooded_fr = 0
    flooded_all = 0
    try:
        dst = rasterio.open(out_path, "w", **profile)
    except Exception:
        profile.pop("nbits")
        dst = rasterio.open(out_path, "w", **profile)
    with dst:
        for r0, r1 in chunks(H, chunk_rows):
            stored = read_strip(mosaic, r0, r1)
            sea = stored == C.SENTINEL_SEA
            flood = (stored <= level_stored) & ~sea
            dst.write(flood.astype(np.uint8), 1, window=((r0, r1), (0, W)))
            fr = read_strip(france, r0, r1).astype(bool)
            flooded_fr += int((flood & fr).sum())
            flooded_all += int(flood.sum())
    stats["flooded_france_px"] = flooded_fr
    stats["flooded_total_px"] = flooded_all


def run_connectivity(mosaic, france, out_path, level_stored, W, H, chunk_rows, stats):
    t0 = time.time()
    # ---- passe 1 : labeling par bande, collecte des unions de frontière et des étiquettes mer
    uf = UF()
    offsets = []          # offset global des étiquettes de chaque bande
    ncomps = []
    sea_global_ids = []
    prev_bottom = None    # dernière ligne d'étiquettes de la bande précédente
    prev_offset = 0
    offset = 0
    for r0, r1 in chunks(H, chunk_rows):
        stored = read_strip(mosaic, r0, r1)
        sea = stored == C.SENTINEL_SEA
        floodable = (stored <= level_stored) | sea
        labels, n = ndimage.label(floodable, structure=STRUCT8)
        offsets.append(offset)
        ncomps.append(n)
        if prev_bottom is not None:
            top = labels[0]
            for dc in (-1, 0, 1):
                if dc == 0:
                    a, b = prev_bottom, top
                elif dc == -1:
                    a, b = prev_bottom[1:], top[:-1]
                else:
                    a, b = prev_bottom[:-1], top[1:]
                mask = (a > 0) & (b > 0)
                if mask.any():
                    for x, y in zip(a[mask].tolist(), b[mask].tolist()):
                        uf.union(prev_offset + x, offset + y)
        if sea.any():
            # unique par sous-bandes pour borner le temporaire d'indexation
            parts = []
            for sr0 in range(0, labels.shape[0], 1000):
                sub_sea = sea[sr0:sr0 + 1000]
                if sub_sea.any():
                    parts.append(np.unique(labels[sr0:sr0 + 1000][sub_sea]))
            ids = np.unique(np.concatenate(parts)) if parts else np.array([], dtype=np.int32)
            sea_global_ids.extend((offset + ids).tolist())
        prev_bottom = labels[-1].copy()
        prev_offset = offset
        offset += n
        del labels, floodable, stored, sea
        gc.collect()
    wet_roots = {uf.find(g) for g in sea_global_ids}
    print(f"  passe 1 : {offset} composantes, {len(wet_roots)} racines mouillées "
          f"({time.time()-t0:.1f}s)", flush=True)

    # ---- passe 2 : re-labeling, LUT mouillé/sec, écriture du masque terre inondée
    profile = dict(driver="GTiff", width=W, height=H, count=1, dtype="uint8",
                   crs=mosaic.crs, transform=mosaic.transform, tiled=True,
                   blockxsize=512, blockysize=512, compress="DEFLATE",
                   nbits=1)
    try:
        dst = rasterio.open(out_path, "w", **profile)
    except Exception:
        profile.pop("nbits")
        dst = rasterio.open(out_path, "w", **profile)
    flooded_fr = 0
    flooded_all = 0
    wet_arr = np.array(sorted(wet_roots), dtype=np.int64)
    with dst:
        for bi, (r0, r1) in enumerate(chunks(H, chunk_rows)):
            stored = read_strip(mosaic, r0, r1)
            sea = stored == C.SENTINEL_SEA
            floodable = (stored <= level_stored) | sea
            labels, n = ndimage.label(floodable, structure=STRUCT8)
            assert n == ncomps[bi], "re-labeling incohérent"
            # LUT local -> mouillé ?
            lut = np.zeros(n + 1, dtype=bool)
            if n > 0:
                gids = offsets[bi] + np.arange(1, n + 1, dtype=np.int64)
                roots = np.array([uf.find(int(g)) for g in gids], dtype=np.int64)
                lut[1:] = np.isin(roots, wet_arr)
            flooded = np.empty(labels.shape, dtype=bool)
            for sr0 in range(0, labels.shape[0], 500):  # LUT par sous-bandes (temp int64 borné)
                flooded[sr0:sr0 + 500] = lut[labels[sr0:sr0 + 500]]
            flooded_land = flooded & ~sea
            dst.write(flooded_land.astype(np.uint8), 1, window=((r0, r1), (0, W)))
            fr = read_strip(france, r0, r1).astype(bool)
            flooded_fr += int((flooded_land & fr).sum())
            flooded_all += int(flooded_land.sum())
            del labels, floodable, stored, sea, flooded, flooded_land, fr
            gc.collect()
    stats["flooded_france_px"] = flooded_fr
    stats["flooded_total_px"] = flooded_all
    print(f"  passe 2 + écriture : {time.time()-t0:.1f}s", flush=True)


def render_snapshot(mosaic_path, mask_path, out_png, title, downsample):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with rasterio.open(mosaic_path) as m, rasterio.open(mask_path) as fds:
        H, W = m.height, m.width
        d = downsample
        hs, ws = (H + d - 1) // d, (W + d - 1) // d
        rgb = np.zeros((hs, ws, 3), dtype=np.uint8)  # uint8 : 3 octets/px au lieu de 12
        # lecture par bandes pour limiter la mémoire
        strip = max(d, (2048 // d) * d)
        for r0 in range(0, H, strip):
            r1 = min(r0 + strip, H)
            stored = m.read(1, window=((r0, r1), (0, W)))[::d, ::d]
            flood = fds.read(1, window=((r0, r1), (0, W)))[::d, ::d].astype(bool)
            elev = C.decode_elev(stored).astype(np.float32)
            sea = np.isnan(elev)
            e = np.where(sea, np.float32(0), elev)
            del elev, stored
            # hillshade simple (float32)
            gy, gx = np.gradient(e, np.float32(30.0 * d))
            slope = np.pi / 2 - np.arctan(np.hypot(gx, gy))
            aspect = np.arctan2(-gx, gy)
            az, alt = np.radians(315), np.radians(45)
            shaded = np.sin(alt) * np.sin(slope) + np.cos(alt) * np.cos(slope) * np.cos(az - aspect)
            shaded = np.clip(np.float32(0.35) + np.float32(0.65) * shaded, 0, 1).astype(np.float32)
            del gy, gx, slope, aspect, e
            land_rgb = shaded[..., None] * np.array([0.75, 0.72, 0.65], dtype=np.float32)
            base = np.where(sea[..., None],
                            np.array([0.62, 0.80, 0.90], dtype=np.float32),
                            land_rgb)
            del land_rgb, shaded
            flooded = flood & ~sea
            overlay = np.array([0.05, 0.25, 0.75], dtype=np.float32)
            alpha = np.float32(0.65)
            base[flooded] = base[flooded] * (1 - alpha) + overlay * alpha
            r0s = r0 // d
            n = min(base.shape[0], hs - r0s)
            rgb[r0s:r0s + n, : base.shape[1]] = (base[:n] * 255).astype(np.uint8)
            del base, flood, sea, flooded
            gc.collect()
        bounds = m.bounds
        fig, ax = plt.subplots(figsize=(10, 10 * hs / ws), dpi=110)
        ax.imshow(rgb, extent=[bounds.left / 1000, bounds.right / 1000,
                               bounds.bottom / 1000, bounds.top / 1000])
        ax.set_title(title, fontsize=11)
        ax.set_xlabel("Lambert-93 x (km)")
        ax.set_ylabel("Lambert-93 y (km)")
        fig.tight_layout()
        fig.savefig(out_png)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mosaic", required=True)
    ap.add_argument("--france-mask", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--levels", default=",".join(str(l) for l in C.LEVELS))
    ap.add_argument("--modes", default="connectivity,bathtub")
    ap.add_argument("--chunk-rows", type=int, default=2000)
    ap.add_argument("--snapshots-dir", default=None)
    ap.add_argument("--snapshot-downsample", type=int, default=1)
    ap.add_argument("--snapshot-modes", default="connectivity")
    args = ap.parse_args()

    levels = [float(x) for x in args.levels.split(",")]
    modes = args.modes.split(",")
    C.ensure_dir(args.out_dir)

    mosaic = rasterio.open(args.mosaic)
    france = rasterio.open(args.france_mask)
    W, H = mosaic.width, mosaic.height
    print(f"Mosaïque {W}x{H} = {W*H/1e6:.1f} Mpx ; niveaux {levels} ; modes {modes}", flush=True)

    # surface France de référence
    fr_total = 0
    for r0, r1 in chunks(H, args.chunk_rows):
        fr_total += int(read_strip(france, r0, r1).sum())
    france_km2 = fr_total * C.PIXEL_AREA_M2 / 1e6
    print(f"France dans bbox : {france_km2:,.0f} km²", flush=True)

    # centre de la carte (4326) pour le front
    from rasterio.warp import transform_bounds as tb
    mb = mosaic.bounds
    w, s, e, n = tb(mosaic.crs, "EPSG:4326", mb.left, mb.bottom, mb.right, mb.top)
    center = [(s + n) / 2, (w + e) / 2]

    stats_path = os.path.join(args.out_dir, "stats.json")
    stats = {"meta": {"france_km2": round(france_km2, 1),
                      "pixel_area_m2": C.PIXEL_AREA_M2,
                      "res_m": C.MOSAIC_RES, "crs": C.MOSAIC_CRS,
                      "levels": levels, "modes": modes,
                      "center": center, "zoom": 6,
                      "bounds_4326": [w, s, e, n]},
             "results": {}}
    if os.path.exists(stats_path):
        with open(stats_path) as f:
            stats["results"] = json.load(f).get("results", {})

    for level in levels:
        level_stored = C.level_to_stored(level)
        for mode in modes:
            key = f"{mode}|{C.level_dir(level)}"
            out_path = os.path.join(args.out_dir, f"{mode}_{C.level_dir(level)}.tif")
            png = None
            if args.snapshots_dir and mode in args.snapshot_modes.split(","):
                C.ensure_dir(args.snapshots_dir)
                png = os.path.join(args.snapshots_dir, f"{mode}_{C.level_dir(level)}.png")
            need_compute = not (key in stats["results"] and os.path.exists(out_path))
            need_png = png is not None and not os.path.exists(png)
            if not need_compute and not need_png:
                print(f"{key} déjà calculé, ignoré", flush=True)
                continue
            if need_compute:
                t0 = time.time()
                print(f"== {key} (niveau stocké {level_stored}) ==", flush=True)
                st = {}
                if mode == "bathtub":
                    run_bathtub(mosaic, france, out_path, level_stored, W, H,
                                args.chunk_rows, st)
                else:
                    run_connectivity(mosaic, france, out_path, level_stored, W, H,
                                     args.chunk_rows, st)
                st["flooded_france_km2"] = round(st["flooded_france_px"] * C.PIXEL_AREA_M2 / 1e6, 1)
                st["flooded_total_km2"] = round(st["flooded_total_px"] * C.PIXEL_AREA_M2 / 1e6, 1)
                st["seconds"] = round(time.time() - t0, 1)
                stats["results"][key] = st
                with open(stats_path, "w") as f:
                    json.dump(stats, f, indent=1)
                print(f"   -> France inondée : {st['flooded_france_km2']:,.0f} km² "
                      f"(total bbox {st['flooded_total_km2']:,.0f} km²) [{st['seconds']}s]", flush=True)
            if need_png:
                st = stats["results"][key]
                render_snapshot(args.mosaic, out_path, png,
                                f"{mode} — +{level:g} m — France inondée : "
                                f"{st['flooded_france_km2']:,.0f} km²",
                                args.snapshot_downsample)
                print(f"   snapshot -> {png}", flush=True)

    mosaic.close()
    france.close()
    print("Terminé.", flush=True)


if __name__ == "__main__":
    main()
