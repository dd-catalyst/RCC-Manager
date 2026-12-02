# Equal pin resistance, unequal settling

Two input gates both have 15 Ω access resistance, 10 fF of local ground capacitance and 5 fF of direct external coupling. A distributed step calculation places their 50% crossings at 2.147 and 1.230 ps. This synthetic example illustrates how matching only the pin totals can miss clock metal loading the access route.

```sh
python -m pip install .
python examples/parasitic_review/run.py --out reports/parasitic-review
rcc-manager device-match examples/input_pair.dspf M1 M2 --drive-ohm 100 --stop-ps 50 --trials 6 --json
```

Open `reports/parasitic-review/review.html` on a PC. An agent can read the same six reports in `review.json`. The teaching circuits contain no process or customer data.

| Observation | Engineering interpretation |
| --- | --- |
| M1:G arrives 0.917 ps later with a 100 Ω Thevenin driver on each input. The other domains are held at AC ground. | The same gate loading and port resistance can conceal extra capacitance partway along one route. This test measures loading by a quiet clock. Clock switching is a separate stimulus. |
| The largest skew improvement in the six tested edits comes from C_PK1 at line 14, between INP:via (4, 10) and CLK:1 (4, 9). Halving it from 12 to 6 fF brings the skew to 0.461 ps. | Inspect the clock/input proximity at these endpoints first. Check facing length, spacing and layer overlap in the actual layout. The coordinate pair identifies where to inspect. It cannot establish the complete conductor shape. |
| A second clock-lane fixture has 24 fF between P and K, spread over three M2/M2 capacitors. At P_RX the first moment is 3.884 ps and t50 is 2.716 ps with a 100 Ω source. | The first moment summarizes the distributed RC response. Use the waveform crossing for a 50% timing budget. |
| Comparing the clock-lane baseline and balanced revisions finds six changed capacitor values and one changed resistor value across three net inventories. The baseline passes the declared-cap and connectivity checks. | Re-extraction lets the reviewer see what else moved with the coupling fix. Ten terminal-separating branches in the baseline are reported separately for structural inspection. |
| In the strapped-contact fixture two branches of 10 and 20 Ω connect the source contacts to one receiver. The solution is 6.667 Ω. | The hand calculation is 10 × 20 / (10 + 20). The 10 Ω branch contributes 4.444 Ω under the unit-current test. |

The timing uses a passive linear model and a 1 V ideal step behind the specified resistance. The perturbation is an electrical experiment. To claim a layout improvement, repeat extraction after the physical edit and recheck coupling, settling and matching. [Complete routing change example](../clock_lane/README.md)
