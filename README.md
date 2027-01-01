# Élevation Mer — visualisation de scénarios de submersion marine (France)

Application web de **visualisation de scénarios théoriques d'exposition** à la hausse du
niveau marin en France métropolitaine et Corse, de **+0,5 m à +66 m** (fonte totale des
glaces terrestres). Carte zoomable/déplaçable, curseur de niveau, deux modes de calcul,
surface inondée calculée, limites du modèle et attributions affichées en permanence.

> **Ce n'est pas une prévision.** C'est un modèle statique « baignoire / connectivité »
> sur MNT, sans dynamique (vagues, marée, digues, fleuves). Voir [Limites](#limites-du-modèle).

## Lancer la démo

```bash
cd web
python3 -m http.server 8000 --bind 127.0.0.1
```

Puis ouvrir <http://127.0.0.1:8000/> dans un navigateur.
(Le fond de carte OpenStreetMap nécessite une connexion internet ; les tuiles de
submersion et Leaflet sont servis localement, sans clé API.)

Démo pilote Normandie (zone réduite, mêmes données) : <http://127.0.0.1:8000/?tiles=tiles_pilote>

## Fonctionnalités (MVP)

- Carte **zoomable et déplaçable** (Leaflet 1.9.4 vendorisé + fond OSM), zoom jusqu'au
  niveau communal (tuiles Web Mercator z3–z12, 1 px ≈ 27 m à z12 sous nos latitudes)
- **Curseur de niveau +0,5 → +66 m** + saisie libre (alignement sur les 12 niveaux
  précalculés : 0,5 / 1 / 2 / 3 / 5 / 10 / 20 / 30 / 40 / 50 / 60 / 66 m)
- **Mode connectivité hydraulique par défaut** (seules les cellules sous le niveau
  *et connectées à l'océan* sont inondées) ; mode **baignoire** commutables,
  documenté comme surestimant
- **Opacité réglable**, légende
- **Panneau de statistiques** : surface inondée en France (km² et % du territoire
  couvert) pour le niveau et le mode courants
- **Encadré « Limites du modèle »** et **bandeau d'attributions** visibles en permanence

## Résultats (surface inondée en France, sur 547 566 km² couverts)

| Niveau | Connectivité | Baignoire | Écart (dépressions non connectées) |
|---|---|---|---|
| +0,5 m | 1 588 km² | 2 448 km² | 860 km² |
| +1 m | 2 205 km² | 3 218 km² | 1 013 km² |
| +2 m | 4 383 km² | 5 364 km² | 981 km² |
| +3 m | 6 081 km² | 6 673 km² | 592 km² |
| +5 m | 8 233 km² | 8 672 km² | 439 km² |
| +10 m | 12 209 km² | 12 561 km² | 352 km² |
| +20 m | 20 692 km² | 21 120 km² | 428 km² |
| +30 m | 30 838 km² | 31 148 km² | 310 km² |
| +40 m | 41 692 km² | 42 019 km² | 327 km² |
| +50 m | 53 460 km² | 53 784 km² | 324 km² |
| +60 m | 66 041 km² | 66 395 km² | 354 km² |
| +66 m | 74 123 km² (13,5 %) | 74 464 km² | 341 km² |

## Données et licences

| Donnée | Usage | Licence | Accès |
|---|---|---|---|
| **Copernicus DEM GLO-30 Public** (MNS 30 m) | altitudes | Licence Copernicus (gratuite, attribution requise) | bucket S3 public `copernicus-dem-30m` (eu-central-1), sans compte, [Registry of Open Data on AWS](https://registry.opendata.aws/copernicus-dem/) |
| Masque WBM (water body mask) des mêmes dalles | masque mer (classe 1 = océan) | idem | fichiers AUXFILES des dalles |
| **Natural Earth 10m** admin_0 countries | contour France pour les statistiques | domaine public | [naturalearthdata.com](https://www.naturalearthdata.com/) |
| **OpenStreetMap** | fond de carte | ODbL | tuiles tile.openstreetmap.org |
| **Leaflet** 1.9.4 | bibliothèque cartographique | BSD-2-Clause | vendorisé dans `web/vendor/leaflet/` |
| RGE ALTI / MNT LiDAR HD (IGN) | *phase 2 : raffinement 5 m / 1 m des façades côtières* | **Licence Ouverte 2.0** | [data.gouv.fr](https://www.data.gouv.fr/datasets/rge-alti-r), [LiDAR HD](https://www.data.gouv.fr/datasets/mnt-lidar-hd), Géoplateforme `data.geopf.fr` |
| INSEE carroyé 200 m | *phase 2 : population exposée* | Licence Ouverte | insee.fr |

Aucune clé API payante. Toutes les données du MVP sont en licence ouverte/gratuite.

## Méthode

1. **Mosaïque** (`scripts/build_mosaic.py`) : ~110 dalles Copernicus 1°×1° streamées en
   COG via `/vsicurl/` (aucun stockage des sources), reprojetées en **Lambert-93 (EPSG:2154)
   à 30 m**, encodage uint16 en décimètres borné [−100 m, +6400 m], **65535 = sentinelle
   mer** (WBM==1 ou zone sans dalle). Chevauchement de 3 px + masque de validité +
   fusion avec l'existant pour éviter tout artefact de jointure entre dalles.
   Grille France : 42 362 × 38 799 px (1,64 Gpx), bbox lon −5,2…9,9 / lat 41,1…51,3
   (marges océaniques + terres étrangères avec leurs vraies altitudes).
2. **Masque France** (`scripts/make_france_mask.py`) : polygone Natural Earth reprojeté
   et rasterisé sur la grille → 547 566 km² (réf. IGN métro+Corse ≈ 551 695 km², écart
   −0,7 % dû à la généralisation côtière 10 m + rasterisation 30 m).
3. **Masques d'inondation** (`scripts/compute_floods.py`), 12 niveaux × 2 modes :
   - *baignoire* : altitude ≤ niveau (toute dépression inondée → surestime) ;
   - *connectivité* (défaut) : cellules ≤ niveau **ou mer**, composantes connexes
     8-connexité étiquetées par bandes de 2000 lignes avec fusion union-find aux
     frontières, en 2 passes (mémoire bornée ~1,5 Go) ; seules les composantes touchant
     la mer sont inondées. La terre inondée seule est écrite (masque 1 bit) et statistée
     (pixels × 900 m² × masque France).
4. **Tuiles** (`scripts/make_tiles.py`) : reprojection par tuile 256×256 au zoom max (z12),
   puis **pooling max 2×2** des zooms inférieurs (préserve les chenaux fins) ; seules les
   tuiles contenant au moins un pixel inondé sont écrites (PNG RGBA, bleu semi-transparent).
   127 080 tuiles, 546 Mo, 6 workers, cache GDAL borné.
5. **Front** (`web/`) : Leaflet + `stats.json` (généré par le prétraitement).

## Validation effectuée

- **Points altimétriques** sur la mosaïque : Mont Blanc 4 803,5 m (réf. 4 807 m),
  Paris 42 m (MNS, toits inclus), Caen 15 m, Cherbourg 36 m, Carentan 3,8 m,
  Camargue −0,5 m, océan = sentinelle mer.
- **Cohérence des modes** : baignoire ≥ connectivité à chaque niveau, surfaces
  monotones croissantes, écart maximal aux faibles niveaux (dépressions intérieures).
- **Points de submersion à +66 m** : Paris **inondé** (attendu, ~35 m), Tours inondé,
  Orléans/Blois/Toulouse/Lyon/Mont Blanc au sec, Lille inondé (plaine de Flandre) —
  tous conformes aux altitudes connues.
- **Snapshots inspectés** (`data/snapshots_france/`) : rias bretonnes, Loire et Garonne
  en golfe, delta du Rhône, polders du Nord dès +1 m, côtes anglaises/belges modélisées
  avec leurs vraies altitudes ; aucun artefact de jointure de dalles.
- **Comparaison qualitative** avec le [visualiseur BRGM](https://sealevelrise.brgm.fr/slr/)
  et les cartes National Geographic 2013 (+66 m) : mêmes grandes zones (polders, Camargue,
  estuaires, vallées basses). **Écarts attendus et expliqués** : nous utilisons un **MNS**
  30 m (bâti/végétation inclus → submersion sous-estimée en ville) là où le BRGM utilise
  le MNT RGE ALTI 5 m sol nu ; notre zéro est le **niveau marin moyen** (marée non incluse,
  marnage de 0,2 à 8 m selon les façades) ; les **digues ne sont pas modélisées** ;
  résolution 30 m vs 5 m.

## Limites du modèle

- Scénarios **théoriques** d'exposition, pas une prévision ni une étude réglementaire.
- **MNS** Copernicus : bâti et végétation **inclus** → submersion **sous-estimée** en
  zone urbaine et forestière ; petites dépressions derrière digues (ex. polder des
  Moëres) lissées à 30 m. Précision indicative (décimètres à mètres), pas au centimètre.
- 0 = niveau marin **moyen** actuel ; **marée non incluse** ; les zéros altimétrique
  (géoïde EGM2008 pour Copernicus, IGN69 pour l'IGN) et marin ne coïncident pas
  exactement (quelques dizaines de cm).
- **Non simulé** : digues et protections, vagues et surcotes de tempête,
  érosion/sédimentation, remontée des nappes phréatiques et intrusion saline,
  rebond isostatique et subsidence, **propagation dans les fleuves (effet de remous)**.
- Résolution 30 m : effet de bord côtier ±1 pixel (reprojection bilinéaire), petites
  îles et chenaux fins lissés.
- À **+66 m** (fonte totale des glaces — échelle de temps de siècles à millénaires),
  la mer envahit directement les vallées basses : le modèle baignoire/connectivité
  domine et la question du remous fluvial devient secondaire.
- Le curseur s'aligne sur 12 niveaux précalculés (pas de calcul continu à la volée).

## Reproduire les calculs

```bash
cd scripts
# 1. mosaïque France (~10 min, ~3 Go téléchargés en streaming, 1,1 Go sur disque)
python3 build_mosaic.py --lon-min -5.2 --lat-min 41.1 --lon-max 9.9 --lat-max 51.3 \
    --out ../data/mosaic_france.tif --log ../data/log_france.json
# 2. masque France
python3 make_france_mask.py --mosaic ../data/mosaic_france.tif \
    --ne-zip ../data/ne_10m_admin_0_countries.zip --out ../data/france_france.tif
# 3. masques d'inondation 12 niveaux × 2 modes + stats + snapshots (~1 h, reprise
#    automatique via stats.json en cas d'interruption)
python3 compute_floods.py --mosaic ../data/mosaic_france.tif \
    --france-mask ../data/france_france.tif --out-dir ../data/floods_france \
    --snapshots-dir ../data/snapshots_france --snapshot-downsample 4 --chunk-rows 2000
# 4. tuiles Web Mercator z3–z12 (~1–2 h, 6 workers)
python3 make_tiles.py --floods-dir ../data/floods_france \
    --mosaic ../data/mosaic_france.tif --out-dir ../web/tiles --zmax 12 --zmin 3 --workers 6
```

Dépendances : Python 3 + `rasterio` (GDAL), `numpy`, `scipy`, `pillow`, `matplotlib`,
`pyshp` (pip). Garde-fous mémoire intégrés : `GDAL_CACHEMAX` borné, bandes de 2000
lignes, LUT par sous-bandes, snapshots en uint8, `gc.collect()` entre bandes.
Le calcul supporte la **reprise sur interruption** (stats.json incrémental, tuiles
existantes sautées) et tolère la mise en veille de la machine.

## Structure

```
├── scripts/            pipeline de prétraitement (Python/rasterio)
│   ├── common.py       constantes, grille, URLs des dalles, encodage
│   ├── build_mosaic.py mosaïque MNT + masque mer (streaming COG)
│   ├── make_france_mask.py  contour France (Natural Earth)
│   ├── compute_floods.py    masques baignoire/connectivité + stats + snapshots
│   └── make_tiles.py   tuiles PNG Web Mercator (reprojection + pooling)
├── data/               mosaïque, masques, stats.json, snapshots, journal des dalles
│   └── floods_france/  24 masques 1 bit + stats.json (surfaces par niveau/mode)
├── web/                application Leaflet statique
│   ├── index.html / app.js / style.css
│   ├── vendor/leaflet/ Leaflet 1.9.4 local
│   ├── tiles/          127 080 tuiles + stats.json (France)
│   └── tiles_pilote/   démo pilote Normandie (?tiles=tiles_pilote)
└── la-mer-monte-les-fleuves-montent-ils-ce-que-dit-la-recherche.md  (document de référence)
```

## Publier sur GitHub Pages

Le site est publié à **https://nebneo.github.io/elevation-mer/** (repo public
`nebneo/elevation-mer`, GitHub Pages sert le dossier `docs/` de la branche `main`).

Workflow de mise à jour :

```bash
# 1. modifier le site dans web/ (dev local : cd web && python3 -m http.server 8000)
# 2. synchroniser la copie publiée
bash scripts/publish_site.sh
# 3. committer et pousser
git add docs web scripts README.md .gitignore .nojekyll
git commit -m "mise à jour du site"
git push
```

GitHub Pages est activé sur `main` / `docs/` (fichier `.nojekyll` présent pour servir
les fichiers bruts). Limites Pages : ~1 Go de site et ~10 Go/mois de bande passante
(soft) — le site pèse ~185 Mo de fichiers réels. `data/` et `web/tiles*` sont exclus
du repo via `.gitignore` (artefacts locaux régénérés par les scripts).

## Pistes phase 2

- Raffinement des façades côtières en **5 m voire 1 m** (RGE ALTI / LiDAR HD IGN,
  Licence Ouverte 2.0) — corrige le biais MNS en zone urbaine
- Population exposée (croisement **INSEE carroyé 200 m**)
- Recherche d'adresse/commune (API Adresse, Base Adresse Nationale)
- Comparaison de deux niveaux (balayage), export PNG/GeoJSON
- Option **marée** (pleine mer de vive-eau) et curseur continu via petit backend
- Validation croisée chiffrée avec le visualiseur BRGM et Géorisques
