"""
SAGAR-AI :: Knowledge Base Validator

Loads all 4 knowledge base JSON files and runs sanity checks:
  - All port / chokepoint coordinates are within valid lat/lon ranges
  - All corridor references in port records exist in chokepoints.json
  - All corridor references in commodity flows exist in chokepoints.json
  - All port IDs referenced in flows exist in ports.json
  - All alternative route trigger_corridors exist in chokepoints.json
  - Prints a human-readable summary table of ports (with coordinates) and
    chokepoints for a quick sanity check

USAGE
-----
    python knowledge_base/validate_kb.py

Run this after any edits to the JSON files to catch typos / broken references
before they cause silent failures in Module 2 / Module 4.
"""
import json
import sys
from pathlib import Path

KB_DIR = Path(__file__).resolve().parent
CHOKEPOINTS_FILE = KB_DIR / "chokepoints.json"
PORTS_FILE       = KB_DIR / "ports.json"
ALT_ROUTES_FILE  = KB_DIR / "alternative_routes.json"
MAPPING_FILE     = KB_DIR / "commodity_corridor_port_mapping.json"
IMPORTS_FILE     = KB_DIR / "imports_exports.json"


def load(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


def check_coords(lat, lon, label):
    errors = []
    if not (-90 <= lat <= 90):
        errors.append(f"  BAD LAT {lat} in '{label}'")
    if not (-180 <= lon <= 180):
        errors.append(f"  BAD LON {lon} in '{label}'")
    return errors


def validate(verbose: bool = True) -> bool:
    errors = []
    warnings = []

    # ── Load files ──────────────────────────────────────────────────────────
    chokepoints_data = load(CHOKEPOINTS_FILE)
    ports_data       = load(PORTS_FILE)
    alt_routes_data  = load(ALT_ROUTES_FILE)
    mapping_data     = load(MAPPING_FILE)
    imports_data     = load(IMPORTS_FILE)

    valid_corridor_ids = set(chokepoints_data["chokepoints"].keys())
    valid_port_ids     = set(ports_data["ports"].keys())
    valid_alt_ids      = set(alt_routes_data["alternatives"].keys())

    print(f"\n{'='*60}")
    print("SAGAR-AI Knowledge Base Validator")
    print(f"{'='*60}")

    # ── 1. Chokepoints ───────────────────────────────────────────────────────
    print(f"\n[1] Chokepoints ({len(valid_corridor_ids)} loaded)")
    for cid, cp in chokepoints_data["chokepoints"].items():
        lat = cp["coordinates"]["lat"]
        lon = cp["coordinates"]["lon"]
        errs = check_coords(lat, lon, f"chokepoint:{cid}")
        errors.extend(errs)
        status = "OK" if not errs else "!!"
        print(f"  [{status}]  {cp['display_name']:40s}  lat={lat:7.4f}  lon={lon:8.4f}")

    # ── 2. Ports ─────────────────────────────────────────────────────────────
    print(f"\n[2] Ports ({len(valid_port_ids)} loaded)")
    for pid, port in ports_data["ports"].items():
        lat = port["coordinates"]["lat"]
        lon = port["coordinates"]["lon"]
        errs = check_coords(lat, lon, f"port:{pid}")
        errors.extend(errs)

        # Corridor references
        for corridor in port.get("connected_corridors", []):
            if corridor not in valid_corridor_ids:
                errors.append(f"  Port '{pid}' references unknown corridor '{corridor}'")

        status = "OK" if not errs else "!!"
        coast = port.get("coast", "?")
        throughput = port.get("throughput_mmt_fy2526", "?")
        print(f"  [{status}]  {port['display_name'][:40]:40s}  lat={lat:7.4f}  lon={lon:8.4f}  "
              f"coast={coast}  {throughput} MMT")

    # ── 3. Alternative Routes ─────────────────────────────────────────────────
    print(f"\n[3] Alternative Routes ({len(valid_alt_ids)} loaded)")
    for aid, alt in alt_routes_data["alternatives"].items():
        triggers = alt.get("trigger_corridors", [])
        for corridor in triggers:
            if corridor not in valid_corridor_ids:
                errors.append(f"  Alt route '{aid}' trigger_corridor '{corridor}' not in chokepoints.json")

        # Check waypoint coordinates
        for wp in alt.get("waypoints", []):
            errs = check_coords(wp["lat"], wp["lon"], f"alt_route:{aid} waypoint:{wp.get('name','?')}")
            errors.extend(errs)

        status = "OK" if not errors else "~~"
        print(f"  [{status}]  {alt['display_name'][:50]:50s}  status={alt.get('status','?')}")

    # ── 4. Commodity → Corridor → Port Mapping ───────────────────────────────
    print(f"\n[4] Commodity Flows ({len(mapping_data['flows'])} flows loaded)")
    for flow in mapping_data["flows"]:
        fid = flow["id"]
        # Corridor check
        corridor = flow.get("corridor")
        if corridor and corridor not in valid_corridor_ids:
            errors.append(f"  Flow '{fid}' references unknown corridor '{corridor}'")

        # Port checks (origin and destination)
        for port_id in flow.get("origin_ports", []) + flow.get("destination_ports", []):
            if port_id not in valid_port_ids:
                errors.append(f"  Flow '{fid}' references unknown port '{port_id}'")

        # Alt routes check
        for ar in flow.get("alternative_routes_if_disrupted", []):
            if ar not in valid_alt_ids:
                warnings.append(f"  Flow '{fid}' references alt route '{ar}' not in alternatives")

        exposure = flow.get("exposure", {}).get("level", "?")
        direction = flow.get("direction", "?")
        print(f"  [OK]  {fid[:50]:50s}  {direction:6s}  exposure={exposure}")

    # ── 5. Imports/Exports ───────────────────────────────────────────────────
    print(f"\n[5] Imports/Exports")
    summary = imports_data.get("trade_summary", {})
    print(f"  Total imports:  ${summary.get('total_imports_usd_bn', '?')}B")
    print(f"  Total exports:  ${summary.get('total_exports_usd_bn', '?')}B")
    print(f"  Trade deficit:  ${summary.get('trade_deficit_merchandise_usd_bn', '?')}B")

    # Corridor exposure summary
    exposure_summary = imports_data.get("corridor_exposure_summary", {})
    print(f"\n  Corridor Exposure Summary:")
    for cid, exp in exposure_summary.items():
        if cid.startswith("_"):
            continue
        if cid not in valid_corridor_ids:
            warnings.append(f"  imports_exports.json corridor_exposure_summary key '{cid}' not in chokepoints.json")
        imports_at_risk = exp.get("imports_at_risk_usd_bn", "?")
        exports_at_risk = exp.get("exports_at_risk_usd_bn", "?")
        print(f"    {cid:20s}  imports@risk=${imports_at_risk}B  exports@risk=${exports_at_risk}B")

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    if warnings:
        print(f"WARNINGS ({len(warnings)}):")
        for w in warnings:
            print(f"  [WARN]  {w}")
    if errors:
        print(f"\nERRORS ({len(errors)}) -- fix these before using KB in downstream modules:")
        for e in errors:
            print(f"  [ERR]  {e}")
        print(f"\n{'='*60}")
        print("RESULT: FAILED -- knowledge base has errors")
        return False
    else:
        print("RESULT: PASSED -- all references valid, all coordinates in range")
        print(f"{'='*60}\n")
        return True


if __name__ == "__main__":
    # Ensure UTF-8 output on Windows (avoids cp1252 encoding errors with symbols)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ok = validate()
    sys.exit(0 if ok else 1)
