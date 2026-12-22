"""Procurement dashboard. Run: streamlit run dashboard/app.py

Builds its own data on first start, so it can be hosted straight from the repository.
"""

import logging
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
# A host installs requirements.txt but not this project, so point Python (and the pipeline it starts) at the code.
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "src"), os.getenv("PYTHONPATH")]))
os.environ.setdefault("PROCURE_ROOT", str(ROOT))

from procure import state  # noqa: E402
from procure.agent.graph import DailyLimitReached, ProcurementAgent  # noqa: E402
from procure.bootstrap import ensure_built  # noqa: E402
from procure.config import AGENT_MODEL  # noqa: E402
from procure.db import query  # noqa: E402
from procure.ml import predict  # noqa: E402
from procure.ml.features import load_lines  # noqa: E402

BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"

st.set_page_config(page_title="Procurement performance", layout="wide")


@st.cache_resource(show_spinner="Preparing the data. The first start takes about a minute.")
def build(version: str) -> None:
    ensure_built()


VERSION = state.everything()
build(VERSION)


@st.cache_data(max_entries=20)
def load_version(sql: str, version: str) -> pd.DataFrame:
    return query(sql)


def load(sql: str) -> pd.DataFrame:
    """Cached per data version, so new data shows up without a restart."""
    return load_version(sql, VERSION)


@st.cache_data(max_entries=2)
def past_lines(version: str) -> pd.DataFrame:
    return load_lines()


@st.cache_resource
def agent() -> ProcurementAgent:
    return ProcurementAgent()


def talk(step) -> None:
    """Run one agent step and keep the reply. Visitors see a short message if it fails; the log has the details."""
    try:
        with st.spinner("Working on it"):
            st.session_state["reply"] = step()
    except DailyLimitReached as err:
        st.session_state.pop("reply", None)
        st.warning(str(err))
    except Exception:
        logging.getLogger("procure.dashboard").exception("agent failed")
        st.session_state.pop("reply", None)
        st.error("The question could not be answered. The server log has the details.")


def usd(v: float) -> str:
    if abs(v) >= 1e9:
        return f"${v / 1e9:,.2f}B"
    return f"${v / 1e6:,.1f}M" if abs(v) >= 1e6 else f"${v / 1e3:,.0f}K"


def style(fig: go.Figure, height: int = 320, **layout) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=0, r=48, t=8, b=0),
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(color=INK, size=13),
        bargap=0.35,
        barcornerradius=4,
        legend=dict(orientation="h", y=1.12, x=0),
        **layout,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, tickfont_color=MUTED, automargin=True)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont_color=MUTED, automargin=True)
    return fig


def bars(names, values, labels, hover, height=320, color=BLUE) -> go.Figure:
    """Horizontal bars, largest on top, value printed at the end of each."""
    fig = go.Figure(
        go.Bar(
            y=[str(n) if len(str(n)) <= 34 else str(n)[:32] + "…" for n in names],
            x=values,
            text=labels,
            orientation="h",
            marker_color=color,
            textposition="outside",
            textfont_color=INK,
            cliponaxis=False,
            customdata=hover,
            hovertemplate="%{customdata}<extra></extra>",
        )
    )
    style(fig, height)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(visible=False)
    return fig


def show(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False})


def table(frame: pd.DataFrame) -> None:
    formats = {
        "Spend": "${:,.0f}",
        "Above benchmark": "${:,.0f}",
        "Value": "${:,.0f}",
        "Late rate": "{:.1%}",
        "Risk": "{:.0%}",
        "Median lead days": "{:.0f}",
        "Scheduled": "{:%d %b %Y}",
        "Lines": "{:,}",
    }
    st.dataframe(
        frame.style.format({k: v for k, v in formats.items() if k in frame}, na_rep="-"),
        hide_index=True,
        width="stretch",
    )


def order_form() -> None:
    """Enter an order that is not in the data and score it."""
    st.subheader("Score a new order")
    st.caption(
        "A demonstration. The model learned from data that ends in 2015, so dates are limited to the last period "
        "it was trained for. Do not use it for real orders."
    )
    history = past_lines(VERSION)
    first_day, last_day = predict.allowed_dates()
    a, b, c = st.columns(3)
    via = a.selectbox("Order fulfillment", [predict.DIRECT, predict.FROM_RDC], key="order_via")
    direct = via == predict.DIRECT
    pool = history[history["fulfill_via"] == via]

    def choose(column, label: str, field: str, usual: pd.DataFrame, known: pd.DataFrame = pool) -> str:
        """Known values in alphabetical order, starting on the usual one."""
        common = usual[field].mode()[0]
        options = sorted(set(known[field].dropna()) - {"Not recorded"})
        return column.selectbox(label, options, index=options.index(common) if common in options else 0)

    supplier = choose(b, "Supplier", "supplier_parent", pool)
    theirs = pool[pool["supplier_parent"] == supplier]
    country = choose(c, "Country", "country", theirs)
    product = choose(a, "Product", "product_group", theirs, known=theirs)  # only what this supplier has sold
    mode = choose(b, "Shipment mode", "shipment_mode", theirs)
    due = c.date_input("Scheduled delivery", first_day, min_value=first_day, max_value=last_day)
    value = a.number_input("Order value (USD)", min_value=1, value=100_000, step=10_000)
    packs = b.number_input("Packs", min_value=1, value=10_000, step=1_000)
    lead, term = None, None
    if direct:
        lead = c.number_input(
            "Days from purchase order to delivery",
            min_value=30,
            value=90,
            step=10,
            help="At least 30, because the prediction is made 30 days before delivery.",
        )
        term = choose(a, "Delivery terms", "inco_term", theirs)

    order = predict.Order(via, supplier, country, product, mode, term, due, lead, float(value), int(packs))
    if st.button("Score this order", type="primary"):
        st.session_state["scored"] = (order, predict.predict(order, history))
    scored_order, result = st.session_state.get("scored", (None, None))
    if scored_order != order:  # nothing scored yet, or the form changed since
        return

    k = st.columns(3)
    k[0].metric("Chance of arriving late", f"{result.risk:.0%}")
    k[1].metric("Risk band", result.band, help="High is the riskiest 10% of the latest quarter, Medium the next 20%.")
    k[2].metric("Riskier than", f"{result.riskier_than:.0%} of lines", help="Compared with the latest scored quarter.")
    main = result.reasons[result.reasons["effect"].abs() >= 0.005].head(4)
    st.write("**What moved the score**, compared with other orders fulfilled the same way in the past year")
    if main.empty:
        st.write("Nothing stands out. This looks like a typical order.")
    for row in main.itertuples():
        points = abs(row.effect) * 100
        st.write(f"- {row.reason}: {'raises' if row.effect > 0 else 'lowers'} the risk by {points:.0f} points")
    st.caption(
        f"Based on {result.supplier_lines:,} past lines from this supplier and {result.country_lines:,} to this "
        "country. Reasons show what the model responded to, not proven causes."
    )


lines = load("""select f.*, d.supplier_parent, d.is_internal, i.item_description, i.product_group
                from marts.fct_shipment_lines f join marts.dim_supplier d using (supplier_key)
                join marts.dim_item i using (item_key)""")
lines["year"] = pd.to_datetime(lines["scheduled_date"]).dt.year
for col in ("line_value_usd", "above_benchmark_usd"):
    lines[col] = lines[col].astype(float)

st.title("Procurement performance")
first, last = int(lines["year"].min()), int(lines["year"].max())
st.caption(f"USAID supply chain shipments, {first} to {last}. Real public data.")

c1, c2, c3 = st.columns([2, 1, 1])
years = c1.slider("Scheduled delivery year", first, last, (first, last))
groups = c2.multiselect("Product group", sorted(lines["product_group"].unique()), placeholder="All")
channel = c3.selectbox(
    "Fulfillment",
    ["All", "Direct Drop", "From RDC"],
    help="Direct Drop goes from supplier to client. RDC is a regional distribution center.",
)

view = lines[lines["year"].between(*years)]
if groups:
    view = view[view["product_group"].isin(groups)]
if channel != "All":
    view = view[view["fulfill_via"] == channel]
if view.empty:
    st.info("No shipments match these filters.")
    st.stop()

overview, suppliers, prices, delivery, ask, quality = st.tabs(
    ["Overview", "Suppliers", "Prices", "Delivery risk", "Ask", "Data quality"]
)

with overview:
    known = view[view["freight_usd"].notna()]
    k = st.columns(4)
    k[0].metric("Spend", usd(view["line_value_usd"].sum()))
    k[1].metric("Delivered late", f"{view['is_late'].mean():.1%}")
    k[2].metric(
        "Freight as share of spend",
        f"{known['freight_usd'].sum() / known['line_value_usd'].sum():.1%}" if len(known) else "Not known",
        help="Only lines with a known freight cost.",
    )
    k[3].metric(
        "Paid above benchmark price",
        usd(view.loc[view["price_vs_benchmark_pct"] > 0.02, "above_benchmark_usd"].sum()),
        help="Lines more than 2% above the median for the same item, brand and channel over the prior year.",
    )

    month = view.assign(month=pd.to_datetime(view["scheduled_date"]).dt.to_period("Q").dt.start_time)
    trend = (
        month.groupby("month")
        .agg(spend=("line_value_usd", "sum"), late=("is_late", "mean"), n=("line_id", "size"))
        .reset_index()
    )
    trend["label"] = "Q" + trend["month"].dt.quarter.astype(str) + " " + trend["month"].dt.year.astype(str)
    rated = trend[trend["n"] >= 30]
    left, right = st.columns(2)
    with left:
        st.subheader("Spend by quarter")
        fig = go.Figure(
            go.Bar(
                x=trend["month"],
                y=trend["spend"],
                marker_color=BLUE,
                customdata=trend["label"] + "<br>" + trend["spend"].map(usd),
                hovertemplate="%{customdata}<extra></extra>",
            )
        )
        fig.update_yaxes(tickprefix="$", tickformat="~s")
        show(style(fig))
    with right:
        st.subheader("Share delivered late by quarter")
        fig = go.Figure(
            go.Scatter(
                x=rated["month"],
                y=rated["late"],
                mode="lines",
                line=dict(color=BLUE, width=2),
                customdata=rated["label"]
                + "<br>"
                + rated["late"].map("{:.1%}".format)
                + " of "
                + rated["n"].astype(str)
                + " lines",
                hovertemplate="%{customdata}<extra></extra>",
            )
        )
        fig.update_yaxes(tickformat=".0%", rangemode="tozero")
        show(style(fig, hovermode="x"))
    if years[1] == 2015:
        st.caption(
            "The source tails off after September 2015, so the last quarter is incomplete. "
            "The late rate leaves out quarters with fewer than 30 lines."
        )

    left, right = st.columns(2)
    with left:
        st.subheader("Late rate by fulfillment and transport")
        mode = (
            view.groupby(["fulfill_via", "shipment_mode"])
            .agg(late=("is_late", "mean"), n=("line_id", "size"))
            .reset_index()
        )
        mode = mode[mode["n"] >= 30].sort_values("late", ascending=False).head(8)
        show(
            bars(
                mode["fulfill_via"] + ", " + mode["shipment_mode"],
                mode["late"],
                mode["late"].map("{:.1%}".format),
                mode["n"].map("{:,} lines".format),
            )
        )
    with right:
        st.subheader("Late rate by country")
        ctry = view.groupby("country").agg(late=("is_late", "mean"), n=("line_id", "size")).reset_index()
        ctry = ctry[ctry["n"] >= 50].sort_values("late", ascending=False).head(8)
        show(bars(ctry["country"], ctry["late"], ctry["late"].map("{:.1%}".format), ctry["n"].map("{:,} lines".format)))
        st.caption("Countries with 50 or more lines.")

with suppliers:
    direct = view[~view["is_internal"]]
    if direct.empty:
        st.info("Distribution center lines name no outside supplier. Change the fulfillment filter to see suppliers.")
    else:
        s = (
            direct.groupby("supplier_parent")
            .agg(
                Lines=("line_id", "size"),
                Spend=("line_value_usd", "sum"),
                Late=("is_late", "mean"),
                Lead=("planned_lead_days", "median"),
                Above=("above_benchmark_usd", "sum"),
            )
            .reset_index()
        )
        s = s.sort_values("Spend", ascending=False)
        left, right = st.columns(2)
        with left:
            st.subheader("Largest suppliers by spend")
            top = s.head(8)
            show(
                bars(
                    top["supplier_parent"],
                    top["Spend"],
                    top["Spend"].map(usd),
                    top["supplier_parent"] + "<br>" + top["Spend"].map(usd),
                )
            )
        with right:
            st.subheader("Highest late rates")
            late = s[s["Lines"] >= 30].sort_values("Late", ascending=False).head(8)
            show(
                bars(
                    late["supplier_parent"],
                    late["Late"],
                    late["Late"].map("{:.1%}".format),
                    late["supplier_parent"] + "<br>" + late["Lines"].map("{:,} lines".format),
                )
            )
            st.caption("Suppliers with 30 or more lines.")
        table(
            s.rename(
                columns={
                    "supplier_parent": "Supplier",
                    "Late": "Late rate",
                    "Lead": "Median lead days",
                    "Above": "Above benchmark",
                }
            )
        )

with prices:
    high = view[view["price_vs_benchmark_pct"] > 0.02]
    if high.empty:
        st.info("No lines were priced above benchmark for these filters.")
    else:
        kind = high.groupby("price_gap_type")["above_benchmark_usd"].sum().sort_values(ascending=False)
        st.subheader("Amount paid above benchmark, by type of gap")
        show(bars(kind.index, kind, kind.map(usd), kind.map(usd), height=190))
        st.caption(
            "A usual country price needs a contract negotiation. A price above what the country usually pays "
            "is a buying decision to look into. These are upper bounds, not confirmed savings."
        )
        item = (
            high.groupby(["item_description", "brand", "price_gap_type"])
            .agg(Lines=("line_id", "size"), Spend=("line_value_usd", "sum"), Above=("above_benchmark_usd", "sum"))
            .reset_index()
            .sort_values("Above", ascending=False)
        )
        table(
            item.rename(
                columns={
                    "item_description": "Item",
                    "brand": "Brand",
                    "Above": "Above benchmark",
                    "price_gap_type": "Type of gap",
                }
            )
        )

with delivery:
    metrics = load("select * from ml.late_risk_metrics").set_index("approach")
    model, rule = metrics.loc["Model"], metrics.loc["Supplier late rate only"]
    st.subheader("How often were the riskiest 10% of lines late?")
    k = st.columns(3)
    k[0].metric("Model's review list", f"{model['precision_top10']:.0%} late")
    k[1].metric("Ranking by supplier late rate", f"{rule['precision_top10']:.0%} late")
    k[2].metric("All lines", f"{model['late_rate']:.0%} late")
    st.caption(
        "January 2014 to September 2015. The model is retrained each quarter and scored on lines it had not "
        "seen. Its lead over the simple ranking is within the margin of error, so treat it as promising, "
        "not proven."
    )
    scored = load("""select r.quarter, r.risk_band, r.late_risk, f.line_id, d.supplier_parent, f.country,
                     f.scheduled_date, f.line_value_usd, f.is_late
                     from ml.late_risk_scores r join marts.fct_shipment_lines f using (line_id)
                     join marts.dim_supplier d using (supplier_key)""")
    scored["quarter"] = pd.to_datetime(scored["quarter"])
    options = sorted(scored["quarter"].unique(), reverse=True)
    pick = st.selectbox("Quarter", options, format_func=lambda q: f"Q{pd.Timestamp(q).quarter} {pd.Timestamp(q).year}")
    chosen = scored[(scored["quarter"] == pick) & (scored["risk_band"] == "High")].sort_values(
        "late_risk", ascending=False
    )
    chosen = chosen.assign(
        line_value_usd=chosen["line_value_usd"].astype(float), scheduled_date=pd.to_datetime(chosen["scheduled_date"])
    )
    table(
        chosen[
            ["line_id", "supplier_parent", "country", "scheduled_date", "line_value_usd", "late_risk", "is_late"]
        ].rename(
            columns={
                "line_id": "Line",
                "supplier_parent": "Supplier",
                "country": "Country",
                "scheduled_date": "Scheduled",
                "line_value_usd": "Value",
                "late_risk": "Risk",
                "is_late": "Was late",
            }
        )
    )

    order_form()

    st.subheader("Spend forecast")
    forecast = load("select * from ml.spend_forecast order by month_start")
    past = load(
        "select month_start, spend_usd from marts.mart_monthly_spend "
        "where is_complete and month_start >= date '2013-01-01' order by 1"
    )
    fig = go.Figure()
    fig.add_scatter(
        x=past["month_start"],
        y=past["spend_usd"],
        name="Actual",
        line=dict(color=BLUE, width=2),
        hovertemplate="%{x|%b %Y}<br>%{y:$.3s}<extra>Actual</extra>",
    )
    fig.add_scatter(
        x=forecast["month_start"],
        y=forecast["forecast_usd"],
        name="Forecast with 80% range",
        mode="markers",
        marker=dict(color=ORANGE, size=9),
        error_y=dict(
            type="data",
            symmetric=False,
            color=ORANGE,
            thickness=1.5,
            array=forecast["high_usd"] - forecast["forecast_usd"],
            arrayminus=forecast["forecast_usd"] - forecast["low_usd"],
        ),
        hovertemplate="%{x|%b %Y}<br>%{y:$.3s}<extra>Forecast</extra>",
    )
    fig.update_yaxes(tickprefix="$", tickformat="~s", rangemode="tozero")
    show(style(fig))
    st.caption("The forecast repeats the same month last year. More complex methods were tested and did not beat it.")
    st.caption("The filters above do not apply to this tab.")

with ask:
    st.subheader("Ask about the data")
    if AGENT_MODEL:
        st.caption(f"Answers come from a language model ({AGENT_MODEL}) reading this data. Check important figures.")
    else:
        st.caption("Offline mode answers a fixed set of questions. Set AGENT_MODEL to use a language model.")
    examples = [
        "Which suppliers deliver late?",
        "Where are we paying above benchmark?",
        "Schedule a performance meeting with Aurobindo Pharma",
    ]
    for col, text in zip(st.columns(3), examples, strict=True):
        if col.button(text, width="stretch"):
            talk(lambda question=text: agent().ask(question))
    with st.form("question", clear_on_submit=True):
        text = st.text_input("Your question")
        if st.form_submit_button("Ask") and text.strip():
            talk(lambda: agent().ask(text.strip()))
    if reply := st.session_state.get("reply"):
        if pending := reply["needs_approval"]:
            st.warning(f"Record a {pending['action'].replace('_', ' ')} with {pending['supplier']}?")
            yes, no, _ = st.columns([1, 1, 6])
            for col, label, ok in ((yes, "Approve", True), (no, "Decline", False)):
                if col.button(label):
                    talk(lambda ok=ok: agent().decide(reply["thread_id"], ok, "dashboard user"))
                    if "reply" in st.session_state:
                        st.rerun()
        else:
            st.text(reply["answer"], width="stretch")
        with st.expander("How this was answered"):
            for step in reply["steps"]:
                st.write(step["tool"])
                st.code(step["args"].get("sql") or str(step["args"]), language="sql")

with quality:
    st.subheader("Known gaps in the source")
    dq = load("select * from marts.mart_data_quality order by affected_pct desc")
    show(
        bars(
            dq["check_name"],
            dq["affected_pct"],
            dq["affected_pct"].map("{:.1%}".format),
            dq["lines_affected"].map("{:,}".format) + " of " + dq["lines_in_scope"].map("{:,} lines".format),
            height=360,
        )
    )
    st.caption(
        "Total spend and freight are checked against the source file on every run. The filters above do not "
        "apply to this tab."
    )
