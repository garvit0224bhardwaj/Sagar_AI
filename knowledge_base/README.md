# India Dependency Knowledge Base — PRD Module 3

Static reference dataset from **PRD Section 7**. Built as structured JSON, sourced from
public data (PPAC, DGCI&S, Ministry of Commerce, IPA, ICRA, EIA). Cite these sources
in the deck — they're real and defensible.

---

## Files

| File | Description | Key for |
|---|---|---|
| `chokepoints.json` | 4 chokepoints — coordinates, India exposure %, historical incidents, disruption impact | Module 2 (risk labeling), Module 4 (impact), Module 5 (map) |
| `ports.json` | 10 major Indian ports — lat/lon, cargo specialty, coast, throughput, SPR nearby | Module 5 (map pins), Module 4 (affected ports list) |
| `alternative_routes.json` | 7 rerouting options — waypoints, cost/time tradeoffs, commodity suitability | Module 4 (recommendation engine) |
| `commodity_corridor_port_mapping.json` | 14 trade flow records — commodity → corridor → ports with exposure level and disruption impact | Module 4 (impact quantification) |
| `imports_exports.json` | India import/export breakdown by commodity and partner (FY 2025) + corridor exposure summary | Module 4 (dollar impact), slides |
| `validate_kb.py` | Validation script — cross-checks all JSON files for broken references, bad coordinates | CI / development sanity check |

---

## Quickstart

```bash
# Validate all KB files (no dependencies beyond stdlib + json)
python knowledge_base/validate_kb.py
```

---

## Data model overview

```
chokepoints.json                      ports.json
    └── corridors                         └── ports
         ├── hormuz                             ├── mundra          ← lat/lon
         ├── red_sea_suez                       ├── deendayal_kandla
         ├── malacca                            ├── jnpa_nhava_sheva
         └── bab_el_mandeb                      └── ... (10 total)
                │                                        │
                └───────────────────────────────────────┘
                        commodity_corridor_port_mapping.json
                            (14 flow records — commodity → corridor → ports)
                                        │
                                        ▼
                        alternative_routes.json (7 routes, trigger_corridors)
                                        │
                                        ▼
                        imports_exports.json (corridor_exposure_summary $values)
```

---

## Key figures (for the deck — cite these)

### Corridor exposure (India trade at risk)

| Corridor | Imports at risk | Exports at risk | Primary commodities |
|---|---|---|---|
| **Hormuz** | ~$170B/yr | ~$30B/yr | Crude oil ($139B), LNG ($22B), LPG ($10B) |
| **Red Sea/Suez** | ~$80B/yr | ~$135B/yr | Textiles ($36B), Pharma ($27B), Petro products ($72B) |
| **Malacca** | ~$130B/yr | ~$28B/yr | Electronics ($86B), Machinery ($58B), APIs |

### Alternative routes — top-line tradeoffs

| Alternative | Trigger | +Days | +Cost/vessel | Availability |
|---|---|---|---|---|
| Cape of Good Hope | Suez closure | +12 days | +$450K | ✅ Immediate |
| SPR drawdown | Hormuz closure | — | — | ✅ Immediate (64-day buffer) |
| Lombok Strait | Malacca disruption | +2 days | +5% fuel | ✅ Immediate |
| INSTC | Suez disruption | −22 days (vs Suez) | −30% theoretical | ⚠️ Partial ops / sanctions risk |
| IMEC | Both corridors | −40% theoretical | TBD | 🔴 5+ years out |

---

## Honest caveats (state in the deck per PRD Section 8.4)

1. **Exposure percentages are estimates** — PPAC / DGCI&S don't publish a single
   "% of crude via Hormuz" figure. The 40–45% figure is the hackathon brief's own
   citation; some analyses using origin-country data put Gulf-origin crude at 80%+.
   Use 40–45% as the conservative/defensible on-slide figure with a footnote.
2. **Trade values are FY 2025 estimates** — actual figures change quarterly. Verify
   against the latest Ministry of Commerce monthly trade release before the presentation.
3. **Alternative route costs are indicative** — freight markets are volatile. The
   Drewry/ICRA figures for Cape rerouting (2024 Houthi crisis context) are the
   best publicly available source; a real system would ingest live freight indices.
4. **SPR figures** — India's SPR fill level is not disclosed in real-time; 64-day
   estimate assumes ~100% fill of the three operational caverns (Visakhapatnam,
   Padur, Mangaluru).
