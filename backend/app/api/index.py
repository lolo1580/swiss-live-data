"""Page d'accueil de la console d'API.

L'interface utilisateur est encore une maquette statique : cette page sert à
ouvrir l'application depuis le LAN, voir l'état réel des couches et atteindre la
documentation. Elle ne remplace pas le frontend.
"""

from __future__ import annotations

from html import escape
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app import service
from app.catalog import all_feeds

router = APIRouter()

STYLE = """
:root{--bg:#080d13;--panel:#0f1720;--line:#1e2f40;--txt:#e8eff7;--dim:#71879b;
--ok:#2ecc71;--warn:#f5a524;--off:#55697d;--accent:#d8232a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);
font:14px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;align-items:center;gap:12px;padding:14px 22px;
border-bottom:1px solid var(--line);background:linear-gradient(180deg,#101a24,#0b1219)}
.mark{width:28px;height:28px;border-radius:7px;background:var(--accent);
display:grid;place-items:center;font-weight:800;font-size:13px}
h1{margin:0;font-size:15px;font-weight:650}
.sub{color:var(--dim);font-size:11.5px}
main{max-width:960px;margin:0 auto;padding:22px}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
th{text-align:left;font-size:10.5px;text-transform:uppercase;letter-spacing:.08em;
color:var(--dim);padding:8px 10px;border-bottom:1px solid var(--line)}
td{padding:9px 10px;border-bottom:1px solid #17242f}
td.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11.5px;color:var(--dim)}
.num{text-align:right;font-family:ui-monospace,Menlo,Consolas,monospace}
td:last-child{white-space:nowrap}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px}
.ok{background:var(--ok)}.warn{background:var(--warn)}.off{background:var(--off)}
a{color:#4da3ff;text-decoration:none}a:hover{text-decoration:underline}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));
gap:12px;margin:18px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;
padding:12px 14px}
.card b{display:block;font-size:12px;margin-bottom:3px}
.card span{color:var(--dim);font-size:11.5px}
.note{border-left:3px solid #4da3ff;background:rgba(77,163,255,.07);
padding:9px 12px;border-radius:0 8px 8px 0;font-size:12px;color:#a9c8e6;margin:16px 0}
footer{color:var(--dim);font-size:11px;padding:14px 22px;border-top:1px solid var(--line)}
"""

TEMPLATE = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Swiss Live Data — API</title><style>{style}</style></head>
<body>
<header>
  <div class="mark">SL</div>
  <div><h1>Swiss Live Data</h1>
  <div class="sub">console d'API — l'interface reste la maquette statique</div></div>
</header>
<main>
  <div class="cards">{cards}</div>
  <table>
    <thead><tr><th>Couche</th><th>Libellé</th><th>Cadence</th>
    <th class="num">Features</th><th>Horodatage source</th><th>État</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <div class="note">Le flux SSE ne transporte que des métadonnées : le payload se
  récupère par <span class="mono">GET /api/layers/{id}/geojson</span>.</div>
</main>
<footer>Swiss Live Data 0.1.0 — données officielles : geo.admin.ch, MétéoSuisse,
OFEN, OFS, opentransportdata.swiss</footer>
</body></html>"""

CARD = '<a class="card" href="{href}"><b>{title} →</b><span>{sub}</span></a>'


def _cards(mockup_url: str) -> str:
    """Cartes de navigation, assemblées ligne à ligne (lignes courtes)."""
    items = [
        ("/docs", "Documentation", "OpenAPI, essai des routes"),
        ("/api/layers", "Catalogue", "couches, cadences, états (JSON)"),
        ("/api/stream", "Flux SSE", "métadonnées temps réel"),
    ]
    if mockup_url:
        items.append((mockup_url, "Maquette", "interface cible (données figées)"))
    return "\n    ".join(
        CARD.format(href=escape(href), title=escape(title), sub=escape(sub))
        for href, title, sub in items
    )


@router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    """État des couches et liens utiles, sans dépendance frontend."""
    cache = request.app.state.cache
    settings = request.app.state.settings

    rows: list[str] = []
    for feed in all_feeds():
        meta: dict[str, Any] = await service.read_meta(cache, feed)
        has_data = bool(meta.get("fetched_at"))
        stale = bool(meta.get("stale"))
        dot = "ok" if has_data and not stale else ("warn" if has_data else "off")
        state = "à jour" if has_data and not stale else ("en retard" if has_data else "en attente")
        count = meta.get("feature_count")
        source = escape(str(meta.get("source_updated_at") or "—"))
        rows.append(
            "<tr>"
            f'<td><span class="dot {dot}"></span>{escape(feed.id)}</td>'
            f'<td class="mono">{escape(feed.label)}</td>'
            f'<td class="mono">{escape(feed.cadence)}</td>'
            f'<td class="num">{count if isinstance(count, int) else "—"}</td>'
            f'<td class="mono">{source}</td>'
            f'<td class="mono">{state}</td>'
            "</tr>"
        )

    return HTMLResponse(
        TEMPLATE.format(
            style=STYLE,
            cards=_cards(settings.mockup_url),
            rows="".join(rows) or '<tr><td colspan="6">aucune couche</td></tr>',
            id="{id}",
        )
    )
