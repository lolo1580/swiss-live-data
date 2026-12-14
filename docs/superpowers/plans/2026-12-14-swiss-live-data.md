# Swiss Live Data — Plan d'implémentation

> **Pour l'agent exécutant :** sous-skill requis : `executing-plans` (exécution inline) ou `subagent-driven-development` (tâche par tâche + revue). Les étapes sont des cases `- [ ]` à cocher.
>
> **Spec de référence :** `AGENTS.md` (racine du dépôt). Ce plan argumente depuis cette spec ; l'exécutant lit les deux.

**Goal :** dashboard cartographique temps réel auto-hébergé de la Suisse, alimenté exclusivement par `api3.geo.admin.ch` / `data.geo.admin.ch`, avec horodatage réel des données visible en permanence.

**Architecture :** un backend FastAPI unique (image commune) décliné en trois rôles de conteneurs — `api` (HTTP + SSE), `live_poller` (GeoJSON live, 5 min), `stac_fetcher` (jeux statiques STAC, 24 h) — devant un Valkey/Redis qui porte le cache, les verrous de single-flight et le bus SSE. Le frontend React/MapLibre ne parle qu'au backend : aucun accès direct du navigateur à `geo.admin.ch`.

**Tech Stack :** Python 3.12 · FastAPI · httpx · Pydantic v2 · redis-py asyncio · pyproj · (GDAL `ogr2ogr` dans l'image) · React 19 + TypeScript + Vite · Tailwind · MapLibre GL JS v6 (ESM only) · Valkey 8 · Docker Compose · pytest / ruff / mypy strict.

---

## Vérification des identifiants (faite le 2026-12-14, à recontrôler en début de M1)

Source de vérité : `https://api3.geo.admin.ch/rest/services/all/MapServer/layersConfig?lang=fr` (896 couches, propriétés `type`, `geojsonUrl`, `format`, `updateDelay`). Constats mesurés :

| ID listé dans AGENTS.md | Présent ? | `type` réel | Transport retenu |
|---|---|---|---|
| `ch.swisstopo.pixelkarte-farbe` | oui | `wmts` (jpeg) | WMTS raster 3857 |
| `ch.swisstopo.swissimage` | oui | `wmts` (jpeg) | WMTS raster 3857 |
| `ch.bazl.luftfahrtkarten-icao` | oui | `wmts` (png) | WMTS raster 3857 |
| `ch.meteoschweiz.messwerte-aktuell` | **non** | absent de `layersConfig` ; `MapServer` → `400 No Vector Table` | **remplacé** par 5 IDs réels (voir ci-dessous) |
| `ch.meteoschweiz.ogd-radar-precip` | oui (STAC) | collection STAC, 864 assets HDF5/jour | STAC + décodage HDF5 (M4) |
| `ch.meteoschweiz.ogd-radar-hail` | oui (STAC) | idem | idem |
| `ch.bafu.hydroweb-messstationen_zustand` | oui | `geojson` + `geojsonUrl` (EPSG:2056) | fichier GeoJSON live |
| `ch.bafu.hydroweb-warnkarte_national` | oui | `geojson` + `geojsonUrl` (EPSG:2056) | fichier GeoJSON live |
| `ch.vbs.schiessanzeigen` | oui | `wmts` (png) + STAC (`gdb.zip`, `csv`) | WMTS + CSV d'attributs |
| `ch.bag.radioaktivitaet-atmosphaere` | oui | `wms` (png) + STAC (`csv` WGS84) | WMS + points CSV |
| `ch.bazl.flugplaetze-heliports` | oui | `wmts` (png) + STAC (`gpkg`) | WMTS + vecteur GPKG |
| `ch.bazl.luftfahrthindernis` | oui | `wms` (png) + STAC (`aixm`/`kmz`) | WMS (vecteur en option M5) |
| `ch.bakom.standorte-mobilfunkanlagen` | oui | `wmts` (png) + STAC (`json` 2056, 26,7 Mo) | WMTS + vecteur JSON |
| `ch.bakom.richtfunkverbindungen` | oui | `wms` (png) + STAC (`json` 2056, 0,6 Mo) | WMS + vecteur JSON |
| `ch.babs.notfalltreffpunkte` | oui | `wms` (png) + STAC (`geojson` 2056) | WMS + vecteur GeoJSON |
| `ch.bfe.ladestellen-elektromobilitaet` | oui | `geojson` (30 s, 25 Mo, 4326) | fichier GeoJSON live |
| `ch.bfe.elektrizitaetsproduktionsanlagen` | oui | `wms` (png) + STAC (`gpkg`) | WMS + vecteur GPKG |
| `ch.bfe.windenergieanlagen` | oui | `wms` (png) + STAC (`gpkg`) | WMS + vecteur GPKG |
| `ch.bfe.kernkraftwerke` | oui | `wmts` (png) + STAC (`gpkg`) | WMTS + vecteur GPKG |
| `ch.bfe.stauanlagen-bundesaufsicht` | oui | `wmts` (png) + STAC (`gpkg`) | WMTS + vecteur GPKG |
| `energiedashboard.admin.ch` | **non** (hôte réel : `energiedashboard.ch`, SPA) | pas d'API JSON annoncée | source à confirmer (M7) |
| `ch.bav.schienennetz` | oui | `wmts` (png) | WMTS raster (fond) |
| `ch.bav.haltestellen-oev` | oui | `wmts` (png) | WMTS raster (fond) |
| `opentransportdata.swiss` | oui, clé requise | Protobuf (`/la/gtfs-rt`, `/la/gtfs-sa`), XML (`/la/siri-sx`) | **pas de positions de véhicules** (cf. AGENTS.md §7) |

**Substitution MeteoSwiss (intention « temp, vent, rafales, QNH, pluie » préservée à l'identique) :**

| Paramètre | ID réel | Propriété `value` | Unité |
|---|---|---|---|
| Température 2 m | `ch.meteoschweiz.messwerte-lufttemperatur-10min` | `tre200s0` | °C |
| Vitesse du vent | `ch.meteoschweiz.messwerte-windgeschwindigkeit-kmh-10min` | `fu3010z0` | km/h |
| Rafales 1 s | `ch.meteoschweiz.messwerte-wind-boeenspitze-kmh-10min` | `fu3010z1` | km/h |
| Pression QNH | `ch.meteoschweiz.messwerte-luftdruck-qnh-10min` | `pp0qnhs0` | hPa |
| Précipitations 10 min | `ch.meteoschweiz.messwerte-niederschlag-10min` | `rre150z0` | mm |

Chacune expose un `geojsonUrl` (ex. `https://data.geo.admin.ch/ch.meteoschweiz.messwerte-lufttemperatur-10min/ch.meteoschweiz.messwerte-lufttemperatur-10min_fr.json`), 152 stations, `creation_time` + `reference_ts` par station, `updateDelay` = 300 000 ms.

**Contraintes fair-use constatées** (`https://api3.geo.admin.ch/llms.txt`) et intégrées à l'architecture :

1. `identify` / `find` / `search` = usage interactif uniquement, 200 features max, **aucun balayage de bbox**. Vérifié : les couches `geojson` et `wms` ne sont pas dans PostGIS (`400 No GeoTable`) — **le backend n'appellera jamais `identify`**.
2. Jeu complet d'une couche = téléchargement STAC. Collection STAC ≠ layer ID → résolution via `/MapServer/{layerId}/legend`.
3. `User-Agent` nommant l'application + un contact obligatoire.
4. `429` → backoff exponentiel ; `403` → arrêt immédiat.

---

## Arborescence cible

```
swiss_live_data/
├── AGENTS.md
├── README.md
├── .env.example
├── docker-compose.yml
├── .dockerignore  .gitignore
├── backend/
│   ├── Dockerfile                 # multi-stage, builder uv + runtime slim, non-root
│   ├── pyproject.toml  uv.lock
│   ├── app/
│   │   ├── main.py                # app FastAPI, lifespan, routers
│   │   ├── config.py              # pydantic-settings (.env)
│   │   ├── logging.py             # structlog JSON
│   │   ├── catalog.py             # registry des couches + fusion layersConfig
│   │   ├── geo.py                 # pyproj 2056↔4326, bbox, simplification
│   │   ├── cache.py               # client redis, clés, TTL, single-flight, générations
│   │   ├── sse.py                 # broker pub/sub + flux
│   │   ├── normalize.py           # normaliseurs par couche (contrat MapLibre)
│   │   ├── upstream.py            # httpx client, UA, ETag, backoff 429/403
│   │   ├── feeds/
│   │   │   ├── base.py            # Protocol Feed, dataclass Snapshot
│   │   │   ├── geojson_live.py    # geojsonUrl + reprojection + fusion météo
│   │   │   ├── stac_static.py     # assets STAC → GeoJSON 4326
│   │   │   ├── raster_proxy.py    # WMTS / WMS → tuiles 3857 cachées
│   │   │   ├── ofs.py             # OFS DAM API + jointure BFS_NR (M6)
│   │   │   ├── charging.py        # bornes : statique 24 h + statut 2 min (M7)
│   │   │   ├── energy.py          # production MW + /api/v1/energy/overview (M7)
│   │   │   ├── gtfs_static.py     # GTFS-Suisse → stops/routes/trips (M8)
│   │   │   ├── transit.py         # GTFS-RT + SIRI-SX, mode dégradé (M8)
│   │   │   └── radar.py           # HDF5 → PNG (M4)
│   │   ├── workers/
│   │   │   ├── live_poller.py     # boucle 300 s, alignée
│   │   │   └── stac_fetcher.py    # boucle 24 h
│   │   └── api/
│   │       ├── routes_health.py   # /api/health /api/ready
│   │       ├── routes_layers.py   # /api/layers, /{id}/geojson, /{id}/meta
│   │       ├── routes_tiles.py    # /api/tiles/..., /api/wms/...
│   │       ├── routes_stream.py   # /api/stream (SSE)
│   │       ├── routes_status.py   # /api/status
│   │       ├── routes_energy.py   # /api/v1/energy/overview (M7)
│   │       └── routes_ingest.py   # /api/ingest/{feed_id} (extensibilité)
│   └── tests/                     # unit + intégration (fixtures enregistrées)
├── frontend/
│   ├── Dockerfile                 # build vite + nginx
│   ├── package.json  vite.config.ts  tailwind.config.ts  tsconfig.json
│   └── src/
│       ├── main.tsx  App.tsx
│       ├── map/MapView.tsx  map/sources.ts  map/paint.ts
│       ├── panels/LayerPanel.tsx  panels/Legend.tsx  panels/StatusBar.tsx  panels/FeaturePopup.tsx
│       ├── lib/sse.ts  lib/layers.ts  lib/legend.ts  lib/format.ts
│       └── types.ts
└── docs/
    ├── architecture.drawio
    └── superpowers/plans/2026-12-14-swiss-live-data.md
```

---

## Étape 1 — Architecture Docker & backend FastAPI

### 1.1 Découpage des services

Une seule image backend, trois rôles (même code, `command` différent) — évite la dérive de versions entre producteur et consommateur du cache.

| Service | Image / commande | Rôle | Port | Dépend de |
|---|---|---|---|---|
| `cache` | `valkey/valkey:8-alpine` | cache + bus + verrous | interne 6379 | — |
| `api` | backend · `uvicorn app.main:app` | REST, SSE, proxy tuiles | 8080 publié | cache (healthy) |
| `live_poller` | backend · `python -m app.workers.live_poller` | GeoJSON live 300 s | — | cache (healthy) |
| `stac_fetcher` | backend · `python -m app.workers.stac_fetcher` | jeux statiques 24 h | — | cache (healthy) |
| `frontend` | nginx + build Vite | SPA statique, reverse-proxy `/api` → `api` | 8081 publié | api (healthy) |

Règles Compose (AGENTS.md) : `restart: unless-stopped`, `healthcheck` sur les 4 services, réseau dédié `sld-net`, volume nommé `sld-cache` (AOF) et `sld-tiles` (cache tuiles disque), `env_file: .env`, **aucun port publié inutile** (cache injoignable de l'extérieur).

Variables `.env.example` : `SLD_HTTP_USER_AGENT`, `SLD_CONTACT_URL`, `SLD_REDIS_URL`, `SLD_LIVE_TTL_S=900`, `SLD_LIVE_INTERVAL_S=300`, `SLD_STATIC_TTL_S=93600`, `SLD_STATIC_CRON=30 3 * * *`, `SLD_CHARGING_INTERVAL_S=120`, `SLD_TRANSIT_INTERVAL_S=30`, `OPENTRANSPORT_API_KEY=`, `SLD_INGEST_TOKEN`, `SLD_ENABLE_RADAR=false`, `SLD_ENABLE_OBSTACLE_VECTOR=false`, `SLD_LOG_LEVEL=INFO`.

**Règle transverse d'activation (AGENTS.md §4)** : tout connecteur à clé est conditionné à la présence de sa variable (`OPENTRANSPORT_API_KEY`, et toute clé future). Variable absente ou vide → connecteur `disabled` au démarrage, **aucune** requête, **aucune** tâche planifiée, `/api/status` renvoie `state: "disabled"` / `reason: "missing_key"`, badge UI. Un test de démarrage sans clé fait partie de la définition de « fini » de chaque connecteur concerné. Aucune clé de repli, aucune clé de test upstream, jamais de clé dans les logs ou une réponse HTTP.

### 1.2 Stratégie de cache Redis différenciée

Plusieurs familles de fraîcheur, une seule convention de clés :

| Famille | Contenu | Intervalle de rafraîchissement | TTL Redis | Justification |
|---|---|---|---|---|
| **Live** | MeteoSwiss (5 couches fusionnées), hydroweb `_zustand`, hydroweb `_warnkarte_national`, avis de tir (attributs) | 300 s (aligné, voir 1.4) | **900 s** (3× l'intervalle) | tolère 2 cycles upstream manqués avant `stale` |
| **Statique** | BAZL aérodromes, BAKOM mobile + faisceaux, BABS PRU, BAG radioactivité, obstacles | 24 h (03:30 UTC) | **93 600 s** (26 h) | marge de 2 h si un téléchargement échoue |
| Tuiles WMTS fond | 3 fonds de carte | à la demande | 604 800 s (7 j) | tuiles `current` quasi immuables |
| Tuiles WMS calque | obstacles, faisceaux, PRU, radioactivité | à la demande | 86 400 s | couches statiques symbolisées |
| Choroplèthes OFS | polygones communaux/cantonaux joints aux indicateurs BFS | 12 h | 43 200 s | cadence de publication OFS (cf. AGENTS.md §5) |
| Bornes : statique | métadonnées DIEMO des stations (adresse, exploitant) | 24 h | 93 600 s | ne change qu'à l'ouverture/fermeture d'une station |
| Bornes : disponibilité | `location_id` + `Availability` + `power_kw` | 120 s | 360 s | 3× l'intervalle ; upstream rafraîchi toutes les 30 s |
| Transports : GTFS-RT | retards par arrêt joints au GTFS-Static | **30 s** (plancher) | 90 s | upstream caché 30 s, plafond 2 req/min |
| Transports : SIRI-SX | alertes actives | 300 s | 900 s | spécification §7 |
| Transports : GTFS-Static | arrêts, lignes, courses | 24 h | 93 600 s | référentiel millésimé (horaire) |
| Production électrique | 4 couches BFE (MW installés) | 24 h | 93 600 s | jeux annuels |
| Radar (M4) | image recolorée du dernier pas de 5 min | 300 s | 240 s | pas de temps natif |

**Cadence d'abord, TTL ensuite.** Chaque feed déclare sa cadence ; le TTL en découle (`3 × cadence`, minimum une cadence + marge) et `stale` se calcule relativement à elle, jamais en absolu.

| Classe | Cadence | TTL | Exemples |
|---|---|---|---|
| `live` | 30 s – 10 min | 3× l'intervalle (90–900 s) | météo, bornes, GTFS-RT, radar |
| `quotidien` | 24 h | 26 h | STAC statique, GTFS-Static, production |
| `hebdo` | 7 j | 8 j | séries hebdomadaires OFS, occupation des lacs |
| `mensuel` | 30 j | 32 j | chômage, indicateurs conjoncturels |
| `annuel` | 365 j | 366 j | population, PIB, découpages, inventaires |

Règle d'affichage : l'UI montre toujours **cadence + âge**, et n'affiche un avertissement que si l'âge dépasse la cadence. Un jeu annuel à 312 jours est vert.

Clés (namespace strict, pas de clé sans TTL) :

```
sld:layer:{layer_id}:data        # FeatureCollection normalisée (JSON compact)
sld:layer:{layer_id}:meta        # {generation, source_timestamp, fetched_at, feature_count, stale, checksum, error}
sld:layer:{layer_id}:gen         # compteur INCR, sert d'id SSE
sld:lock:fetch:{layer_id}        # SET NX PX 60000, single-flight inter-workers
sld:tile:wmts:{layer}:{z}:{x}:{y}:{ext}
sld:tile:wms:{layer}:{z}:{x}:{y}
sld:feed:local:{feed_id}         # flux poussé (étape 4)
sld:status:circuit:{layer_id}    # {open_until, reason} après 403/429 persistant
```

Politique de panne (AGENTS.md « aucune donnée fictive ») :
- fetch en échec → **on conserve** `data` et `meta`, on met `stale: true`, `error: "<code>"`, on émet un événement `status` sévérité `warn`.
- au-delà de 3 intervalles sans succès → `stale: true` + `severity: error`, l'UI garde la dernière donnée valide et affiche son âge réel.
- jamais de valeur inventée, jamais de suppression silencieuse d'une couche.

### 1.3 Format des événements SSE

Endpoint : `GET /api/stream?layers=<id,id,…>` (filtre optionnel ; sans filtre, tout le catalogue).

**Décision de conception :** le SSE ne transporte **pas** les données, seulement des métadonnées. Une FeatureCollection fait 170 Ko à 950 Ko ; `EventSource` ne doit pas servir de canal de données. Le client reçoit l'événement puis fait un `GET /api/layers/{id}/geojson` (HTTP/2 + cache navigateur).

Types d'événements :

| `event:` | Quand | Données |
|---|---|---|
| `hello` | à l'ouverture du flux | `{server_time, catalog_version, layers:[{id,interval_s}]}` |
| `snapshot` | à l'ouverture, une fois par couche | `{layer_id, generation, source_timestamp, fetched_at, stale, feature_count, payload_ref}` |
| `update` | nouvelle génération disponible | idem `snapshot` + `previous_generation` |
| `status` | panne, reprise, backoff | `{layer_id, severity: info\|warn\|error, code, message, retry_at}` |
| `heartbeat` | toutes les 15 s | `{server_time}` |

Enveloppe : `id: <generation globale croissante>` (permet `Last-Event-ID` et reprise), `retry: 5000`. Le client se réabonne avec `Last-Event-ID`, le serveur ne renvoie que les couches dont la génération a changé.

### 1.4 Ordonnancement

- `live_poller` : un ordonnanceur **par feed**, tick de 5 s, chaque entrée de `feeds.yaml` portant son `interval_s` (300 s pour MétéoSuisse et hydroweb, 120 s pour les bornes de recharge). Les feeds à 300 s sont alignés sur les pas de 5 min de MétéoSuisse (`now % 300 < 5`) ; les autres dérivent librement. Verrou `sld:lock:fetch:{feed_id}` par feed, `asyncio.gather` borné par la semaphore 5.
- `stac_fetcher` : **un cron par jeu**, dérivé de sa cadence — quotidien `30 3 * * *`, hebdomadaire `0 4 * * 1`, mensuel `15 4 1 * *`, annuel `30 4 2 1 *` — plus un passage au démarrage si le cache est vide (démarrage à froid utilisable en < 60 s). Le worker ne traite que les jeux dont l'échéance est atteinte.
- Les deux workers publient sur `sld:sse` (Redis Pub/Sub) ; l'`api` relaie vers les flux ouverts → pas d'état partagé en mémoire, redémarrage indolore.

**Livrable :** `docker compose up` → 5 conteneurs `healthy`, `/api/health` et `/api/ready` verts, `docker compose config` sans secret.

---

## Étape 2 — Intégration `api3.geo.admin.ch` et `data.geo.admin.ch/api/stac/*`

### 2.1 Résolution du transport sans identifiants en dur

`app/catalog.py` charge une fois par 24 h `https://api3.geo.admin.ch/rest/services/all/MapServer/layersConfig?lang=fr` (516 Ko) et **fusionne** avec le registry curé (les 15 IDs d'AGENTS.md + les 5 IDs météo réels). Le registry fixe : catégorie UI, ordre, couleur, légende, normaliseur. `layersConfig` fournit : `type`, `geojsonUrl`, `format`, `attribution`, `updateDelay`, `label`.

=> Si swisstopo change un `geojsonUrl`, le service se répare seul ; une couche disparue du catalogue est signalée en `status: error` au lieu de casser le démarrage.

### 2.2 Table d'accès par couche (WGS84 / Web Mercator)

Toutes les géométries servies au frontend sont en **EPSG:4326** (GeoJSON) ; les tuiles sont demandées en **EPSG:3857** (seule projection supportée par MapLibre). `pyproj` fait la conversion `EPSG:2056 → EPSG:4326` avec `Transformer.from_crs(..., always_xy=True)`.

| Couche | Requête exacte | Sortie |
|---|---|---|
| Fonds WMTS | `https://wmts.geo.admin.ch/1.0.0/{layer}/default/current/3857/{z}/{x}/{y}.{ext}` — `jpeg` (pixelkarte, swissimage), `png` (icao) | tuile raster proxifiée |
| Calques WMS | `https://wms.geo.admin.ch/?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS={layer}&STYLES=&CRS=EPSG:3857&BBOX={bbox-epsg-3857}&WIDTH=512&HEIGHT=512&FORMAT=image/png&TRANSPARENT=TRUE` | tuile raster proxifiée (validé pour les 4 calques) |
| Météo (5 couches) | `GET https://data.geo.admin.ch/{layer}/{layer}_fr.json` | 152 points, `station_name`, `value`, `unit`, `reference_ts`, `altitude` |
| Hydroweb `_zustand` | `GET https://data.geo.admin.ch/ch.bafu.hydroweb-messstationen_zustand/ch.bafu.hydroweb-messstationen_zustand_fr.json` | 197 points, `name`, `quant-class`, `station_symbol`, `w-typ` |
| Hydroweb `_warnkarte_national` | `…/ch.bafu.hydroweb-warnkarte_national_fr.json` | 93 polygones, `text`, `ws-class`, `description` |
| Avis de tir | tuile WMTS + `https://data.geo.admin.ch/ch.vbs.schiessanzeigen/schiessanzeigen/schiessanzeigen.csv` | zones + attributs `SPL`/`BSZ` (dates, PDF) |
| Aérodromes | tuile WMTS + `…/flugplaetze-heliports/flugplaetze-heliports_2056.gpkg` (0,1 Mo) | vecteur 2056 → 4326 |
| Obstacles | tuile WMS ; vecteur optionnel `…/luftfahrthindernis_4326.kmz` (KML 410 Mo décompressé) | WMS par défaut |
| Antennes mobiles | tuile WMTS + `…/standorte-mobilfunkanlagen_2056.json` (26,7 Mo) | vecteur 2056 → 4326, décimation serveur |
| Faisceaux hertziens | tuile WMS + `…/richtfunkverbindungen_2056.json` (0,6 Mo) | vecteur 2056 → 4326 |
| PRU | tuile WMS + `…/notfalltreffpunkte.geojson` (1,4 Mo, 2056) | vecteur 2056 → 4326 |
| Radioactivité | tuile WMS + `…/radioaktivitaet-atmosphaere_2056.csv` (0,1 Mo, déjà WGS84) | points + valeurs par nucléide |
| Découpages + OFS | géométries : STAC `ch.swisstopo.swissboundaries3d`, item annuel le plus récent, asset `*.gpkg.zip` (2056) ; indicateurs : `GET https://dam-api.bfs.admin.ch/hub/api/dam/assets?language=fr` puis lien `rel="master"` | polygones 4326 joints sur `BFS_NR` |
| Bornes de recharge | `GET https://data.geo.admin.ch/ch.bfe.ladestellen-elektromobilitaet/data/ch.bfe.ladestellen-elektromobilitaet_fr.json` (25 Mo, 0,8 Mo gzip, 4326, upstream 30 s) | 9 258 points + `power_kw` extrait du HTML |
| Production électrique | tuiles WMS/WMTS + STAC `ch.bfe.{couche}`, asset `*.gpkg` (2056) | marqueurs 4326, taille ∝ MW |
| Tableau de bord énergie | `energiedashboard.ch` (SPA) — doc API : `bfe-ogd.ch/apiguide_edb_de_en.pdf`; source JSON **à confirmer** en début d'implémentation | `/api/v1/energy/overview` |
| Transports live | `GET https://api.opentransportdata.swiss/la/gtfs-rt` (Protobuf) et `/la/siri-sx` (XML) — `Authorization: Bearer $OPENTRANSPORT_API_KEY`, `User-Agent` obligatoire, redirections suivies, plancher **30 s**, sans `/` final | retards par arrêt en 4326, joints au GTFS-Static |
| Référence ferroviaire | tuiles WMTS `ch.bav.schienennetz`, `ch.bav.haltestellen-oev` | fond raster (aucune jointure vectorielle) |
| Radar (M4) | items STAC `ch.meteoschweiz.ogd-radar-precip`, asset `.h5` du pas courant | image PNG |

### 2.3 Contrat de normalisation (ce que MapLibre reçoit)

Chaque Feature servie respecte ce schéma, quel que soit l'upstream :

```
id            string   stable (dérivé du nom/numéro de station, hash court)
label         string   libellé affichable
category      enum     "meteo" | "hydro" | "aviation" | "defense" | "infrastructure"
value         number | null
unit          string | null
class         string | null      # classe de légende (ex. "quant-3", "danger-2")
source_updated_at  ISO8601 UTC   # horodatage réel de la mesure upstream
details       [{key,label,value}]  # pour le popup, texte brut uniquement
links         [{label,href}]       # PDF d'avis de tir, fiche station…
```

Règles : les champs HTML upstream (`description` de MétéoSuisse/hydroweb) ne sont **jamais** transmis ni rendus — ils sont parsés en `details` (texte), ce qui supprime le risque XSS et allège la charge de 60 %. Les noms de propriétés upstream sont conservés dans `raw` pour le débogage (`SLD_EXPOSE_RAW=false` en prod).

### 2.4 Robustesse upstream (`app/upstream.py`)

- `User-Agent: SwissLiveData/1.0 (+{SLD_CONTACT_URL})` sur chaque requête.
- `If-None-Match` / `If-Modified-Since` sur les assets STAC (`ETag`/`Last-Modified` disponibles) → 304 = pas de re-téléchargement, on ne bump que le `fetched_at`.
- `429` → `Retry-After` sinon backoff 1/2/4/8/15 min ; `403` → circuit ouvert 1 h + `status: error` ; 5xx → 3 tentatives puis `stale`.
- Timeouts : `connect 5 s`, `read 30 s` (120 s pour les assets STAC).
- Semaphore global de 5 requêtes simultanées vers `geo.admin.ch`.
- `mobilfunkanlagen` (26,7 Mo) : téléchargé une fois par 24 h, reprojeté, **pré-décimé** en 3 paliers de zoom (`z<8` : 1 point / maille 5 km ; `z<11` : 1/1 km ; au-delà : tout), servi via `/api/layers/{id}/geojson?bbox=…&z=…`. Le client ne reçoit jamais 26 Mo.

**Livrable :** pour chaque couche, un test d'intégration sur fixture enregistrée (JSON/CSV/GPKG de quelques features) vérifiant la reprojection, le contrat de normalisation et le comptage ; un test « live » marqué `@pytest.mark.network` désactivé par défaut.

---

## Étape 3 — Interface frontend MapLibre GL JS

### 3.1 Cadre

React 19 + TS + Vite + Tailwind ; `maplibre-gl@^6` (**ESM only** : pas de `require`, bundle `.mjs`). Style de carte construit en TypeScript (pas de JSON externe) pour typer les IDs de sources.

### 3.2 Disposition

```
┌───────────────────────────────────────────────────────────────────────┐
│  Swiss Live Data · Operations Dashboard        14:52:07 UTC   ● live │
├──────────────────┬────────────────────────────────────────────────────┤
│ ▾ Fonds de carte │                                                    │
│    ◉ Nationale   │                                                    │
│    ○ SWISSIMAGE  │                                                    │
│    ○ OACI        │            MAPLIBRE GL JS                          │
│ ▾ Météo Live     │     stations colorées, valeurs en étiquette        │
│    ☑ Température │     polygones de vigilance crues                   │
│    ☑ Vent        │                                                    │
│    ☐ Rafales     │                                  ┌───────────────┐ │
│    ☐ QNH         │                                  │ Légende       │ │
│    ☐ Pluie       │                                  │ °C            │ │
│ ▾ Aéronautique   │                                  │ ▓ < -5        │ │
│ ▾ Hydrologie     │                                  │ ▓ -5 … 0      │ │
│                  │                                  │ … 14:40 UTC   │ │
├──────────────────┴──────────────────────────────────┴───────────────┘ │
│ Météo 14:40 ✓   Hydro 14:41 ✓   Radar 14:45 ⚠ +8 min   SSE #412      │
└───────────────────────────────────────────────────────────────────────┘
```

### 3.3 Panneau latéral, 6 catégories

| Catégorie | Contenu | Rendu |
|---|---|---|
| **Fonds de carte** | Nationale, SWISSIMAGE, OACI | sources raster WMTS, exclusives (radio) |
| **Météo Live** | Température, Vent, Rafales, QNH, Pluie | 1 source `meteo` fusionnée, 5 styles commutables |
| **Transports publics** | Retards par arrêt, Alertes réseau, Réseau ferré (fond) | vecteur live + WMTS de référence |
| **Aéronautique & Défense** | Aérodromes/héliports, Obstacles, Avis de tir, Radioactivité | vecteur + WMTS/WMS |
| **Hydrologie & Infrastructures** | Niveaux d'eau, Vigilance crues, Antennes mobiles, Faisceaux hertziens, PRU | vecteur + WMS |
| **Énergie & Mobilité** | Bornes de recharge (statut live), Production électrique, Choroplèthes OFS | vecteur + panneau de télémétrie |

Le panneau est un accordéon accessible (`<details>` natif stylé), avec compteur de features par couche et pastille d'état. Sous 768 px : panneau repliable en tiroir, carte plein écran.

### 3.3bis Page « Données » — onglets par domaine, sans carte

Deuxième nature d'écran, distincte de la carte : le conteneur de données. Une barre d'onglets sticky, une par famille de sources, indépendante du panneau de couches :

`Vue d'ensemble` · `Météo` · `Hydrologie` · `Transports` · `Énergie` · `Population (OFS)` · `Aéronautique` · `Infrastructures`

Règles de cette page :
- **Routage par hash** (`#energy`), pour qu'un onglet soit partageable et que le retour arrière fonctionne.
- **Construction paresseuse** des graphiques : ECharts sur un conteneur masqué a une taille nulle, on instancie à la première ouverture puis on `resize()` après affichage.
- **Chaque onglet porte son état** : alimenté / en retard / clé requise / non branché. Un onglet non alimenté affiche ce qu'il publiera **et** ce qui manque techniquement (reprojection, clé, GPKG, source à confirmer) — jamais une valeur par défaut.
- **Aucune carte** dans cette page : un domaine non géographique (population, énergie) doit être lisible sans géométrie.
- Les KPI de la vue d'ensemble pointent vers l'onglet concerné, et la vue d'ensemble liste les domaines avec source, nombre de séries, état et fraîcheur.

La carte reste la vue de référence pour tout ce qui a une géométrie ; la page Données ne la duplique pas, elle l'explique.

### 3.4 Légendes dynamiques

`lib/legend.ts` décrit chaque couche : rampe de couleurs, seuils, libellés d'unité, source et URL de licence. La légende affichée est celle de la mesure active (bascule automatique si l'utilisateur change de paramètre météo), avec :
- la classe correspondant à la valeur survolée mise en évidence ;
- l'horodatage réel (`source_updated_at`) en pied de légende ;
- l'attribution officielle (MétéoSuisse, OFEV, OFAC, OFCOM, OFPP, OFSP) rendue en clair.

Les seuils des rampes reprennent les classes officielles (température par pas de 5 °C, vent en km/h, `quant-class` 1–5 pour hydroweb, `ws-class` pour la vigilance) — pas d'échelle inventée.

### 3.5 Popups d'inspection

Sur `click` d'une couche `circle`/`fill` : `FeaturePopup` construit un DOM (jamais de `innerHTML` d'origine upstream), affichant `label`, la mesure principale avec unité, `details` en tableau, `links` en boutons, et la ligne « Mesure : 14:40 UTC · reçue 14:42 UTC » (deux horodatages distincts : donnée vs transport). Les calques raster seuls (obstacles, faisceaux) ouvrent un popup minimal avec attribution et lien vers la fiche officielle.

### 3.6 Barre de statut

Une pastille par couche live : vert (`age < 2 × interval`), ambre (`stale`, âge affiché), rouge (`error`, code + heure du dernier succès). À droite : identifiant du dernier événement SSE reçu et horloge UTC. La barre est la garantie visible du contrat AGENTS.md : **l'utilisateur voit toujours l'âge réel de ce qu'il regarde**.

### 3.7 Flux de données côté client

`lib/sse.ts` : un `EventSource` unique vers `/api/stream?layers=<visibles>`, réabonnement automatique avec `Last-Event-ID`, backoff 5 s → 30 s. À chaque `update`, `map.getSource(id).setData(await fetch(payload_ref))` avec un garde-fou anti-rafale (une requête par couche et par génération). Les couches masquées sont désabonnées pour ne pas tirer de données inutiles.

**Livrable :** `playwright` headless — navigation, snapshot DOM du panneau, `browser_console_messages` sans erreur, capture d'écran avec 3 couches actives et un popup ouvert ; vérification que la barre de statut affiche un âge cohérent après un `stale` simulé (fixture).

---

## Étape 4 — Extensibilité Homelab (ADS-B local, métriques serveur)

Objectif : brancher un flux local **sans toucher au cœur**. Trois points d'extension, aucun code ADS-B livré maintenant (YAGNI).

### 4.1 Registry déclaratif `feeds.yaml`

```yaml
- id: meteo.temperature
  kind: geojson_live          # geojson_live | stac_static | raster | local_push | local_poll
  upstream: https://data.geo.admin.ch/ch.meteoschweiz...
  interval_s: 300
  ttl_s: 900
  normalizer: meteo
  style: meteo.temperature
  category: meteo

# exemple de flux local futur (commenté, non actif)
# - id: adsb.local
#   kind: local_poll
#   upstream: http://readsb:8080/data/aircraft.json
#   interval_s: 1
#   ttl_s: 5
#   normalizer: adsb
#   style: adsb.aircraft
#   category: aviation
```

Ajouter une couche = une entrée YAML + un normaliseur + une légende. Aucune modification des workers, du cache ni de l'API.

### 4.2 Ingestion poussée (`local_push`)

`POST /api/ingest/{feed_id}` avec `X-Ingest-Token: $SLD_INGEST_TOKEN` :
- validation Pydantic (schéma GeoJSON FeatureCollection + propriétés requises du feed) ;
- écriture `sld:feed:local:{feed_id}` avec TTL du feed ;
- `INCR` de génération + publication SSE `update` ;
- refus 401 sans token, 422 sur payload invalide, 413 au-delà de `SLD_INGEST_MAX_BYTES` (2 Mo).

C'est le chemin d'un récepteur ADS-B qui pousserait ses positions, ou d'un export de métriques `node_exporter` transformé en points.

### 4.3 Sondage local (`local_poll`)

Interface `Feed` (`app/feeds/base.py`) : `async def fetch() -> Snapshot` ; `Snapshot` = `{features, source_timestamp, checksum}`. Un nouveau module suffit (`app/feeds/adsb.py`) : lecture de `aircraft.json`, projection des hex/alt/gs en points 4326, TTL 2–5 s. Le worker `live_poller` accepte n'importe quelle entrée YAML `local_poll` sans changement.

### 4.4 Garde-fous

- Les flux `local_*` sont isolés du budget de requêtes `geo.admin.ch` (semaphore distinct).
- Le frontend traite une couche locale comme n'importe quelle autre : même contrat normalisé, même barre de statut, même popup.
- Un flux local en panne ne dégrade jamais les flux officiels (`stale` par couche, pas global).

**Livrable :** test d'intégration de `/api/ingest` (token absent → 401, payload valide → 201 + événement SSE observé), et une couche de démonstration `local_push` alimentée par fixture pour prouver que le contrat tient de bout en bout.

---

## Étape 5 — Choroplèthes OFS (`dam-api.bfs.admin.ch`)

Objectif (AGENTS.md §5) : colorer les communes et cantons selon un indicateur statistique officiel.

**Deux sources, une jointure.** La géométrie ne vient pas des couches WMTS `swissboundaries3d-*` (ce sont des rendus raster) mais de la collection STAC `ch.swisstopo.swissboundaries3d`, item annuel le plus récent, asset `*.gpkg.zip` en EPSG:2056 → conversion 4326 par `ogr2ogr`, une fois par an (le millésime change en janvier).

**Côté OFS**, deux appels :
1. `GET https://dam-api.bfs.admin.ch/hub/api/dam/assets?language=fr&limit=…` filtre `description.downloadable = true`, puis sélection de l'asset par `description.titles.main` / `description.categorization.spatialdivision` (les métadonnées portent aussi `periodicity` et `bibliography.period`).
2. `GET {asset.links[rel=master].href}` → CSV ou JSON-stat (format et taille annoncés dans le lien).

**Jointure** (`app/feeds/ofs.py`) : `BFS_NR` de la commune (ou numéro de canton) est la clé unique. Normalisation en `BFS_NR`, `name`, `canton`, `value`, `unit`, `year`, `source_updated_at`, `details`. Les codes absents côté OFS ou côté géométrie sont **comptés et exposés** dans `meta.unmatched` — un taux de non-appariement élevé est un signal d'erreur, pas un détail.

**Cache** : `sld:layer:ofs.{indicator_id}:data` TTL 43 200 s (12 h), clé de génération et événement SSE inclus dans le flux existant. Les polygones millésimés sont stockés à part (`sld:geom:boundaries.{level}:{year}`) car leur TTL est annuel, pas de 12 h — la jointure est refaite à chaque rafraîchissement d'indicateur sans retélécharger la géométrie.

**API** : `/api/layers/ofs.{indicator_id}/geojson?bbox=…` renvoie les polygones enrichis. Aucun nouvel endpoint : la couche entre dans le catalogue comme les autres.

**Frontend** : couche `fill` + `line` dans la catégorie *Hydrologie & Infrastructures* (ou une catégorie *Statistiques* si l'indicateur n'est ni hydrologique ni infrastructurel), `fill-color` par `match` sur les classes de l'indicateur, opacité 0.7, contour fin ; popup reprenant `name`, `canton`, valeur + unité, année de référence et le lien vers la fiche OFS ; légende en classes quantiles calculées sur les données réellement reçues (jamais des seuils figés).

**Livrable :** un indicateur de démonstration (population communale) affiché sur les 26 cantons et ~2 100 communes, `meta.unmatched = 0`, et un test qui vérifie que la jointure échoue proprement (liste des codes orphelins) quand le millésime géométrique et l'année OFS diffèrent.

---

## Étape 6 — Énergie & Mobilité OFEN (`bfe.admin.ch`)

Objectif (AGENTS.md §6) : une thématique « Énergie & Mobilité » avec trois natures de données très différentes — du temps réel à 2 min, du référentiel annuel, et des indicateurs nationaux agrégés.

### 6.1 Bornes de recharge — un fichier, deux rythmes

L'upstream est **un seul fichier de 25 Mo** (0,8 Mo gzip), déjà en EPSG:4326, régénéré toutes les 30 s, contenant 9 258 points. Il porte à la fois le statut et l'identité de la borne. La séparation demandée (statique 24 h / disponibilité 2 min) est donc **interne au pipeline**, pas deux sources :

| Étage | Ce qu'on garde | Clé Redis | TTL |
|---|---|---|---|
| Statique | `location_id`, type de prise, `power_kw`, exploitant (via DIEMO), libellé | `sld:layer:charging.static:data` | 93 600 s |
| Disponibilité | `location_id`, `Availability`, `symbology`, coordonnées | `sld:layer:charging.status:data` | 360 s |

Le worker télécharge une fois toutes les 120 s, extrait les deux projections en un passage, et n'émet un événement SSE que si l'empreinte de la table statique a changé (comparaison de hash) — le statut, lui, émet à chaque cycle.

**Normalisation** : `Availability` a **quatre** valeurs (`Available`, `Occupied`, `Unknown`, `OutOfService`) ; la quatrième est mappée sur un statut affiché « Hors service » et ne doit pas retomber silencieusement sur `Unknown`. `power_kw` est extrait du HTML `description` par expression régulière (`(\d+(?:[.,]\d+)?)\s*kW`), valeur maximale si plusieurs prises ; l'absence de valeur donne `power_kw = null` et la borne reste affichée avec un marqueur neutre (jamais masquée).

**Coût à assumer** : 720 cycles/jour × 0,8 Mo ≈ **576 Mo/jour** de trafic compressé. Deux garde-fous : `If-None-Match` (le fichier est servi avec `ETag`, un 304 coûte quelques octets) et la variable `SLD_CHARGING_INTERVAL_S` (défaut 120 s ; 300 s divise le coût par 2,5). Ce choix se documente dans le README, pas dans le code.

**MapLibre** : une source `charging`, deux styles commutables — pastille colorée par statut (vert `Available`, orange `Occupied`, gris `Unknown`, rouge `OutOfService`), et taille/opacité inchangées pour rester lisible. Le filtre kW est un curseur de plage dans le panneau (données déjà côté client, filtrage par expression `filter` sur `power_kw` — aucun aller-retour serveur).

### 6.2 Installations de production — du raster au vecteur

Les quatre couches cartographiques sont **raster** (`wms`/`wmts`) : elles ne portent aucune puissance exploitable. Le vecteur vient des collections STAC homonymes :

| Couche | Asset | Traitement |
|---|---|---|
| `ch.bfe.elektrizitaetsproduktionsanlagen` | `*.gpkg` 2056 | `ogr2ogr -f GeoJSON -t_srs EPSG:4326` |
| `ch.bfe.windenergieanlagen` | `*.gpkg` 2056 | idem |
| `ch.bfe.kernkraftwerke` | `*.gpkg` 2056 | idem |
| `ch.bfe.stauanlagen-bundesaufsicht` | `*.gpkg` 2056 | idem |

L'asset `*.csv.zip` est un export INTERLIS multi-fichiers (18,6 Mo pour la production électrique, avec catalogue d'orientation) : il ne se consomme pas comme un CSV plat. Le GPKG est la seule voie raisonnable.

Le nom de la colonne de puissance **se lit dans le schéma du GPKG** (`ogrinfo -so`) et se fige dans `catalog.py` par couche. Si la colonne est absente pour une couche, la couche est servie sans dimensionnement et le manque est signalé dans `meta` — on ne devine pas un champ `power_mw`.

Rendu : `circle-radius` en interpolation sur la puissance (racine carrée pour ne pas écraser les petites installations sous les grandes), couleur par filière, `fill` + contour pour les ouvrages d'accumulation.

### 6.3 Panneau de télémétrie `/api/v1/energy/overview`

Contrat de réponse (une seule requête pour tout le panneau) :

```
{
  "generated_at": ISO8601,
  "sources": [{ "id", "label", "url", "source_updated_at", "stale", "error" }],
  "reservoirs": { "fill_pct_national": number, "fill_pct_by_canton": {...}, "unit": "%" },
  "production": { "total_mw": number, "by_source": [{ "source", "mw", "share_pct" }] },
  "consumption": { "current_mw": number, "trend_24h": number }
}
```

Chaque bloc porte son propre `stale` et son `source_updated_at` : un panneau de télémétrie qui mélange une valeur fraîche et une valeur de la veille sans le dire est un panneau qui ment. Cache `sld:energy:overview` TTL 300 s, même mécanique de génération/SSE que le reste — le panneau se rafraîchit par événement, pas par polling navigateur.

**Point bloquant à lever avant d'écrire ce module** : `energiedashboard.ch` est une SPA Angular et la page `bfe.admin.ch/fr/api-fr` n'annonce pas d'API de dashboard (elle liste GeoAdmin, opendata.swiss, sharedmobility, STAC, ilicop, « Je recharge mon auto »). Le premier pas de la tâche est donc une vérification de source : identifier l'endpoint JSON réel (documentation `bfe-ogd.ch/apiguide_edb_de_en.pdf`, ou données OGD équivalentes pour les taux de remplissage et la production). Trois issues possibles, dans cet ordre : endpoint JSON stable → on l'utilise ; seulement des fichiers OGD → on les agrège dans le worker ; rien d'exploitable → l'endpoint renvoie `503` avec la liste des sources indisponibles et le panneau affiche « source non disponible », **jamais une valeur inventée**.

**Versionnage** : `/api/v1/energy/overview` est le seul chemin versionné du plan. Décision : on garde ce chemin tel que spécifié et `/api/v1` devient le préfixe des nouveaux endpoints, sans renommer l'existant (`/api/layers`, `/api/stream`) tant que le frontend n'est pas stabilisé — un renommage cosmétique casserait les tests Playwright pour rien.

**Livrable :** les 9 258 bornes affichées avec les quatre statuts et le filtre kW opérationnel, quatre couches de production dimensionnées par la puissance réelle, `/api/v1/energy/overview` qui répond `200` avec `sources[].stale` cohérent ou `503` explicite, et un test vérifiant qu'une source manquante ne produit jamais de `0` trompeur.

---

## Étape 7 — Transports publics live (`opentransportdata.swiss`)

Objectif (AGENTS.md §7) : retards et perturbations des TP suisses sur la carte, avec une dégradation propre quand la clé API manque.

### 7.1 Ce que la plateforme publie réellement

**Aucune position de véhicule.** Le cookbook GTFS-RT et GTFS-SA le dit explicitement : seuls les *Trip Updates* (retards, suppressions, modifications) et les *Service Alerts* sont diffusés. Il n'y a donc ni coordonnées de véhicule, ni `bearing`, ni `vehicle_type` dans le flux.

La couche « trafic live » est donc conçue comme des **retards par arrêt** :

1. `/la/gtfs-rt` → pour chaque `TripUpdate`, on retient `trip_id`, `stop_id`, `arrival_delay`, `departure_delay`.
2. Jointure avec GTFS-Static : `trips.txt` donne `route_id` + `service_id`, `routes.txt` donne le nom de ligne et `route_type` (train / bus / tram / bateau), `stops.txt` donne `stop_lat`/`stop_lon`.
3. Sortie : une FeatureCollection de points d'arrêt, avec `route_id`, `route_name`, `vehicle_type` (issu de `route_type`), `delay_seconds`, `stop_id`, `stop_name`, et un compteur de courses impactées. Les arrêts sans retard ne sont pas émis (sinon 30 000 points inutiles).

Une carte de véhicules en mouvement exigerait une autre source (API SBB non ouverte, ou un flux tiers) : hors périmètre, et documenté comme tel dans le README.

### 7.2 Clé API et mode dégradé

Application de la règle transverse d'activation (AGENTS.md §4) : le connecteur lit `OPENTRANSPORT_API_KEY` au démarrage.
- **Absente ou vide** → le connecteur passe `disabled`, **aucune** requête n'est émise, `/api/status` expose `{connector: "transit", state: "disabled", reason: "missing_key"}`, l'UI affiche le badge « Clé API requise » dans la catégorie Transports publics, et le reste de l'application démarre normalement.
- **Présente mais invalide** (401/403) → `state: "error"`, message explicite, pas de boucle de retry agressive (arrêt après 3 échecs, reprise au prochain redémarrage ou après 1 h).
- La clé est lue uniquement côté backend, jamais exposée par un endpoint, jamais journalisée (masquage à l'écriture du log).

### 7.3 Cadence et limiteur

L'upstream est **caché 30 s**, et la limite documentée est de **2 requêtes/minute** (fenêtre glissante ; la fiche API Manager en annonce 5 — on retient la plus stricte).

- Plancher absolu : `SLD_TRANSIT_INTERVAL_S=30`, refusé en configuration s'il est inférieur.
- Limiteur à fenêtre glissante stocké dans Redis (`sld:rate:transit`), indépendant du worker : même multi-instances, jamais plus de 2 appels/minute.
- `If-Modified-Since` / `ETag` quand disponibles ; `Accept-Encoding: br, gzip, deflate` (le flux Protobuf d'un réseau national est volumineux).
- Redirections suivies (`follow_redirects=True`) : l'API manager renvoie un 301/302 vers l'endpoint certifié.
- `User-Agent` obligatoire, sinon rejet.
- 429 → backoff exponentiel 30/60/120 s puis pause 10 min ; 401/403 → désactivation immédiate (cf. 7.2).

### 7.4 GTFS-Static, prérequis non négociable

Sans référentiel, aucun des deux flux n'est cartographiable. Ingestion quotidienne (l'horaire change une fois par an, mais les jeux sont republiés) :

- téléchargement du ZIP GTFS-Suisse, extraction de `stops.txt`, `routes.txt`, `trips.txt` uniquement ;
- construction d'un instantané compact (`stops.msgpack` : `stop_id → lat, lon, name`) et de deux index (`trip_id → route_id`, `route_id → short_name, route_type`) ;
- chargement en mémoire au démarrage de l'`api` et du worker (quelques dizaines de Mo), versionné par `sld:gtfs:version` pour que les deux conteneurs utilisent le même millésime — un désaccord d'index produirait des points aux mauvaises coordonnées, le pire bug possible ici.

### 7.5 Perturbations

`/la/siri-sx` (XML, `lxml`) filtré sur les périodes actives, avec repli sur `/la/gtfs-sa` (Protobuf, plus léger) si le XML dépasse le budget mémoire. Dans les deux cas l'alerte ne porte pas de coordonnées : les `stop_id`/`route_id` référencés sont résolus via le même instantané GTFS-Static, et une alerte sans entité résolvable est affichée dans la liste latérale sans point sur la carte (jamais rattachée au centroïde de la Suisse « pour faire joli »).

### 7.6 Frontend

Points d'arrêt colorés par classe de retard (< 1 min neutre, 1–5 min ambre, > 5 min rouge), `route_type` en forme d'icône, liste des alertes actives dans la catégorie Transports publics, badge d'état du connecteur en pied de catégorie. Fond de référence : `ch.bav.schienennetz` et `ch.bav.haltestellen-oev` en WMTS, opacité 40 % (ce sont des rasters, aucune donnée à joindre).

**Livrable :** sans clé, l'application démarre, `/api/status` déclare `disabled` et l'UI affiche le badge ; avec clé, les retards apparaissent joints aux bons arrêts (test sur fixture Protobuf + GTFS-Static réduit), le limiteur refuse un 3ᵉ appel dans la même minute, et un test vérifie qu'aucune clé n'apparaît dans les logs ni dans une réponse HTTP.

---

## Jalons et critères d'acceptation

| Jalon | Contenu | Fini quand |
|---|---|---|
| **M0** | `git init`, squelette, `pyproject.toml`, `.env.example`, Compose, healthchecks, CI locale (`ruff`, `mypy`, `pytest`) | `docker compose config` valide, `ruff`/`mypy` propres, image backend < 400 Mo |
| **M1** | Étape 1 complète : cache, SSE, workers, `/api/layers`, `/api/status` | 3 workers tournent, événements SSE observés avec `curl -N`, test de reprise après coupure upstream |
| **M2** | Étape 2 : toutes les couches live + statiques | chaque couche renvoie des features conformes au contrat, `stale` vérifié par coupure réseau simulée |
| **M3** | Étape 3 : carte, panneau, légendes, popups, barre de statut | vérification Playwright sans erreur console, 6 catégories peuplées |
| **M4** | Radar HDF5 (`ogd-radar-precip`, `ogd-radar-hail`) | **spike préalable obligatoire** : décoder un `.h5` (ODIM), extraire la grille et sa géoréférence, produire un PNG superposable ; si le spike échoue, le radar reste désactivé avec un message explicite dans le panneau (aucune donnée simulée) |
| **M5** | Étape 4 + vecteur obstacles optionnel | flux local de démonstration visible, doc `drawio` + page `outline` publiées |
| **M6** | Étape 5 : choroplèthes OFS | population communale colorée, `meta.unmatched = 0`, TTL 12 h vérifié |
| **M7** | Étape 6 : Énergie & Mobilité | bornes avec 4 statuts + filtre kW, production dimensionnée par MW, `/api/v1/energy/overview` honnête (`stale`/`503`, jamais de zéro trompeur) |
| **M8** | Étape 7 : Transports publics | démarrage sans clé (badge + `disabled`), retards joints aux bons arrêts via GTFS-Static, limiteur 2 req/min prouvé par test, aucune clé dans les logs |

## Risques identifiés

1. **Radar HDF5 (le seul inconnu technique).** Les assets sont des fichiers ODIM_H5 (864/jour, 220 Ko). Géoréférence et colormap doivent être validées par spike avant M4 ; repli assumé = couche précipitations station (10 min) seule.
2. **Obstacles aériens.** Le KML pèse 410 Mo décompressé : extraction en flux (`iterparse`) uniquement, optionnelle, sinon rendu WMS sans popup.
3. **`mobilfunkanlagen` 26,7 Mo.** Sans décimation serveur, le navigateur sature. La décimation par palier de zoom est un prérequis de M2, pas une optimisation.
4. **Fair-use.** Un `live_poller` mal aligné (5 couches × 288 cycles/jour) reste sous les limites, mais toute tentative d'export massif via `identify` est proscrite par les règles publiées.
5. **MapLibre v6 = ESM strict.** Aucun script UMD, aucun `require` : à cadrer dès le squelette Vite pour éviter un écran gris.

## Décisions à valider avant d'écrire du code

1. **Substitution MeteoSwiss** : `ch.meteoschweiz.messwerte-aktuell` n'existe pas. Je propose les 5 IDs réels listés en §« Vérification » (même intention : temp, vent, rafales, QNH, pluie). Alternative : s'en tenir littéralement à l'ID inexistant, ce qui supprime la météo live.
2. **Radar en M4 avec spike** (et repli explicite) plutôt qu'en M2 — le décodage HDF5 est le poste de risque principal.
3. **Obstacles aériens en WMS seul** (affichage + attribution) par défaut, extraction vectorielle en option désactivée.
4. **SSE = métadonnées seulement**, payload récupéré en HTTP par couche (choix de conception, pas une contrainte).
5. **Valkey plutôt que Redis** (compatibilité totale, licence BSD) si tu n'y vois pas d'objection.
6. **Bornes de recharge à 2 min** coûte ~576 Mo/jour de trafic compressé (fichier de 25 Mo, 0,8 Mo gzip). Je propose 2 min comme spécifié, avec `SLD_CHARGING_INTERVAL_S` réglable et `ETag` : tu confirmes, ou on passe à 5 min (÷2,5).
7. **Source d'`/api/v1/energy/overview` non confirmée** : `energiedashboard.ch` est une SPA sans API JSON annoncée. Je propose de traiter la vérification comme la première tâche de M7, avec repli OGD et un `503` explicite plutôt qu'une valeur inventée.
8. **5ᵉ catégorie « Énergie & Mobilité »** dans le panneau (le plan en prévoyait 4) — et j'y place aussi les choroplèthes OFS, faute de meilleur foyer.
9. **Pas de positions de véhicules TP** : la plateforme ne les publie pas. Je propose des retards par arrêt, géolocalisés via GTFS-Static, plutôt que de promettre une carte de véhicules impossible. Cela suppose d'ingérer GTFS-Static chaque jour (prérequis, pas option).
10. **Plancher de 30 s pour GTFS-RT** (2 req/min documentées) et non 20 s : je retiens la contrainte la plus stricte des deux pages officielles, qui se contredisent (2/min vs 5/min).
11. **6ᵉ catégorie « Transports publics »** dans le panneau, distincte d'« Aéronautique & Défense ».
