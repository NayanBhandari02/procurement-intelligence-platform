"""Exploratory data analysis: a report on the cleaned shipment lines, in build/eda/report.html.

Each table is also saved as a CSV. Late rates by group use only lines scheduled before TEST_START, so nothing seen
here can leak the test period into a modelling decision.
"""

import html
import logging

import pandas as pd
import plotly.graph_objects as go

from .config import EDA_DIR, TEST_START
from .db import query

log = logging.getLogger(__name__)
BLUE, INK, MUTED, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"
GROUPS = ["fulfill_via", "shipment_mode", "product_group", "inco_term", "country", "supplier_parent"]
MIN_LINES = 50  # smaller groups give unreliable rates


def load() -> pd.DataFrame:
    frame = query("""
        select f.*, d.supplier_parent, i.product_group
        from marts.fct_shipment_lines f
        join marts.dim_supplier d using (supplier_key)
        join marts.dim_item i using (item_key)
        order by line_id""")
    frame["scheduled_date"] = pd.to_datetime(frame["scheduled_date"])
    return frame


def column_profile(frame: pd.DataFrame) -> pd.DataFrame:
    """Type, gaps and spread of every column. A maximum far above p99 points to an outlier."""
    rows = []
    for name in frame:
        col = frame[name]
        row = {"column": name, "type": str(col.dtype), "missing": col.isna().mean(), "distinct": col.nunique()}
        if pd.api.types.is_numeric_dtype(col) and not pd.api.types.is_bool_dtype(col):
            row |= {"min": col.min(), "median": col.median(), "p99": col.quantile(0.99), "max": col.max()}
        rows.append(row)
    return pd.DataFrame(rows)


def by_year(frame: pd.DataFrame) -> pd.DataFrame:
    year = frame["scheduled_date"].dt.year.rename("year")
    return (
        frame.assign(line_value_usd=frame["line_value_usd"].astype(float))
        .groupby(year)
        .agg(lines=("line_id", "size"), spend_usd=("line_value_usd", "sum"))
        .reset_index()
    )


def late_rate_by_group(frame: pd.DataFrame) -> pd.DataFrame:
    early = frame[frame["scheduled_date"] < TEST_START]
    parts = []
    for name in GROUPS:
        rates = early.groupby(early[name].fillna("Not applicable"))["is_late"].agg(lines="size", late_rate="mean")
        parts.append(rates.rename_axis("value").reset_index().assign(group=name))
    out = pd.concat(parts)[["group", "value", "lines", "late_rate"]]
    out = out[out["lines"] >= MIN_LINES]
    return out.sort_values(["group", "late_rate"], ascending=[True, False], ignore_index=True)


def _bars(names, values, labels, horizontal: bool) -> str:
    x, y = (values, names) if horizontal else (names, values)
    fig = go.Figure(
        go.Bar(
            x=x,
            y=y,
            orientation="h" if horizontal else "v",
            text=labels,
            textposition="outside",
            cliponaxis=False,
            marker_color=BLUE,
            customdata=labels,
            hovertemplate="%{y}: %{customdata}<extra></extra>" if horizontal else "%{x}: %{customdata}<extra></extra>",
        )
    )
    fig.update_layout(
        height=90 + 32 * len(names) if horizontal else 320,
        margin=dict(l=0, r=60, t=24, b=0),
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(color=INK, size=13),
        bargap=0.35,
        barcornerradius=4,
    )
    value_axis, name_axis = (fig.update_xaxes, fig.update_yaxes) if horizontal else (fig.update_yaxes, fig.update_xaxes)
    value_axis(visible=False)
    name_axis(type="category", gridcolor=GRID, showgrid=False, tickfont_color=MUTED, automargin=True)
    if horizontal:
        fig.update_yaxes(autorange="reversed")
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False})


def _table(frame: pd.DataFrame) -> str:
    percent = {c: "{:.1%}".format for c in ("missing", "late_rate") if c in frame}
    return frame.to_html(index=False, border=0, na_rep="", formatters=percent, float_format="{:,.2f}".format)


def report(profile: pd.DataFrame, years: pd.DataFrame, late: pd.DataFrame) -> str:
    from plotly.offline import get_plotlyjs

    gaps = profile[profile["missing"] > 0].sort_values("missing", ascending=False)
    first, last = years["year"].min(), years["year"].max()
    body = [
        "<h1>Exploratory data analysis</h1>",
        f"<p>{years['lines'].sum():,} shipment lines, {len(profile)} columns, scheduled {first} to {last}.</p>",
        "<h2>Spend by scheduled year</h2>",
        _bars(years["year"], years["spend_usd"], (years["spend_usd"] / 1e6).map("${:,.0f}M".format), False),
        "<h2>Shipment lines by scheduled year</h2>",
        _bars(years["year"], years["lines"], years["lines"].map("{:,}".format), False),
        "<h2>Missing values</h2>",
        _bars(gaps["column"], gaps["missing"], gaps["missing"].map("{:.1%}".format), True),
        f"<h2>Late rate by group</h2><p>Lines scheduled before {TEST_START} only, to keep the test period unseen. "
        f"Groups with {MIN_LINES} or more lines, highest 8 shown. The full list is in the table.</p>",
    ]
    for name in GROUPS:
        top = late[late["group"] == name].head(8)
        body.append(f"<h3>{html.escape(name)}</h3>")
        body.append(_bars(top["value"], top["late_rate"], top["late_rate"].map("{:.1%}".format), True))
    body += [f"<h2>Every column</h2><div class='wide'>{_table(profile)}</div>"]
    body += [f"<details><summary>Late rate table</summary>{_table(late)}</details>"]
    body += [f"<details><summary>Year table</summary>{_table(years)}</details>"]
    css = (
        f"body{{font:15px/1.5 system-ui,sans-serif;color:{INK};background:white;max-width:960px;margin:32px auto;"
        f"padding:0 16px}}table{{border-collapse:collapse;font-size:13px}}th,td{{padding:4px 10px;text-align:right;"
        f"border-bottom:1px solid {GRID}}}th:first-child,td:first-child{{text-align:left}}.wide{{overflow-x:auto}}"
    )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Exploratory data analysis</title>"
        f"<style>{css}</style><script>{get_plotlyjs()}</script></head><body>{''.join(body)}</body></html>"
    )


def run() -> None:
    frame = load()
    tables = {
        "column_profile": column_profile(frame),
        "by_year": by_year(frame),
        "late_rate_by_group": late_rate_by_group(frame),
    }
    EDA_DIR.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(EDA_DIR / f"{name}.csv", index=False)
    (EDA_DIR / "report.html").write_text(report(*tables.values()), encoding="utf-8")
    log.info("report written to %s", EDA_DIR / "report.html")
