#!/usr/bin/env python3
"""Check actual dashboard QML expressions against bar geometry contracts.

Uses Node for QML's JavaScript arithmetic; does not start the desktop shell.
An optional QML path allows checking a preserved pre-fix source snapshot.
"""
from pathlib import Path
import itertools
import json
import re
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
source = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "src/quickshell/calendar/Dashboard.qml"
text = source.read_text()
registry = (REPO / "src/quickshell/singletons/system/SurfaceRegistry.qml").read_text()

def binding(qml, name):
    match = re.search(r"^    (?:readonly )?property (?:real|int) " + name + r": (.+)$", qml, re.M)
    assert match, f"{name} binding missing"
    return match.group(1)

expressions = {name: binding(text, name) for name in
               ("barHeight", "barInset", "modularGap", "edgeOffset", "barEndRadius")}
expressions.update({name: binding(registry, name) for name in
                    ("barRawHeight", "barPixelHeight", "barPixelMargin", "barHoleThickness")})
expressions["inset"] = binding(registry, "barInset")
assert re.search(r"^    barHoleThickness: SurfaceRegistry.barHoleThickness$", text, re.M)
cases = [dict(style=style, scale=scale, height=height, margin=margin,
              autohide=state == "autohide", hidden=state != "visible")
         for style, scale, height, margin, state in itertools.product(
             ("modular", "solid", "fill"), (.75, .9, 1, 1.5),
             (28, 40, 48), (0, 4, 10, 24), ("visible", "autohide", "fullscreen"))]
script = r'''
const fs = require("node:fs");
const {expressions: e, cases} = JSON.parse(fs.readFileSync(0, "utf8"));
function evaluate(name, scope) {
    return new Function(...Object.keys(scope), "return " + e[name])(...Object.values(scope));
}

for (const c of cases) {
    const Config = {barThickness: c.height, barScale: c.scale, barMargin: c.margin};
    const s = x => x;
    const geometry = {Config, Scaler: {s}};
    geometry.barRawHeight = evaluate("barRawHeight", geometry);
    geometry.barPixelHeight = evaluate("barPixelHeight", geometry);
    geometry.barPixelMargin = evaluate("barPixelMargin", geometry);
    geometry.isSolidBar = c.style === "solid";
    geometry.isFillBar = c.style === "fill";
    geometry.barAutohide = c.autohide;
    geometry.barInset = evaluate("inset", geometry);
    const dashboard = {Config, s, SurfaceRegistry: geometry, barStyle: c.style,
        isSolid: c.style !== "modular", isBarEffectivelyHidden: c.hidden,
        ThemeBackend: {borderRadius: 12}};
    for (const name of ["barHeight", "barInset", "modularGap"])
        dashboard[name] = evaluate(name, dashboard);
    c.actual = {height: dashboard.barHeight, inset: dashboard.barInset,
        offset: evaluate("edgeOffset", dashboard), radius: evaluate("barEndRadius", dashboard),
        mask: evaluate("barHoleThickness", geometry)};
}
process.stdout.write(JSON.stringify(cases));
'''
result = subprocess.run(["node", "-e", script],
                        input=json.dumps({"expressions": expressions, "cases": cases}),
                        capture_output=True, text=True, check=True)
checked = json.loads(result.stdout)
failures = []
for case in checked:
    # Bar.qml rounds scaled thickness before adding its unscaled edge margin.
    expected_height = int(case["height"] * case["scale"] + .5)
    if case["hidden"]:
        expected_offset = 10 if case["style"] == "modular" else 0
    elif case["style"] == "modular":
        expected_offset = expected_height + case["margin"] + 6  # upstream clearance
    elif case["style"] == "solid":
        expected_offset = expected_height + case["margin"]
    else:
        expected_offset = expected_height
    expected_mask = expected_height + (0 if case["style"] == "fill" else case["margin"])
    expected_radius = min(int(12 * case["scale"] + .5) if case["style"] == "fill" else 12, expected_height / 2)
    expected_inset = expected_height + (case["margin"] if case["style"] == "solid" and not case["autohide"] else 0)
    if case["actual"] != dict(height=expected_height, inset=expected_inset,
                              offset=expected_offset, mask=expected_mask, radius=expected_radius):
        failures.append({**case, "expected_height": expected_height, "expected_offset": expected_offset,
                         "expected_mask": expected_mask, "expected_radius": expected_radius})
assert not failures, f"{len(failures)} cases failed; first: {failures[0]}"
print(f"Dashboard placement, input mask and radius: {len(checked)} cases passed (3 styles, scale, thickness, margin, visible/autohide/fullscreen).")
