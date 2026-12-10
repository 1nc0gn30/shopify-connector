<p align="center">
  <img src="assets/hero-banner.svg" alt="Shopify Connector — Shopify GraphQL Admin API Engine, Etsy-to-Shopify Transpiler, Margin Calculator & MCP Server" width="100%" />
</p>

<h1 align="center">Shopify Connector</h1>

<p align="center">Zero-dependency Python 3.10+ Shopify GraphQL Admin API client, Etsy-to-Shopify productCreate transpiler, SEO auditor, margin calculator, and Model Context Protocol server.</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="License: MIT" />
  <img src="https://img.shields.io/badge/python-3.10+-blue?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/version-2.6.0-informational?style=flat-square" alt="Version 2.6.0" />
  <img src="https://img.shields.io/badge/tests-pytest-lightgrey?style=flat-square" alt="Tests: pytest" />
</p>

| Runtime | Default endpoint | Model Context Protocol tools | License |
| --- | --- | --- | --- |
| Python 3.10+, stdlib only | `http://127.0.0.1:8113` | 7 stdio JSON-RPC 2.0 tools | MIT |

## 30-Second Quickstart

```bash
git clone https://github.com/1nc0gn30/shopify-connector.git
cd shopify-connector
python3 -m pip install -e .

# Serve the workstation on http://127.0.0.1:8113
python3 server.py --host 127.0.0.1 --port 8113
```

Alternate entry points, verified in `package.json` and `bin/`:

```bash
shopify-connector serve --host 127.0.0.1 --port 8113
npm start    # python3 server.py --host 127.0.0.1 --port 8113
npm run serve  # static public/ directory on port 8113
```

- Dossier: [https://zoth.nullai.tech/tools/shopify-connector](https://zoth.nullai.tech/tools/shopify-connector)
- Repository: [https://github.com/1nc0gn30/shopify-connector](https://github.com/1nc0gn30/shopify-connector)

## Overview

`shopify-connector` provides local-first catalog audit, listing transpilation, and GraphQL Admin API access, with deterministic offline simulation when store credentials are absent:

- **Etsy-to-Shopify transpiler**: converts Etsy titles, tag arrays, descriptions, and retail prices into validated Shopify GraphQL `productCreate` mutations with URL handles and SEO metafields.
- **SEO and listing auditor**: scores titles, handles, tag coverage, and description word counts on a `0-100` rubric (`A+` through `F`) with deduction breakdowns.
- **Plan-tier margin calculator**: computes gateway fees for `basic` (`2.9% + $0.30`), `shopify` (`2.6% + $0.30`), and `advanced` (`2.4% + $0.30`) plans, plus POD production cost and optional `15%` ad CAC.
- **Loopback HTTP workstation**: serves the browser deck and REST API on `127.0.0.1:8113` (stdlib `http.server`, SSE at `/api/stream` and `/api/events`).
- **Model Context Protocol (MCP) server**: 7 stdio JSON-RPC 2.0 tools for agents (`shopify-connector mcp`).

```mermaid
flowchart LR
    CLI[shopify-connector CLI] --> S[Loopback HTTP 127.0.0.1:8113]
    CLI --> M[MCP stdio server]
    E[Etsy listing] --> T[transpiler.py]
    T --> G[GraphQL productCreate]
    P[Product title handle tags desc] --> A[seo_engine audit 0-100]
    R[retail pod shipping plan] --> C[margin calc net profit]
    S --> API[/api audit profit transpile create-draft/]
    M --> TOOLS[7 MCP tools]
```

## CLI and API

CLI prog is `shopify-connector` (`src/shopify_connector/cli.py`); default command is `serve`. Version string is `shopify-connector 2.6.0`.

| Area | Command / Route | Source |
| --- | --- | --- |
| Help / version | `shopify-connector --help`, `shopify-connector -v` | `src/shopify_connector/cli.py` |
| Status | `shopify-connector status --json`, `shopify-connector --json` | `src/shopify_connector/cli.py` |
| Serve | `shopify-connector serve --host 127.0.0.1 --port 8113` | `src/shopify_connector/cli.py`, `server.py` |
| Audit | `shopify-connector audit --title ... --handle ... --tags ... --desc ... --json` | `src/shopify_connector/cli.py` |
| Margins | `shopify-connector profit --retail 38.99 --pod 14.50 --plan basic --ads --json` | `src/shopify_connector/cli.py` |
| Transpile | `shopify-connector transpile --title ... --tags ... --price 36.99 --json` | `src/shopify_connector/cli.py` |
| Search | `shopify-connector search --query "sweatshirt" --limit 5 --json` | `src/shopify_connector/cli.py` |
| MCP | `shopify-connector mcp` | `src/shopify_connector/mcp_server.py` |
| TUI | `shopify-connector-tui --json`, `--benchmark`, `--frames 18` | `bin/shopify-connector-tui` |
| Health | `GET /health`, `GET /api/health` | `src/shopify_connector/server.py` |
| Shop / stats | `GET /api/info`, `GET /api/stats` | `src/shopify_connector/server.py` |
| Catalog | `GET /api/products?q=...&limit=20`, `GET /api/export?format=json\|csv` | `src/shopify_connector/server.py` |
| Events | `GET /api/stream`, `GET /api/events` (SSE) | `src/shopify_connector/server.py` |
| Audit | `POST /api/audit` | `src/shopify_connector/server.py` |
| Profit | `POST /api/profit` | `src/shopify_connector/server.py` |
| Transpile | `POST /api/transpile` | `src/shopify_connector/server.py` |
| Draft | `POST /api/create-draft` | `src/shopify_connector/server.py` |

MCP client configuration:

```json
{
  "mcpServers": {
    "shopify-connector": {
      "command": "shopify-connector",
      "args": ["mcp"]
    }
  }
}
```

MCP tools (`src/shopify_connector/mcp_server.py`): `shopify_search_products`, `shopify_audit_listing`, `shopify_calculate_margins`, `shopify_transpile_etsy`, `shopify_create_draft_product`, `shopify_get_shop_info`, `shopify_inventory_check`.

On ZothOS workstations, `shopify-connector` and `shopify-connector-tui` install to `/usr/local/bin/`:

```bash
shopify-connector --json
shopify-connector-tui --json
shopify-connector serve --port 8113
```

## Testing and verification

```bash
# Run the pytest suite (testpaths = tests/)
PYTHONPATH=src python3 -m pytest -q

# Scan repository with gitleaks
gitleaks detect --source . --no-banner --redact
```

## Support

Shopify Connector is free and open-source with no paywall. Optional community support:

- [Buy Us a Coffee via Stripe](https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X)
- Solana tip address: `GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK`

<details>
<summary>Repository tree</summary>

```text
.
├── assets/hero-banner.svg
├── bin/shopify-connector
├── bin/shopify-connector-tui
├── public/                 # static deck (index.html, shopify_deck.js, style.css)
├── server.py               # root launcher: --host --port --public-dir (default 127.0.0.1:8113)
├── src/shopify_connector/
│   ├── client.py           # GraphQL Admin API client and offline catalog simulator
│   ├── transpiler.py       # Etsy listing -> Shopify GraphQL productCreate builder
│   ├── seo_engine.py       # SEO scorer and plan-tier fee and margin calculator
│   ├── mcp_server.py       # JSON-RPC 2.0 stdio MCP server (7 tools)
│   ├── server.py           # loopback HTTP API, SSE stream, browser deck
│   └── cli.py              # unified CLI entrypoint (shopify-connector)
└── tests/                  # pytest suite (pytest tests)
```

</details>

## License and attribution

MIT License — see [LICENSE](LICENSE) for full text.

Engineered by **Neal Frazier Tech (`@1nc0gn30`) • NullAI Platform** ([https://nullai.tech](https://nullai.tech)) • [GitHub Repository](https://github.com/1nc0gn30/shopify-connector).
