# Maquettes — Swiss Live Data

Trois écrans statiques pour valider l'interface **avant** d'écrire le backend :
la carte, le conteneur de données (8 domaines, sans carte) et l'administration.

Ces fichiers sont une **maquette jetable**, pas du code de production : pas de
build, pas de tests, pas d'API. Ils servent à trancher la mise en page, la
hiérarchie de l'information et le vocabulaire des états.

## Ouvrir

### Depuis le réseau (service Docker)

```bash
cd mockups
docker compose up -d          # nginx:alpine, port 8777, restart: unless-stopped
```

- http://192.168.30.21:8777/ — page d'accueil
- http://192.168.30.21:8777/dashboard.html — carte
- http://192.168.30.21:8777/stats.html — données par thème (`#overview`, `#meteo`, `#mobilite`, `#energie`, …)
- http://192.168.30.21:8777/admin.html — administration

Le conteneur `sld-mockup` sert uniquement les fichiers listés dans `docker-compose.yml` (le compose, le README et la config nginx ne sont pas montés). `MOCKUP_PORT` permet de changer le port.

Arrêt : `docker compose down`.

### En local, sans Docker

```bash
cd mockups
python3 -m http.server 8777
```

Un serveur est nécessaire dans les deux cas : la carte charge ses tuiles WMTS et
MapLibre depuis le réseau, et `file://` bloque les requêtes.

> Cette maquette n'a **aucune authentification** et n'expose que des données figées
> ou illustratives. Pour un accès hors du LAN, passer par le tunnel Pangolin plutôt
> que d'ouvrir le port sur le routeur.

## Dépendances externes (CDN)

| Page | Librairie | Rôle |
|---|---|---|
| `dashboard.html` | MapLibre GL JS 6.0.0 | carte, sources raster et GeoJSON |
| `stats.html` | Apache ECharts 5.5.1 | courbes, histogramme, donut, barres |
| `stats.html` | — (JS maison) | onglets, hash routing, blocs « à brancher » |
| `admin.html` | — | tables et barres CSS |
| toutes | — | aucune police, aucun build, aucun framework |

Les deux librairies sont chargées depuis `unpkg.com` : les pages nécessitent un
accès réseau et ne fonctionnent pas hors ligne. Pour un rendu hors ligne, il
faudra les servir localement (`assets/vendor/`).

## Ce qui est réel, ce qui est illustratif

| Élément | Nature |
|---|---|
| Fond de carte | **réel** — WMTS `ch.swisstopo.pixelkarte-farbe` en EPSG:3857, tuiles swisstopo en direct |
| 152 stations météo | **réelles** — `ch.meteoschweiz.messwerte-lufttemperatur-10min` figé au 2026-12-14 15:05 UTC, coordonnées WGS84 du STAC `ogd-smn` |
| 280 bornes de recharge | **réelles** — échantillon stratifié des 9 258 points OFEN, 4 statuts, `power_kw` extrait du HTML upstream |
| Séries 00:00 → 14:10 | **réelles** — `ogd-smn/{aro,ber,grh,lug}/*_t_now.csv`, 86 points de 10 min chacune |
| Agrégats de la page Statistiques | **réels** — histogramme, statuts, puissances, extrêmes calculés sur ces mêmes fichiers |
| Compteurs, journal, cache, latences | **illustratifs** — l'administration n'a pas de backend derrière elle |
| Télémétrie énergie | **volontairement vide** — la source `energiedashboard.ch` n'est pas confirmée (cf. `AGENTS.md` §6), aucune valeur n'est inventée |
| Transports publics | **désactivés** — illustre la règle d'activation conditionnelle (cf. `AGENTS.md` §4) |

## Ce que la maquette démontre

1. **Hiérarchie du panneau** : 6 catégories, compteur de features, état par couche, interrupteurs.
2. **États honnêtes** : pastille verte / ambre (`stale`) / grise (désactivée), badge « Clé API requise », âge réel dans la barre de statut.
3. **Popup d'inspection** : valeur, unité, horodatage de **mesure** distinct de l'horodatage de **réception**.
4. **Légende dynamique** : classes de température officielles, source et fraîcheur en pied.
5. **Administration** : connecteurs et leurs raisons d'état (`missing_key`), cache et TTL, sources et attributions, journal, flux locaux.
6. **Données par thème, sans carte** : 10 onglets métier (`Vue d'ensemble`, `Météo & climat`, `Mobilité`, `Eau`, `Énergie`, `Logistique`, `Économie`, `Démographie`, `Infrastructures`, `Sécurité & environnement`). Les fournisseurs (MétéoSuisse, OFS, OFEN, OFAC, OFCOM…) sont des **attributions**, jamais la structure de navigation. Deux onglets sont alimentés ; les autres disent ce qu'ils publieront et ce qui bloque — un domaine vide s'explique, il ne s'invente pas.

## Vérification effectuée

- Chromium headless via Playwright, 1600×950, 1280×800 et 480×900.
- Aucune erreur console (hors favicon 404).
- Captures dans `shots/`.

## Limites connues de la maquette

- Hydroweb, aéronautique, infrastructures et OFS ne sont **pas** tracés sur la carte : leurs géométries sont en EPSG:2056 et nécessitent la reprojection côté backend, qui n'existe pas encore.
- Les tuiles WMTS sont chargées directement depuis `wmts.geo.admin.ch` par le navigateur. Ce n'est **pas** l'architecture cible (le backend proxifie et cache), seulement un raccourci de maquette.
