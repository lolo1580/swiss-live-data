# Swiss Live Data

Agrégateur auto-hébergé des **données publiques suisses** : une carte temps réel
et des vues par domaine lisibles sans carte.

État actuel : **M1** — squelette backend, cache, SSE, collecte live (météo et
bornes de recharge), API de lecture. Le frontend React/MapLibre n'est pas encore
branché ; les maquettes servent de référence d'interface (`mockups/`).

## Démarrage

```bash
cp .env.example .env          # puis renseigner SLD_CONTACT_URL
docker compose up -d --build
curl -s localhost:8080/api/health
curl -s localhost:8080/api/layers | jq
curl -s localhost:8080/api/layers/mobilite.charging/geojson | jq '.features | length'
curl -N localhost:8080/api/stream            # flux SSE
```

Le worker collecte immédiatement au démarrage : les deux couches sont servies
dès les premières secondes, sans attendre un cycle complet.

## Tests et qualité

```bash
docker compose run --rm tests pytest                 # suite complète
docker compose run --rm tests ruff check app tests   # lint
docker compose run --rm tests ruff format --check app tests
docker compose run --rm tests mypy app
```

Aucun `pytest` n'est lancé sur l'hôte : l'image `tester` porte les dépendances,
ce qui garantit que la CI et le poste de travail testent la même chose.

## Architecture

| Service | Rôle | Port |
|---|---|---|
| `cache` | Valkey — cache, verrous de single-flight, bus d'événements | interne |
| `api` | FastAPI : catalogue, couches GeoJSON, statut, flux SSE | 8080 |
| `live_poller` | un ordonnanceur par feed, cadence déclarée | — |
| `tests` | image de test (profil `test`), jamais déployée | — |

Une seule image backend, trois rôles : le code est identique, seule la commande
change. Cela évite la dérive de versions entre producteur et consommateur.

## Décisions de conception

- **Le SSE ne transporte pas les données.** Il porte génération, horodatage et
  état ; le client va chercher la FeatureCollection par HTTP. Une couche pèse
  jusqu'à plusieurs centaines de Ko, `EventSource` n'est pas un canal de données.
- **Une valeur manquante n'est pas un zéro.** MétéoSuisse publie `99999` : la
  mesure est écartée et comptée (`sentinel_dropped`), jamais convertie. Une borne
  sans puissance reste servie avec `power_kw: null`.
- **L'échec ne détruit rien.** Un cycle en erreur conserve la dernière donnée
  valide, marque `stale: true` et publie un événement `status`.
- **La cadence est déclarée** (`live`, `jour`, `sem`, `mois`, `an`) et le TTL en
  découle : `3 × cadence` pour le live.

## Structure

```
backend/app/
  catalog.py      registre des feeds (code typé, testé)
  normalize.py    fusion météo, sentinelles, découpage des bornes
  geo.py          reprojection EPSG:2056 → 4326 (pyproj)
  service.py      cycle : collecte → cache → événement
  cache.py        interface + implémentations mémoire/Redis
  sse.py          bus d'événements et sérialisation SSE
  upstream.py     httpx : User-Agent, gzip, 429/403
  api/routes.py   /api/health, /layers, /status, /stream
  workers/        live_poller (ordonnanceur par feed)
```

La spec de référence est `AGENTS.md`, le plan d'implémentation
`docs/superpowers/plans/2026-12-14-swiss-live-data.md`.

## Limites connues

- Le frontend n'est pas branché : l'interface est encore une maquette statique.
- Les couches statiques (STAC, BAZL/BAKOM/BABS) et les domaines OFS, énergie,
  transports ne sont pas collectés — voir les jalons M2 à M8 du plan.
- Pas de persistance historique : le cache est un état courant, pas une base
  temporelle.
