# AGENTS.md — Swiss Live Data

## Vision du projet
Application web auto-hébergée (Docker) qui **agrège et publie les données publiques suisses** : carte temps réel ("Operations Dashboard") et vues par domaine sans carte (météo, hydrologie, transports, énergie, population, aéronautique, infrastructures). Sources officielles : `data.geo.admin.ch`, `api3.geo.admin.ch`, `dam-api.bfs.admin.ch`, `opentransportdata.swiss`.

L'interface comporte deux natures d'écran, à traiter séparément : **la carte** (couches géographiques) et **les données** (onglets par domaine, agrégats et séries, lisibles sans carte). Un domaine peut être alimenté, en retard, en attente de clé ou non branché ; ces états sont visibles, jamais masqués par une valeur par défaut.

## Règles d'architecture
1. **Mode Plan obligatoire** : Toujours proposer et valider l'arborescence, les endpoints et le modèle de cache avant d'écrire du code.
2. **Stack imposée** :
   - **Backend** : Python 3.12+, FastAPI, `httpx` (async), `pyproj` (`EPSG:2056` <-> `EPSG:4326`), Redis/Valkey pour le cache TTL.
   - **Frontend** : React + TypeScript + Vite + Tailwind CSS + **MapLibre GL JS**.
   - **Déploiement** : `docker-compose.yml` complet avec healthchecks et configuration `.env`.
3. **Catalogue des couches officielles (`geo.admin.ch`)** :
   - **Fonds de carte WMTS** :
     - `ch.swisstopo.pixelkarte-farbe` (Carte nationale)
     - `ch.swisstopo.swissimage` (Orthophotos aériennes)
     - `ch.bazl.luftfahrtkarten-icao` (Carte aéronautique OACI)
   - **Couches Live / Haute fréquence (Cache Redis 5–10 min)** :
     - `ch.meteoschweiz.messwerte-aktuell` (Stations météo 10 min : temp, vent, rafales, QNH, pluie)
     - `ch.meteoschweiz.ogd-radar-precip` & `ch.meteoschweiz.ogd-radar-hail` (Radar précipitations & grêle)
     - `ch.bafu.hydroweb-messstationen_zustand` & `ch.bafu.hydroweb-warnkarte_national` (Hydrologie & alertes crues)
     - `ch.vbs.schiessanzeigen` (Avis de tir actifs de l'Armée suisse)
     - `ch.bag.radioaktivitaet-atmosphaere` (Surveillance radioactivité)
   - **Couches Statiques / Référence (Cache Redis 24 h)** :
     - `ch.bazl.flugplaetze-heliports` & `ch.bazl.luftfahrthindernis` (Aérodromes & obstacles aériens)
     - `ch.bakom.standorte-mobilfunkanlagen` & `ch.bakom.richtfunkverbindungen` (Antennes mobiles & faisceaux hertziens)
     - `ch.babs.notfalltreffpunkte` (Points de rencontre d'urgence)
     - `ch.swisstopo.swissboundaries3d-gemeinde-flaeche.fill` & `ch.swisstopo.swissboundaries3d-kanton-flaeche.fill` (Découpages administratifs — support des choroplèthes OFS, cf. §5)
   - **Couches Énergie & Mobilité (statique 24 h, disponibilité 2 min — cf. §6)** :
     - `ch.bfe.ladestellen-elektromobilitaet` (Bornes de recharge, disponibilité en direct)
     - `ch.bfe.elektrizitaetsproduktionsanlagen` & `ch.bfe.windenergieanlagen` & `ch.bfe.kernkraftwerke` & `ch.bfe.stauanlagen-bundesaufsicht` (Production électrique)
   - **Couches Transports Publics (référence raster, cf. §7)** :
     - `ch.bav.schienennetz` (Réseau ferroviaire) & `ch.bav.haltestellen-oev` (Arrêts TP)
4. **Accès aux données** :
   - Utiliser `https://api3.geo.admin.ch/rest/services/api/MapServer/{layer_id}/...` ou l'API STAC `https://data.geo.admin.ch/api/stac/v0.9/collections/{layer_id}/items` pour récupérer les GeoJSON/assets en `EPSG:4326` (`sr=4326`).
   - Diffuser les mises à jour de statut et timestamps de rafraîchissement au frontend via **SSE (Server-Sent Events)**.
   - **Activation conditionnelle par clé** : un connecteur dont l'accès exige une clé API n'est activé **que si** la clé correspondante est renseignée dans l'environnement. Clé absente ou vide → connecteur désactivé au démarrage : aucune requête émise, aucune tâche planifiée, badge explicite dans l'UI, et `/api/status` expose `state: "disabled"` avec `reason: "missing_key"`. L'application ne refuse jamais de démarrer pour une clé manquante, et n'utilise **jamais** de clé par défaut, de clé de test publique ni de valeur de repli. Les clés restent côté backend : jamais dans le frontend, jamais dans les logs, jamais dans une réponse HTTP.
   - **Cadence déclarée par jeu de données** : chaque jeu porte sa cadence parmi cinq classes — `live` (30 s à 10 min), `quotidien`, `hebdo`, `mensuel`, `annuel`. Le drapeau `stale` est calculé **relativement à cette cadence**, jamais par rapport à une constante globale : un jeu annuel vieux de 312 jours est à jour, un flux live vieux de 20 minutes ne l'est pas. Seuils d'alerte : 90 % de la cadence pour `live`, 100 % (dépassement) pour les cadences longues. L'UI affiche la cadence à côté de la fraîcheur, pour que « ancien » ne soit pas lu comme « cassé ».
   - **Valeurs sentinelles** : les fichiers MétéoSuisse utilisent `99999` pour une mesure manquante (constaté sur `messwerte-lufttemperatur-10min`). Toute valeur `|v| >= 9999` est écartée à la normalisation : elle n'entre ni dans les agrégats, ni dans le rendu, ni dans les échelles de couleur. Le nombre de stations valides et de sentinelles écartées est exposé dans les métadonnées de couche (`stations_valid`, `sentinel_dropped`) pour que la perte soit visible.
5. **Intégration Statistiques OFS (`dam-api.bfs.admin.ch`)** :
   - **Rôle** : Enrichir les découpages administratifs de `geo.admin.ch` (`ch.swisstopo.swissboundaries3d`) avec les indicateurs statistiques officiels de l'Office fédéral de la statistique (OFS / BFS).
   - **Mécanisme** :
     1. Interroger l'API REST `https://dam-api.bfs.admin.ch/hub/api/dam/assets` (voir spécification OpenAPI sur `/hub/swagger-ui/index.html`) pour récupérer les ressources publiques (CSV / JSON-stat) en langue française (`language=fr`). Le fichier se télécharge via le lien `rel="master"` de l'asset (`…/hub/api/dam/assets/{damId}/master`) ; filtrer sur `description.downloadable = true`.
     2. Effectuer la jointure côté backend FastAPI entre les données OFS et les géométries swisstopo via le numéro officiel de commune (`BFS_NR`) ou de canton.
     3. Mettre en cache les jeux de données fusionnés dans Redis (TTL 12h) et les exposer sous forme de couches choroplèthes dans MapLibre GL JS.
   - **Source géométrique** : les couches `swissboundaries3d-*` ne servent pas de géométries vectorielles. Les polygones proviennent de la collection STAC `ch.swisstopo.swissboundaries3d`, item annuel le plus récent, asset `*.gpkg.zip` en `EPSG:2056` (converti en `EPSG:4326` via `pyproj`/`ogr2ogr`). La clé de jointure `BFS_NR` est conservée telle quelle dans les propriétés servies.
6. **Intégration Énergie & Mobilité OFEN (`bfe.admin.ch`)** :
   - **Rôle** : Ajouter une thématique "Énergie & Infrastructures" combinant indicateurs nationaux et disponibilité en direct des bornes de recharge.
   - **Sources officielles (voir `bfe.admin.ch/fr/api-fr`)** :
     1. **Infrastructures de recharge (`ch.bfe.ladestellen-elektromobilitaet`)** :
        - Séparer la récupération des métadonnées statiques des stations (cache Redis 24h) et du flux de disponibilité temps réel (polling backend toutes les 2 min, diffusion SSE au frontend).
        - Afficher sur MapLibre avec code couleur par statut (`Available` / `Occupied` / `Unknown`) et filtrage par puissance (kW).
     2. **Installations de production (`ch.bfe.elektrizitaetsproduktionsanlagen`, `ch.bfe.windenergieanlagen`, `ch.bfe.kernkraftwerke`, `ch.bfe.stauanlagen-bundesaufsicht`)** :
        - Charger via `geo.admin.ch` (cache 24h) avec taille des marqueurs proportionnelle à la puissance installée (MW).
     3. **Indicateurs nationaux (`energiedashboard.admin.ch`)** :
        - Exposer un endpoint `/api/v1/energy/overview` agrégeant le taux de remplissage des lacs d'accumulation et la production/consommation nationale pour un panneau de télémétrie latéral.
   - **Constats vérifiés (2026-12-14) — à respecter, ils changent l'implémentation** :
     - `ch.bfe.ladestellen-elektromobilitaet` est de type `geojson` (rafraîchi toutes les **30 s**), un seul fichier de **25 Mo** (~0,8 Mo gzip) en `EPSG:4326`, 9 258 points. Propriétés disponibles : `location_id`, `Availability`, `symbology`, `description` (HTML). Il y a **quatre** statuts, pas trois : `Available`, `Occupied`, `Unknown`, **`OutOfService`**.
     - Aucune puissance structurée : les kW se trouvent uniquement dans le HTML `description` (`… 22.0kW`). Le pipeline doit extraire `power_kw` à la normalisation (et le mettre en cache), pas chercher une propriété inexistante.
     - Aucune métadonnée d'adresse/exploitant dans ce fichier : la partie statique 24 h provient du jeu de documentation DIEMO référencé par l'attribut `comment` (`github.com/SFOE/DIEMO-Documentation`), pas de la couche géographique.
     - Les quatre couches de production sont **raster** dans le service cartographique (`wms` pour `elektrizitaetsproduktionsanlagen` et `windenergieanlagen`, `wmts` pour `kernkraftwerke` et `stauanlagen-bundesaufsicht`) : des marqueurs proportionnels à la puissance exigent les assets **STAC** (`ch.bfe.{couche}`, asset `*.gpkg` en `EPSG:2056`, à traiter avec `ogr2ogr`). L'asset `*.csv.zip` est un export INTERLIS multi-fichiers (18,6 Mo pour la production électrique) : utiliser le GPKG. Le nom exact de la colonne de puissance se lit dans le schéma du GPKG, il ne se devine pas.
     - Le tableau de bord énergie est servi sur **`energiedashboard.ch`** (et non `energiedashboard.admin.ch`), sous forme de SPA Angular ; sa documentation API est le PDF `bfe-ogd.ch/apiguide_edb_de_en.pdf`. La page `bfe.admin.ch/fr/api-fr` énumère les API officiellement annoncées (GeoAdmin, opendata.swiss, sharedmobility, STAC, ilicop, « Je recharge mon auto ») et **n'y figure pas** : l'endpoint `/api/v1/energy/overview` doit donc être adossé à une source dont la disponibilité JSON est confirmée au moment de l'implémentation, avec repli documenté sur les données OGD/BWL. Aucune valeur simulée en attendant.
7. **Intégration Transports Publics Live (`opentransportdata.swiss`)** :
   - **Rôle** : Afficher en temps réel le trafic des transports publics suisses (trains CFF, bus, trams) et les perturbations réseau.
   - **Authentification & Sécurité** :
     - Utiliser la variable d'environnement `OPENTRANSPORT_API_KEY` côté backend uniquement (`Authorization: Bearer ${OPENTRANSPORT_API_KEY}`).
     - Si `OPENTRANSPORT_API_KEY` est absente ou vide, désactiver proprement le connecteur sans faire planter l'application et afficher un badge "Clé API requise" dans l'UI (application de la règle générale d'activation conditionnelle, cf. §4).
   - **Endpoints & Formats** :
     1. **GTFS-RT (`gtfs-realtime-bindings` en Python)** :
        - Récupérer le flux Protobuf des positions/mises à jour de courses, le convertir en `FeatureCollection` GeoJSON (`EPSG:4326`) avec propriétés (`route_id`, `vehicle_type`, `delay_seconds`, `bearing`).
        - Polling backend toutes les 20–30 secondes avec mise en cache Redis (TTL 30s) pour respecter les limites de débit de la plateforme.
     2. **Perturbations (`SIRI-SX`)** :
        - Récupérer les incidents actifs (cache Redis 5 min) et les afficher comme alertes géolocalisées sur la carte.
     3. **Couplage `geo.admin.ch`** :
        - Utiliser `ch.bav.schienennetz` (réseau ferroviaire) et `ch.bav.haltestellen-oev` (arrêts TP) comme couches de référence en arrière-plan.
   - **Constats vérifiés (2026-12-14) — à respecter, ils changent l'implémentation** :
     - **Les positions de véhicules ne sont pas publiées** par la plateforme (mention explicite dans le cookbook GTFS-RT et GTFS-SA). Le flux `/la/gtfs-rt` ne contient que des *Trip Updates* (retards, suppressions), sans coordonnées ni `bearing`. Une carte de véhicules en mouvement est donc impossible depuis cette source : la couche affiche des **retards par arrêt** (ou par course), géolocalisés par jointure avec les arrêts GTFS-Static. Les propriétés réellement disponibles sont `route_id`, `trip_id`, `stop_id`, `delay_seconds`, `arrival_delay`, `departure_delay` ; `vehicle_type` vient de GTFS-Static (`routes.txt`), `bearing` n'existe pas.
     - **URLs exactes** (sans `/` final, redirections HTTP obligatoirement suivies, `User-Agent` obligatoire) : `https://api.opentransportdata.swiss/la/gtfs-rt`, `https://api.opentransportdata.swiss/la/siri-sx`, `https://api.opentransportdata.swiss/la/gtfs-sa`. Les anciennes URLs (`/gtfsrt2020`, `/siri-sx`, `/gtfs-sa`) sont retirées depuis février 2025.
     - **Débit** : le cookbook annonce **2 requêtes/minute** (fenêtre glissante), la fiche API Manager 5/minute. On retient la contrainte la plus stricte : **plancher de 30 s entre deux appels**, jamais 20 s, avec un limiteur à fenêtre glissante côté backend. L'upstream est de toute façon mis en cache 30 s, un polling plus rapide ne renvoie rien de neuf.
     - Le cookbook publie une **clé de test** en clair : elle ne doit jamais être recopiée dans le dépôt, les tests ou les fixtures.
     - `SIRI-SX` est du **XML** (volumineux) là où `GTFS-SA` est du Protobuf ; dans les deux cas l'alerte ne porte pas de coordonnées — la géolocalisation passe par les `stop_id`/`route_id` référencés, résolus via GTFS-Static.
     - **GTFS-Static est un prérequis**, pas une option : sans `stops.txt` (coordonnées), `routes.txt` (type de véhicule, nom de ligne) et `trips.txt` (liaison course → ligne), aucun des trois flux n'est cartographiable. Ingestion quotidienne, cache 24 h.
     - `ch.bav.schienennetz` et `ch.bav.haltestellen-oev` sont tous deux de type **wmts** (raster) : utilisables comme fond de référence, jamais comme source de jointure vectorielle.
8. **Qualité & Fiabilité** :
   - Aucune donnée fictive ("mock"). Si un endpoint upstream est lent ou indisponible, servir le dernier état valide en cache Redis avec un indicateur `stale: true` dans l'UI.
