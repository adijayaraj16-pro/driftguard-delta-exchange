# DriftGuard design system

**Editable design:** [DriftGuard — responsive trading workspace](https://www.figma.com/design/cn5mS5t5gvYqGBX54D2ePy). Eight desktop (1200 px) and mobile (390 px) frames cover Market, Strategy Health, Signals & Fill Check, and Paper Allocation. All mock values are illustrative/simulated. Native Figma color and text styles and an editable UI kit are included.

DriftGuard is a strategy-risk workspace for Delta Demo. Use the supplied Delta Exchange reference for its dark tonal surfaces, compact spacing, warm orange accents, and Aileron typography. The dashboard uses DriftGuard branding, a compact status header, and a workspace organized around market data, strategy health, and decision evidence.

## Color

| Token | Value | Use |
| --- | --- | --- |
| Canvas | `#14171D` | App background |
| Surface | `#1D222B` | Sidebar, cards, inputs and tables |
| Border | `#343D4A` | Card and table dividers |
| Text | `#F1F3F5` | Headings, labels and values |
| Muted | `#AEB6C2` | Units, provenance and supporting text |
| Accent | `#FF812F` | Primary actions and the active navigation marker |
| On accent | `#181310` | Labels on filled orange actions |
| Healthy | `#61DBAB` | Healthy state and confirmed recovery |
| Watch | `#FFCC70` | Watch state and simulated data |
| Critical | `#FF8796` | Critical state and failures |
| Cached | `#9AC2FF` | Cached data and its timestamp |

Use orange for actions and a teal or gray comparison series beside the orange series. Pair every risk and provenance color with a readable label.

## Typography and spacing

- Use Aileron Regular (400) for body text, Semibold (600) for labels and controls, and Bold (700) for headings. Keep the font files local to the app. Streamlit’s sans-serif and system fallbacks cover loading failures and glyphs outside the bundled Latin subset.
- Use 16 px body text and 14 px supporting data. Scale the page title from 28 px to 40 px. Use tabular numerals for prices, exposure, and P&L.
- Build spacing on 4, 8, 16, 24 and 32 px increments. Use 8 px corners for inputs and buttons, 12 px for panels, and pill shapes for concise status labels.

## Dashboard layout

- Start with a DriftGuard header, a Delta Demo context label, and the latest sampled BTCUSD close with its source label. Keep setup controls in the sidebar. Market opens by default, followed by Strategy Health, Signals & Fill Check, Paper Allocation, and the live journey. All previous tabs and sidebar controls remain available. The sidebar is collapsed initially; open it with the native Streamlit control.
- On wider screens, use side-by-side panels for complementary evidence such as the replay chart and next-trade allocation. Give the chart the larger column.
- Below 640 px, stack the header and keep the price source visible. Let tabs and wide tables scroll within their own region. Place market metrics above the chart and size the chart to its container.
- Place the status, next allocation and reason before optional visual effects (off by default). Chart legends, currencies, time ranges and data provenance stay visible. When data is absent, show its state beside the affected result.
- Use text and borders for keyboard focus. Keep the effects toggle reachable and support reduced motion.

## Implementation

- The root and dashboard `.streamlit/config.toml` files share the color and typography configuration so both launch locations render the same theme.
- Dashboard CSS styles the DriftGuard header, focus, health panel, and status badges. Keep new component styling scoped to project classes or stable Streamlit test IDs.
- Store the local font files and their distributor’s license under `dashboard/static/fonts/`.

[Delta Exchange visual reference](https://www.delta.exchange/) · [Aileron font distribution](https://fontsource.org/fonts/aileron/about) · [Streamlit theming](https://docs.streamlit.io/develop/concepts/configuration/theming)

## Implementation differences and status semantics

- The global account-level strategy snapshot uses the existing paper-allocation output. Replay-specific health and account-level health can differ. RECOVERY is a display label for a restoration event or improving evidence while allocation is still reduced; it never changes the underlying allocation or order decision.
- Live, cached/stale, simulated and unavailable market/account sources are labelled independently. Cached data is always marked stale; testnet/public 5-minute candles older than 15 minutes also get a stale label. API fallback details are available in an expander.
- Figma uses Inter as an editable substitute for the bundled Aileron web font. Native Streamlit inputs, radio groups, tab scrolling, sidebar, dataframe grid, and Plotly toolbar/legends are retained for accessibility and existing functionality; their precise geometry and data-dependent states differ from the illustrative mockups. Desktop charts use the available workspace width, with stacked cards and a contained horizontally scrolling table on phones.
- The demo-order submission code is unchanged. No orders are submitted by this redesign or its UI checks.

## Verification and deployment (run of 17 Dec 2026)

- Integrated into `main` (the branch Streamlit Cloud deploys, entry point `dashboard/app.py`). The patch did not apply as-is (it was cut from the PR #1 branch, which is behind `main`), so its changes were ported by hand onto the current code: theme, fonts, header with status chips, tab order, effects off, sidebar collapsed.
- Core tabs with extra tools off: Market (opens first), Strategy Health, Signals & Fill Check, Paper Allocation, Live journey (8 steps), Value for Delta. Extra tools: Demo account, Regime Matcher, Loss Explainer, Start here, Learn & practise, Automated checks.
- Automated checks show saved read-only results (`dashboard/tests/last_results.json`, made with `python judge_tests.py`); the public app has no button that runs pytest.
- Tests: `cd dashboard && python -m pytest -q` → 116 passed.
- Browser check at 1440×900 and 390×844 (Edge, fresh session): Market selected first, all 6 main tabs visible, sidebar collapsed, header shows close + IST time + strategy, fill and market source chips, 0 exceptions. Arrow-key tab navigation works. Mobile page width stays 390 px (tables scroll inside their own region). With no account fills, "Show the SIMULATED example" loads labelled simulated fills and the slippage table. Paper Allocation: sustained deterioration → short losing streak changes closed trades 80 → 60. No orders were sent.
