"""
analysis.py

Loads pipeline output CSVs and generates investigation visualizations:

  Fig 1 — Bad actor composite scores (horizontal bar, color-coded by tier)
  Fig 2 — Rent stabilization decline over time (line chart, Apex highlighted)
  Fig 3 — Complaint density by ZIP (bubble chart)
  Fig 4 — Violation class breakdown by landlord (stacked bar)
  Fig 5 — Complaint resolution rate by borough (diverging bar)

Usage:
    python python/analysis.py

Outputs saved to: outputs/figures/
"""

import pathlib
import sys

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.ticker as mticker
import plotly.graph_objects as go
import plotly.express as px

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR   = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "outputs"
FIG_DIR    = OUTPUT_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Load pipeline outputs
# ---------------------------------------------------------------------------
def load_data() -> dict[str, pd.DataFrame]:
    files = {
        "scores":      "bad_actor_scores.csv",
        "dereg":       "deregulation_flags.csv",
        "zip_density": "zip_complaint_density.csv",
        "violations":  "landlord_violation_profile.csv",
        "resolution":  "complaint_resolution_by_borough.csv",
    }
    data = {}
    for key, fname in files.items():
        fpath = OUTPUT_DIR / fname
        if not fpath.exists():
            print(f"[WARN] {fname} not found — run etl_pipeline.py first")
            sys.exit(1)
        data[key] = pd.read_csv(fpath)
    return data


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------
TIER_COLORS = {
    "TIER 1 — Immediate Investigation": "#d62728",
    "TIER 2 — Enhanced Monitoring":     "#ff7f0e",
    "TIER 3 — Standard Monitoring":     "#2ca02c",
}

BOROUGH_PALETTE = {
    "Bronx":         "#e41a1c",
    "Brooklyn":      "#377eb8",
    "Manhattan":     "#4daf4a",
    "Queens":        "#984ea3",
    "Staten Island": "#ff7f00",
}


# 
# Fig 1 — Bad actor composite scores
# 
def plot_bad_actor_scores(df: pd.DataFrame) -> None:
    df = df.sort_values("composite_score", ascending=True)
    colors = [TIER_COLORS.get(t, "#aaa") for t in df["investigation_tier"]]

    fig, ax = plt.subplots(figsize=(10, 6))
    bars = ax.barh(df["owner_name"], df["composite_score"], color=colors, edgecolor="white")

    # Annotate bars with score and tier
    for bar, (_, row) in zip(bars, df.iterrows()):
        ax.text(
            bar.get_width() + 0.5,
            bar.get_y() + bar.get_height() / 2,
            f"  {row['composite_score']}  |  {row['investigation_tier'].split('—')[0].strip()}",
            va="center", fontsize=8, color="#333"
        )

    # Legend
    legend_patches = [mpatches.Patch(color=c, label=t) for t, c in TIER_COLORS.items()]
    ax.legend(handles=legend_patches, loc="lower right", fontsize=8)

    ax.set_xlabel("Composite Bad Actor Score (0–100)", fontsize=10)
    ax.set_title("Landlord Investigation Prioritization\nComposite Bad Actor Score", fontsize=12, fontweight="bold")
    ax.set_xlim(0, 115)
    ax.axvline(70, color="#d62728", linestyle="--", linewidth=0.8, alpha=0.6, label="Tier 1 threshold")
    ax.axvline(40, color="#ff7f0e", linestyle="--", linewidth=0.8, alpha=0.6, label="Tier 2 threshold")
    ax.spines[["top", "right"]].set_visible(False)

    plt.tight_layout()
    out = FIG_DIR / "fig1_bad_actor_scores.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  ✓ Saved {out.name}")


# 
# Fig 2 — Rent stabilization trends (line chart, all landlords)
#          Using raw stabilization data rebuilt from deregulation CSV
# 
def plot_stabilization_trends(data: dict) -> None:
    """
    Rebuild stabilization trends from the raw SQLite data if available,
    otherwise use the deregulation summary CSV for a simplified view.
    """
    dereg = data["dereg"].copy()

    # Melt to show 2019 vs 2024 per building
    melt = dereg[["address", "owner_name", "stabilized_units_2019", "stabilized_units_2024",
                  "pct_stabilized_change"]].copy()
    melt = melt.sort_values("pct_stabilized_change", ascending=True)

    # Try to load from the SQLite DB for full time series
    db_path = OUTPUT_DIR / "nyc_housing.db"
    if db_path.exists():
        import sqlite3
        conn = sqlite3.connect(db_path)
        rs = pd.read_sql_query(
            """
            SELECT r.bbl, p.address, p.owner_name, r.year, r.stabilized_units
            FROM raw_rent_stabilization r
            JOIN raw_properties p ON p.bbl = r.bbl
            ORDER BY r.bbl, r.year
            """,
            conn
        )
        conn.close()

        fig, ax = plt.subplots(figsize=(11, 6))

        # Highlight Apex Holdings buildings; grey out others
        for bbl, grp in rs.groupby("bbl"):
            owner = grp["owner_name"].iloc[0]
            label = grp["address"].iloc[0]
            is_apex = "Apex" in owner
            ax.plot(
                grp["year"], grp["stabilized_units"],
                marker="o",
                linewidth=2.2 if is_apex else 1.0,
                color="#d62728" if is_apex else "#cccccc",
                alpha=1.0 if is_apex else 0.5,
                label=label if is_apex else None,
                zorder=3 if is_apex else 1,
            )
            if is_apex:
                # Annotate final data point
                last = grp.iloc[-1]
                ax.annotate(
                    label,
                    xy=(last["year"], last["stabilized_units"]),
                    xytext=(8, 0), textcoords="offset points",
                    fontsize=7.5, color="#d62728", va="center"
                )

        ax.set_xlabel("Year", fontsize=10)
        ax.set_ylabel("Rent-Stabilized Units", fontsize=10)
        ax.set_title(
            "Rent-Stabilized Unit Count by Building (2019–2024)\n"
            "Apex Holdings LLC highlighted — suspected illegal deregulation",
            fontsize=11, fontweight="bold"
        )
        ax.xaxis.set_major_locator(mticker.MultipleLocator(1))
        apex_patch   = mpatches.Patch(color="#d62728", label="Apex Holdings LLC buildings")
        others_patch = mpatches.Patch(color="#cccccc", label="Other landlords")
        ax.legend(handles=[apex_patch, others_patch], fontsize=9)
        ax.spines[["top","right"]].set_visible(False)
        plt.tight_layout()

    else:
        # Fallback: simple 2019 vs 2024 bar comparison
        fig, ax = plt.subplots(figsize=(12, 5))
        x = range(len(melt))
        ax.bar([i - 0.2 for i in x], melt["stabilized_units_2019"], 0.4, label="2019", color="#4C72B0")
        ax.bar([i + 0.2 for i in x], melt["stabilized_units_2024"], 0.4, label="2024", color="#DD8452")
        ax.set_xticks(list(x))
        ax.set_xticklabels(melt["address"], rotation=45, ha="right", fontsize=8)
        ax.set_title("Stabilized Units: 2019 vs 2024 by Building", fontsize=12, fontweight="bold")
        ax.legend()
        plt.tight_layout()

    out = FIG_DIR / "fig2_stabilization_trends.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  ✓ Saved {out.name}")


# 
# Fig 3 — Complaint density by ZIP (Plotly bubble chart → saved as HTML)
# 
def plot_zip_density_interactive(df: pd.DataFrame) -> None:
    df = df.copy()
    df["borough_color"] = df["borough"].map(BOROUGH_PALETTE).fillna("#888")

    fig = px.scatter(
        df,
        x="buildings_affected",
        y="complaints_per_unit",
        size="complaint_count",
        color="borough",
        color_discrete_map=BOROUGH_PALETTE,
        hover_name="zip",
        hover_data={
            "borough": True,
            "complaint_count": True,
            "open_complaints": True,
            "complaints_per_unit": ":.2f",
            "buildings_affected": True,
        },
        text="zip",
        title="Complaint Density by ZIP Code<br><sup>Bubble size = total complaints; Y-axis = complaints per unit</sup>",
        labels={
            "buildings_affected":  "Buildings with Complaints",
            "complaints_per_unit": "Complaints per Unit",
            "borough":             "Borough",
        },
        size_max=40,
    )
    fig.update_traces(textposition="top center", textfont_size=9)
    fig.update_layout(
        plot_bgcolor="white",
        font=dict(family="Arial", size=11),
        title_font_size=14,
    )

    out = FIG_DIR / "fig3_zip_complaint_density.html"
    fig.write_html(str(out))
    print(f"  ✓ Saved {out.name}  (interactive Plotly HTML)")

    # Also save static PNG via matplotlib for README thumbnail
    fig2, ax = plt.subplots(figsize=(9, 5))
    for borough, grp in df.groupby("borough"):
        ax.scatter(
            grp["buildings_affected"],
            grp["complaints_per_unit"],
            s=grp["complaint_count"] * 20,
            label=borough,
            alpha=0.7,
            color=BOROUGH_PALETTE.get(borough, "#888"),
            edgecolors="white", linewidths=0.5
        )
        for _, row in grp.iterrows():
            ax.annotate(row["zip"], (row["buildings_affected"], row["complaints_per_unit"]),
                        fontsize=7.5, ha="center", va="bottom", color="#333")

    ax.set_xlabel("Buildings with Complaints", fontsize=10)
    ax.set_ylabel("Complaints per Unit", fontsize=10)
    ax.set_title("Complaint Density by ZIP Code", fontsize=12, fontweight="bold")
    ax.legend(title="Borough", fontsize=8)
    ax.spines[["top","right"]].set_visible(False)
    plt.tight_layout()
    out_png = FIG_DIR / "fig3_zip_complaint_density.png"
    plt.savefig(out_png, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  ✓ Saved {out_png.name}")


# 
# Fig 4 — Violation class breakdown by landlord (stacked bar)
# 
def plot_violation_breakdown(df: pd.DataFrame) -> None:
    df = df.copy().sort_values("total_violations", ascending=False)

    fig, ax = plt.subplots(figsize=(10, 5))
    x = range(len(df))
    bar_w = 0.55

    ax.bar(x, df["class_c_count"], bar_w, label="Class C (Immediately Hazardous)", color="#d62728")
    ax.bar(x, df["class_b_count"], bar_w, bottom=df["class_c_count"],
           label="Class B (Hazardous)", color="#ff7f0e")
    class_a = df["total_violations"] - df["class_c_count"] - df["class_b_count"]
    ax.bar(x, class_a, bar_w, bottom=df["class_c_count"] + df["class_b_count"],
           label="Class A (Non-Hazardous)", color="#2ca02c")

    # Open violation rate overlay
    ax2 = ax.twinx()
    ax2.plot(list(x), df["open_rate_pct"], "D--", color="#333", linewidth=1.5,
             markersize=5, label="Open violation rate (%)")
    ax2.set_ylabel("Open Violation Rate (%)", fontsize=9)
    ax2.set_ylim(0, 120)

    ax.set_xticks(list(x))
    ax.set_xticklabels(df["owner_name"], rotation=30, ha="right", fontsize=8)
    ax.set_ylabel("Violation Count", fontsize=10)
    ax.set_title("HPD Violation Class Breakdown by Landlord\nwith Open Violation Rate (%)",
                 fontsize=11, fontweight="bold")

    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, fontsize=8, loc="upper right")
    ax.spines[["top"]].set_visible(False)
    plt.tight_layout()

    out = FIG_DIR / "fig4_violation_breakdown.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  ✓ Saved {out.name}")


# 
# Fig 5 — Complaint resolution by borough (diverging bar)
# 
def plot_resolution_rates(df: pd.DataFrame) -> None:
    df = df.copy().sort_values("resolution_rate_pct", ascending=True)
    unresolved_pct = 100 - df["resolution_rate_pct"]

    fig, ax = plt.subplots(figsize=(8, 4))
    x = range(len(df))

    ax.barh(list(x), df["resolution_rate_pct"], label="Resolved", color="#2ca02c", alpha=0.85)
    ax.barh(list(x), -unresolved_pct, label="Unresolved", color="#d62728", alpha=0.85)

    ax.axvline(0, color="black", linewidth=0.8)
    ax.set_yticks(list(x))
    ax.set_yticklabels(df["borough"], fontsize=10)
    ax.set_xlabel("← Unresolved (%)     Resolved (%) →", fontsize=9)
    ax.set_title("311 Housing Complaint Resolution Rate by Borough",
                 fontsize=11, fontweight="bold")

    # Annotate resolution pct on resolved side
    for i, (_, row) in enumerate(df.iterrows()):
        ax.text(row["resolution_rate_pct"] + 1, i,
                f"{row['resolution_rate_pct']}%", va="center", fontsize=8)

    ax.legend(fontsize=9, loc="lower right")
    ax.spines[["top","right"]].set_visible(False)
    plt.tight_layout()

    out = FIG_DIR / "fig5_resolution_rates.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  ✓ Saved {out.name}")


# 
# Main
# 
def main():
    print("\n" + "=" * 55)
    print("  NYC Rental Housing — Analysis & Visualization")
    print("=" * 55)

    data = load_data()

    print("\nGenerating figures...")
    plot_bad_actor_scores(data["scores"])
    plot_stabilization_trends(data)
    plot_zip_density_interactive(data["zip_density"])
    plot_violation_breakdown(data["violations"])
    plot_resolution_rates(data["resolution"])

    print(f"\nAll figures saved to: {FIG_DIR}/")
    print("  fig1 — Bad actor composite scores      (.png)")
    print("  fig2 — Rent stabilization trends       (.png)")
    print("  fig3 — ZIP complaint density           (.html + .png)")
    print("  fig4 — Violation class breakdown       (.png)")
    print("  fig5 — Complaint resolution by borough (.png)")


if __name__ == "__main__":
    main()
