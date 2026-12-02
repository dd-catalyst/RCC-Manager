"""Offline clock coupling review for engineers and machine-readable consumers."""

from html import escape
import json


def table(labels, rows):
    headings = "".join(f"<th>{escape(label)}</th>" for label in labels)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>" for row in rows)
    return f"<div class='scroll'><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>"


def diagnostic_html(report):
    coverage = report["coverage"]
    t = report["thresholds"]
    text = [
        "<h1>时钟耦合诊断</h1>",
        f"<p>{escape(report['source'])} · {coverage['physical_pairs']:,} 对物理网络 · {len(report['clocks'])} 条候选时钟</p>",
    ]
    text.append(
        f"<p>在 {coverage['clock_to_victim_pairs']:,} 对时钟与受扰网之间，"
        f"{coverage['named_matches']} 对具名信号和 {coverage['anonymous_matches']} 对内部编号网络达到筛查条件。</p>"
    )
    text.append(
        f"<details><summary>筛查条件和时钟范围</summary><p>互容 ≥ {t['min_ff']:g} fF 且占受扰网提取负载 ≥ {t['min_pct']:g}%，"
        f"或互容 ≥ {t['large_ff']:g} fF。负载取对地电容加全部跨网耦合。"
        "时钟电源、时钟到时钟及同网内部电容单独处理。名称推断需要结合原理图确认。</p><p>"
        + escape("、".join(report["clocks"]) or "未识别到时钟")
        + "</p></details>"
    )
    scenario = report.get("edge_scenario")
    if scenario:
        text.append(
            f"<p>下表估算静止受扰网在 {scenario['swing_V']:g} V、{scenario['edge_ps']:g} ps 线性时钟边沿结束时的扰动幅值。"
            f"模型使用集总提取电容、{scenario['extra_load_fF']:g} fF 额外负载和表中驱动电阻，其他网络保持静止。实际毛刺取决于偏置、器件负载及采样相位。</p>"
        )
    for label, key in (
        ("具名信号 · 按占比", "by_fraction"),
        ("具名信号 · 按绝对互容", "by_capacitance"),
        ("内部编号网络 · 按占比", "anonymous_by_fraction"),
    ):
        if key == "by_capacitance" and report[key] == report["by_fraction"]:
            continue
        text.append("<h2>" + label + "</h2>")
        fields = ["时钟", "受扰网", "互容 / fF", "受扰网负载 / fF", "占比 / %", "相对同总线其他相位中位数", "最大单元及源行"]
        if scenario:
            fields.extend(f"{r:g} Ω 情景 / mV" for r in scenario["rdrive_ohm"])
        rows = []
        if len(report[key]) > 25:
            text.append(f"<p>展示前 25 对，页面内嵌 JSON 包含本次输出的全部 {len(report[key])} 对。</p>")
        for item in report[key][:25]:
            trace = item["evidence"] or {}
            info = f"{trace.get('element','—')} · L{trace['line']}" if "line" in trace else "—"
            ratio = item.get("clock_bus_peers", {}).get("ratio")
            row = [
                item["clock"],
                item["victim"],
                f"{item['cc_fF']:.5g}",
                f"{item['load_fF']:.5g}",
                f"{item['share_pct']:.4g}",
                f"{ratio:.2f}×" if ratio is not None else "—",
                info,
            ]
            row.extend(f"{p['peak_mV']:.4g}" for p in item.get("scenario_peaks", []))
            rows.append(row)
        text.append(table(fields, rows) if rows else "<p>没有达到当前门槛的候选。</p>")
    for pair in report["differential"]:
        text.append("<h2>" + escape(pair["left"]) + " / " + escape(pair["right"]) + "</h2>")
        if pair["by_asymmetry"]:
            text.append(
                table(
                    ["同一时钟", "左端 / fF", "右端 / fF", "左减右 / fF", "占各自负载的差 / 百分点"],
                    [
                        [r["clock"]]
                        + [f"{r[k]:.5g}" for k in ("left_fF", "right_fF", "delta_fF", "share_delta_pp")]
                        for r in pair["by_asymmetry"]
                    ],
                )
            )
        else:
            text.append("<p>在所选时钟与这两个端点之间，提取网表未记录直接互容。间接路径和未识别的内部时钟仍需另查。</p>")
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    css = """*{box-sizing:border-box}body{font:16px/1.6 system-ui,'Microsoft YaHei',sans-serif;background:#f6f7f4;color:#173430;margin:30px auto;padding:0 18px;max-width:1150px}h1{font-size:36px;margin-bottom:6px}h2{margin-top:30px;font-size:22px}summary{cursor:pointer;color:#006558;font-weight:bold}table{border-collapse:collapse;width:100%;background:white}td,th{text-align:left;border-bottom:1px solid #d4dfdb;padding:6px 10px;font-variant-numeric:tabular-nums}th{background:#e6eeeb}.scroll{overflow:auto}svg{width:100%;max-width:800px}details{padding:8px 0}code{overflow-wrap:anywhere}"""
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>RCC Manager · 时钟耦合诊断</title><style>"
        + css
        + "</style><main>"
        + "".join(text)
        + '</main><script type="application/json" id="rcc-diagnosis">'
        + encoded
        + "</script></html>"
    )
