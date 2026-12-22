"""Write a self-contained HTML report from the marts: what happened, and what to do about it."""

import json
from html import escape
from pathlib import Path

import psycopg

STYLE = """
:root{color-scheme:light;--bg:#f6f6f4;--card:#fff;--ink:#191919;--soft:#666;--grid:#e6e6e3;
--s1:#257de0;--s2:#f47230;--s3:#00b894}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;
--soft:#9c9c9c;--grid:#333;--s1:#338ced;--s2:#e76624;--s3:#00a888}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,sans-serif}main{max-width:1080px;margin:auto;padding:28px 20px}
h1{font-size:24px;margin:0}h2{font-size:16px;margin:0 0 4px}p{margin:0}.soft{color:var(--soft)}
section{background:var(--card);border:1px solid var(--grid);border-radius:10px;padding:18px;
margin-top:16px;overflow-x:auto}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:16px;margin-top:16px}
.tiles section{margin:0}.big{font-size:28px;font-weight:650}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(400px,1fr));gap:16px}
@media(max-width:480px){.two{grid-template-columns:1fr}}
li{margin:6px 0}ol{margin:6px 0 0;padding-left:20px}
table{border-collapse:collapse;width:100%;margin-top:8px}th{color:var(--soft);font-weight:500}
th,td{text-align:left;padding:6px 10px 6px 0;border-bottom:1px solid var(--grid)}
.n{text-align:right;font-variant-numeric:tabular-nums}
svg{width:100%;height:auto;display:block}svg text{fill:var(--soft);font-size:12px}
.key{display:flex;gap:18px;margin:6px 0}.key i{display:inline-block;width:14px;height:3px;
margin-right:6px;vertical-align:middle}
.chart{position:relative}.tip{position:absolute;top:0;pointer-events:none;background:var(--card);
border:1px solid var(--grid);border-radius:6px;padding:6px 9px;font-size:12px;white-space:pre;
display:none}
"""

SCRIPT = """
document.querySelectorAll('.chart').forEach(c=>{
 const d=JSON.parse(c.dataset.points),s=c.querySelector('svg'),t=c.querySelector('.tip'),
 g=s.querySelector('.cross');
 s.onpointermove=e=>{const b=s.getBoundingClientRect(),x=(e.clientX-b.left)/b.width*d.w;
  const i=Math.max(0,Math.min(d.x.length-1,Math.round((x-d.l)/(d.r-d.l)*(d.x.length-1))));
  const px=d.l+(d.r-d.l)*i/(d.x.length-1);g.setAttribute('x1',px);g.setAttribute('x2',px);
  g.style.display='';t.style.display='block';
  t.textContent=d.x[i]+'\\n'+d.s.map(q=>q.name+': '+(q.v[i]===null?'no data':q.v[i]+d.u)).join('\\n');
  t.style.left=Math.min(px/d.w*b.width+10,b.width-t.offsetWidth)+'px'};
 s.onpointerleave=()=>{g.style.display='none';t.style.display='none'}});
"""


def line_chart(days: list, series: dict[str, list], unit: str, limit: float | None = None) -> str:
    width, height, left, right, top, bottom = 520, 230, 44, 508, 12, 200
    values = [v for vs in series.values() for v in vs if v is not None]
    low, high = min(values), max([*values, limit] if limit is not None else values)
    pad = (high - low or 1) * 0.08
    low, high = low - pad, min(high + pad, 100) if unit == "%" else high + pad

    def x(i: int) -> float:
        return left + (right - left) * i / max(len(days) - 1, 1)

    def y(v: float) -> float:
        return bottom - (bottom - top) * (v - low) / (high - low)

    parts = []
    for k in range(5):
        v = low + (high - low) * k / 4
        parts.append(
            f'<line x1="{left}" x2="{right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--grid)"/>'
            f'<text x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.0f}</text>'
        )
    for i in range(0, len(days), max(len(days) // 5, 1)):
        if x(i) < right - 25:
            parts.append(f'<text x="{x(i):.1f}" y="220" text-anchor="middle">{days[i]:%d %b}</text>')
    if limit is not None:
        parts.append(
            f'<line x1="{left}" x2="{right}" y1="{y(limit):.1f}" y2="{y(limit):.1f}" '
            f'stroke="var(--soft)" stroke-dasharray="5 4"/>'
            f'<text x="{left + 4}" y="{y(limit) + 14:.1f}">limit {limit:g}</text>'
        )
    legend = []
    for n, (name, vs) in enumerate(series.items(), start=1):
        path, pen = "", "M"
        for i, v in enumerate(vs):
            if v is None:
                pen = "M"
                continue
            path += f"{pen}{x(i):.1f} {y(v):.1f}"
            pen = "L"
        parts.append(
            f'<path d="{path}" fill="none" stroke="var(--s{n})" stroke-width="2" '
            'stroke-linejoin="round"/>'
        )
        legend.append(f'<span><i style="background:var(--s{n})"></i>{escape(name)}</span>')
    data = {
        "x": [f"{d:%d %b}" for d in days], "w": width, "l": left, "r": right, "u": unit,
        "s": [{"name": k, "v": v} for k, v in series.items()],
    }
    return (
        f'<div class="key">{"".join(legend)}</div>'
        f'<div class="chart" data-points="{escape(json.dumps(data), quote=True)}">'
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="line chart">{"".join(parts)}'
        f'<line class="cross" y1="{top}" y2="{bottom}" stroke="var(--soft)" style="display:none"/>'
        '</svg><div class="tip"></div></div>'
    )


def table(headers: list[str], rows: list, numeric: set[int]) -> str:
    def cell(tag: str, i: int, value: object) -> str:
        return f'<{tag}{" class=n" if i in numeric else ""}>{escape(str(value))}</{tag}>'

    head = "".join(cell("th", i, h) for i, h in enumerate(headers))
    body = "".join(
        "<tr>" + "".join(cell("td", i, v) for i, v in enumerate(row)) + "</tr>" for row in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def write_report(conn: psycopg.Connection, path: Path) -> None:
    def query(text: str, params: list | None = None) -> list:
        return conn.execute(text, params).fetchall()

    built, passed, failed, incomplete, first, begin, end = query(
        "select sum(units_built), sum(units_passed), sum(units_failed), sum(units_incomplete), "
        "sum(units_passed_first_time), min(production_date), max(production_date) "
        "from marts.mart_daily_quality"
    )[0]
    if not built:
        raise ValueError("no units have been loaded, so there is nothing to report")
    read, rejected = query(
        "select sum(rows_read), sum(rows_rejected) from ops.ingested_files"
    )[0]
    lots = query(
        "select component, lot_number, units, failure_rate, other_failure_rate "
        "from marts.mart_lot_risk where is_flagged order by z_score desc"
    )
    drifts = query(
        "select station_id, test_name, min(test_date), max(test_date), count(*) "
        "from marts.mart_station_drift where is_flagged group by 1, 2 order by 5 desc"
    )
    downtime = query(
        "select station_id, sum(stop_count), round(sum(down_minutes)), "
        "round(100 * avg(availability), 1) from marts.mart_station_downtime "
        "group by 1 order by 3 desc"
    )
    rejects = query(
        "select dataset, reason, count(*) from ops.rejected_rows, unnest(reasons) reason "
        "group by 1, 2 order by 3 desc"
    )

    actions = [
        f"<b>Hold lot {escape(lot)}.</b> Its {escape(part)} test failed first time on "
        f"{rate:.1%} of {units:,} devices, against {other:.1%} for other lots. "
        f"Run <code>traceline trace {escape(lot)}</code> for the device list."
        for part, lot, units, rate, other in lots
    ]
    actions += [
        f"<b>Check station {escape(station)}.</b> Its {escape(test)} readings moved away from the "
        f"other stations on {count} days between {since:%d %b} and {until:%d %b}. Recalibrate it, "
        "then retest recent devices."
        for station, test, since, until, count in drifts
    ]
    if incomplete:
        actions.append(
            f"<b>Do not ship {incomplete:,} incomplete devices.</b> At least one required test "
            "has no valid result."
        )

    quality = query(
        "select production_date, line, 100 * first_pass_yield from marts.mart_daily_quality"
    )
    days = sorted({row[0] for row in quality})
    lookup = {(d, line): None if v is None else round(float(v), 1) for d, line, v in quality}
    lines = sorted({row[1] for row in quality})
    yield_chart = line_chart(
        days, {f"Line {n}": [lookup.get((d, n)) for d in days] for n in lines}, "%"
    )

    drift_section = ""
    if drifts:
        station, test = drifts[0][:2]
        points = query(
            "select test_date, mean_value, peer_median from marts.mart_station_drift "
            "where station_id = %s and test_name = %s order by 1",
            [station, test],
        )
        unit, limit = query("select unit, upper_limit from ref.tests where test_name = %s", [test])[0]
        drift_section = (
            f"<section><h2>{escape(station)}: {escape(test)}, daily average</h2>"
            f'<p class="soft">In {escape(unit)}, against the other stations on the same day</p>'
            + line_chart(
                [p[0] for p in points],
                {station: [round(float(p[1]), 1) for p in points],
                 "Median of other stations": [round(float(p[2]), 1) for p in points]},
                "", float(limit),
            )
            + "</section>"
        )

    tiles = "".join(
        f'<section><p class="soft">{label}</p><p class="big">{value}</p>'
        f'<p class="soft">{note}</p></section>'
        for label, value, note in (
            ("Devices built", f"{built:,}", f"{begin:%d %b} to {end:%d %b %Y}"),
            ("First-pass yield", f"{first / (built - incomplete):.1%}" if built > incomplete else "–",
             "passed every test on the first try"),
            ("Failed after retest", f"{failed:,}", f"{passed:,} passed"),
            ("Rows rejected", f"{rejected:,}", f"of {read:,} read; none dropped silently"),
        )
    )
    todo = "".join(f"<li>{a}</li>" for a in actions) or "<li>Nothing needs attention.</li>"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<!doctype html><html lang="en"><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width"><title>TraceLine report</title>'
        f"<style>{STYLE}</style><main><h1>Production quality report</h1>"
        f'<p class="soft">Simulated data. Built by the TraceLine pipeline.</p>'
        f'<div class="tiles">{tiles}</div>'
        f"<section><h2>What to do</h2><ol>{todo}</ol></section>"
        f'<div class="two"><section><h2>First-pass yield by line</h2>'
        f'<p class="soft">Percent of devices, per day</p>{yield_chart}</section>'
        f"{drift_section}</div>"
        f'<div class="two"><section><h2>Downtime by station</h2>'
        + table(["Station", "Stops", "Minutes lost", "Availability %"], downtime, {1, 2, 3})
        + "</section><section><h2>Rejected rows by reason</h2>"
        + table(["File type", "Reason", "Rows"], rejects, {2})
        + f"</section></div></main><script>{SCRIPT}</script></html>",
        encoding="utf-8",
    )
