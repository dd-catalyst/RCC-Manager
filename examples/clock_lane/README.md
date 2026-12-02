# The quieter input that failed matching

A layout engineer has a clock lane between two matched inputs, P and N. The P receiver picks up a clock edge. Moving the clock away from P seems attractive. There is also a single via at the P landing and a four-cut array at N. Which change is worth the routing space?

![Three layouts and their receiver noise and coupling mismatch](case-study.png)

| DSPF / GDS | Clock centre Y | P via cuts | P receiver peak | P path resistance | Absolute P/N clock coupling difference |
|---|---:|---:|---:|---:|---:|
| Before | 1.5 µm | 1 | 99.11 mV | 14.24 Ω | 21.82 fF |
| Clock moved close to N | 6.5 µm | 4 | 9.06 mV | 8.24 Ω | 21.82 fF |
| Clock centred | 4.0 µm | 4 | 16.61 mV | 8.24 Ω | 0.00 fF |

**Inspect the receiver end first.** The baseline contains three equal 8 fF clock capacitors. Halving the one nearest P_RX reduces its peak by 16.60 mV. Halving the one nearest the driver reduces it by 16.00 mV. Inspect the actual M2 shapes at the terminals of `C_PK3`. KLayout measures a 0.5 µm edge gap and a 48 µm common run. Each capacitor in this model covers 16 µm of that run.

**Fix the landing independently.** Halving `R_PV` saves 4 Ω on the path and changes the clock peak by less than 0.01 mV. KLayout finds one cut in a 1 µm² metal overlap. Both candidate layouts fit a four-cut array there, bringing the P and N paths to 8.24 Ω each. In a real process, check enclosure, current sharing, landing parasitics and electromigration.

**Choose the centred route for this brief.** The 25 mV noise limit alone accepts both edits. The 1 fF matching limit rejects the 6.5 µm route because it transfers exposure to N. The centred route passes all four budgets. With a different matching or noise budget the decision could change.

## Reproduce

From the repository root, on Python 3.9 or later:

```sh
python -m pip install '.[markers]'
rcc-manager eco examples/clock_lane/before.dspf \
  --brief examples/clock_lane/brief.json --after examples/clock_lane/balanced.dspf \
  --layout examples/clock_lane/before.gds --cell clock_lane \
  --layer-map examples/clock_lane/layers.json --coord-unit um \
  --html reports/clock-lane.html --json > balanced.json
```

Open the HTML locally. Repeat with `--after examples/clock_lane/overcorrected.dspf` to see the failed budget. For a headless install, `pip install .` is sufficient for the electrical analysis. Omit the four geometry arguments. Agents can read `priorities`, `experiments[].evidence` and `revision.checks` in the JSON. A successfully executed analysis returns exit code 0 even when a design budget fails.

## What was modelled

All three layouts and netlists are original synthetic fixtures. Run `python examples/clock_lane/generate.py --gds --out build/clock-lane` to regenerate them. The generator uses a 0.12 Ω/square sheet, 8 Ω per ideal parallel cut, ground loads of 13 fF per leg and a teaching coupling law of 0.25 fF × run length / edge gap, with both lengths in µm. The clock edge is uniform, 0.8 V in 20 ps, the driver holds P quiet through 100 Ω, and the observation point is P_RX. The result measures an extracted-network scenario with these parameters. It does not include transistor models, a calibrated field solver or foundry design rules.

For your own layout, run the same extractor, corner, reduction settings and receiver conditions on both revisions. Supply comparable port names in both DSPFs. Confirm the sensitive phase and available noise margin in transistor-level simulation.
