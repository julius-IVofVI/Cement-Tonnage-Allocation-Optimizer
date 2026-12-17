from __future__ import annotations

from io import BytesIO

import pandas as pd
import streamlit as st
from ortools.sat.python import cp_model


PRODUCTS = ["Classic", "Supaset", "Supafix C0", "Supafix C1"]
PREVAILING_OPTIONS = ["Classic", "Supaset"]
DEPOTS = [
    {"Depot": "Aba", "Capacity (Tons)": 3400, "Prevailing product": "Classic"},
    {"Depot": "Enugu", "Capacity (Tons)": 5000, "Prevailing product": "Supaset"},
    {"Depot": "Onitsha", "Capacity (Tons)": 2000, "Prevailing product": "Classic"},
    {"Depot": "Owerri", "Capacity (Tons)": 3500, "Prevailing product": "Classic"},
    {"Depot": "Port-Harcourt", "Capacity (Tons)": 1900, "Prevailing product": "Supaset"},
    {"Depot": "Uyo", "Capacity (Tons)": 6500, "Prevailing product": "Supaset"},
]


def stock_totals(stock: pd.DataFrame) -> dict[str, int]:
    return {
        str(row["Depot"]): int(
            pd.to_numeric(pd.Series([row[p] for p in PRODUCTS]), errors="coerce")
            .fillna(0)
            .sum()
        )
        for _, row in stock.iterrows()
    }


def available_space_table(
    settings: pd.DataFrame,
    opening: pd.DataFrame,
    git: pd.DataFrame,
) -> pd.DataFrame:
    opening_total = stock_totals(opening)
    git_total = stock_totals(git)
    rows = []
    for _, row in settings.iterrows():
        depot = str(row["Depot"])
        cap = int(row["Capacity (Tons)"])
        is_warehouse = bool(row["Warehouse?"])
        existing = opening_total[depot] + git_total[depot]
        rows.append({
            "Depot": depot,
            "Capacity (Tons)": cap,
            "Warehouse?": is_warehouse,
            "Opening stock (T)": opening_total[depot],
            "GIT (T)": git_total[depot],
            "Stock + GIT (T)": existing,
            "Available space (T)": "No limit" if is_warehouse else cap - existing,
        })
    return pd.DataFrame(rows)


def optimize(
    settings: pd.DataFrame,
    supply: pd.DataFrame,
    owed: pd.DataFrame,
    opening: pd.DataFrame,
    git: pd.DataFrame,
):
    """Allocate all incoming supply near owed targets and the 60/40 total-stock mix."""
    model = cp_model.CpModel()
    depots = settings["Depot"].astype(str).tolist()
    capacities = dict(zip(depots, settings["Capacity (Tons)"].astype(int)))
    prevailing = dict(zip(depots, settings["Prevailing product"].astype(str)))
    warehouse = dict(zip(depots, settings["Warehouse?"].astype(bool)))
    supply_by_product = dict(zip(supply["Product"], supply["Available tons"].astype(int)))

    opening_by_depot = opening.set_index("Depot")[PRODUCTS].astype(int).to_dict(orient="index")
    git_by_depot = git.set_index("Depot")[PRODUCTS].astype(int).to_dict(orient="index")
    owed_rows = owed.set_index(["Depot", "Product"])
    existing_by_depot = {
        d: sum(opening_by_depot[d][p] + git_by_depot[d][p] for p in PRODUCTS)
        for d in depots
    }
    free_space = {
        d: capacities[d] - existing_by_depot[d]
        for d in depots
        if not warehouse[d]
    }

    already_over = {d: room for d, room in free_space.items() if room < 0}
    if already_over:
        detail = ", ".join(
            f"{d} exceeds capacity by {abs(room):,} T"
            for d, room in already_over.items()
        )
        raise ValueError(
            "Opening stock plus GIT already exceeds capacity at: "
            + detail
            + ". Mark the depot as having a warehouse or correct the stock inputs."
        )

    total_capacity = sum(capacities.values())
    # Baseline distribution follows remaining space at regular depots. A warehouse
    # has no hard space ceiling, so its listed capacity is used as its distribution weight.
    weights = {
        d: (capacities[d] if warehouse[d] else max(free_space[d], 0))
        for d in depots
    }
    if sum(weights.values()) <= 0:
        weights = capacities.copy()
    total_weight = sum(weights.values())
    n = len(depots)
    scale = total_weight * (n - 1)
    total_supply = sum(supply_by_product.values())

    x = {
        (d, p): model.NewIntVar(
            0,
            supply_by_product[p],
            f"incoming_{depots.index(d)}_{PRODUCTS.index(p)}",
        )
        for d in depots
        for p in PRODUCTS
    }

    # All incoming supply for each product must be allocated.
    for p in PRODUCTS:
        model.Add(sum(x[d, p] for d in depots) == supply_by_product[p])

    # Opening stock, GIT and incoming tons together cannot exceed capacity,
    # except at a depot marked as having a warehouse.
    for d in depots:
        if not warehouse[d]:
            model.Add(
                existing_by_depot[d] + sum(x[d, p] for p in PRODUCTS)
                <= capacities[d]
            )

    # For each product, set a baseline proportionally to usable-space weights,
    # then apply owed tons as equal transfers from all other depots.
    target_errors = []
    target_numerators = {}
    for p in PRODUCTS:
        owed_total = sum(int(owed_rows.loc[(d, p), "Tons owed"]) for d in depots)
        for d in depots:
            owed_here = int(owed_rows.loc[(d, p), "Tons owed"])
            numerator = (
                supply_by_product[p] * weights[d] * (n - 1)
                + owed_here * total_weight * (n - 1)
                - (owed_total - owed_here) * total_weight
            )
            target_numerators[d, p] = numerator
            error = model.NewIntVar(
                0,
                max(abs(numerator), abs(supply_by_product[p] * scale - numerator), 1),
                f"target_error_{depots.index(d)}_{PRODUCTS.index(p)}",
            )
            model.AddAbsEquality(error, x[d, p] * scale - numerator)
            priority = int(owed_rows.loc[(d, p), "Priority"])
            target_errors.append(5 * priority * error)

    # The 60/40 mix is measured on final depot totals: opening stock + GIT +
    # incoming supply. The selected prevailing product is 60%; all other
    # products together are 40%.
    mix_errors = []
    for d in depots:
        preferred = prevailing[d]
        other_products = [p for p in PRODUCTS if p != preferred]
        prev_total = opening_by_depot[d][preferred] + git_by_depot[d][preferred] + x[d, preferred]
        other_total = sum(
            opening_by_depot[d][p] + git_by_depot[d][p] + x[d, p]
            for p in other_products
        )
        error = model.NewIntVar(
            0, max(5 * (existing_by_depot[d] + total_supply), 1),
            f"mix_error_{depots.index(d)}",
        )
        model.AddAbsEquality(error, 2 * prev_total - 3 * other_total)
        mix_errors.append(scale * error)

    # Target error is priority weighted. The scaling keeps mix and target
    # deviations comparable when both cannot be met exactly.
    model.Minimize(sum(target_errors) + sum(mix_errors))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 30
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        finite_capacity = sum(
            free_space[d] for d in depots if not warehouse[d]
        )
        raise RuntimeError(
            f"No feasible schedule: {total_supply:,} incoming tons must be allocated, "
            f"but depots without warehouses have only {finite_capacity:,} tons "
            "of available space. Mark a depot as having a warehouse or reduce supply."
        )

    allocation_rows, mix_rows, target_rows = [], [], []
    for d in depots:
        row = {
            "Depot": d,
            "Capacity (Tons)": capacities[d],
            "Warehouse?": warehouse[d],
            "Prevailing product": prevailing[d],
        }
        for p in PRODUCTS:
            row[f"Incoming {p} (T)"] = solver.Value(x[d, p])
        incoming_total = sum(solver.Value(x[d, p]) for p in PRODUCTS)
        final_total = existing_by_depot[d] + incoming_total
        row["Opening stock total (T)"] = sum(opening_by_depot[d].values())
        row["GIT total (T)"] = sum(git_by_depot[d].values())
        row["Incoming total (T)"] = incoming_total
        row["Total tons after supply (T)"] = final_total
        row["Available space (T)"] = (
            "No limit" if warehouse[d] else capacities[d] - final_total
        )
        allocation_rows.append(row)

        preferred = prevailing[d]
        preferred_total = (
            opening_by_depot[d][preferred]
            + git_by_depot[d][preferred]
            + solver.Value(x[d, preferred])
        )
        other_total = sum(
            opening_by_depot[d][p] + git_by_depot[d][p] + solver.Value(x[d, p])
            for p in PRODUCTS if p != preferred
        )
        mix_rows.append({
            "Depot": d,
            "Prevailing product": preferred,
            "Prevailing tons (incl. stock + GIT)": preferred_total,
            "Other products combined (T)": other_total,
            "Total tons (incl. stock + GIT)": final_total,
            "Prevailing share (%)": 100 * preferred_total / final_total if final_total else 0,
            "Target share (%)": 60,
        })

        for p in PRODUCTS:
            target = target_numerators[d, p] / scale
            actual = solver.Value(x[d, p])
            target_rows.append({
                "Depot": d,
                "Product": p,
                "Tons owed": int(owed_rows.loc[(d, p), "Tons owed"]),
                "Priority": int(owed_rows.loc[(d, p), "Priority"]),
                "Opening stock (T)": opening_by_depot[d][p],
                "GIT (T)": git_by_depot[d][p],
                "Capacity/space-based baseline (T)": supply_by_product[p] * weights[d] / total_weight,
                "Adjusted incoming target (T)": target,
                "Incoming allocation (T)": actual,
                "Difference from target (T)": actual - target,
            })

    return pd.DataFrame(allocation_rows), pd.DataFrame(mix_rows), pd.DataFrame(target_rows), solver.StatusName(status)


def stock_editor(title: str, key: str):
    initial = pd.DataFrame([
        {"Depot": d["Depot"], **{p: 0 for p in PRODUCTS}}
        for d in DEPOTS
    ])
    st.subheader(title)
    return st.data_editor(
        initial,
        key=key,
        hide_index=True,
        use_container_width=True,
        column_config={
            "Depot": st.column_config.TextColumn(disabled=True),
            **{
                p: st.column_config.NumberColumn(min_value=0, step=1)
                for p in PRODUCTS
            },
        },
    )


st.set_page_config(page_title="Cement Allocation Optimizer", layout="wide")
st.title("Cement allocation optimizer")
st.caption(
    "All incoming supply is allocated. Opening stock and GIT count toward depot "
    "capacity and the final 60/40 prevailing-product target."
)

st.subheader("Depot settings")
settings_default = pd.DataFrame([{**d, "Warehouse?": False} for d in DEPOTS])
settings = st.data_editor(
    settings_default,
    key="depot_settings",
    hide_index=True,
    use_container_width=True,
    column_config={
        "Depot": st.column_config.TextColumn(disabled=True),
        "Capacity (Tons)": st.column_config.NumberColumn(disabled=True),
        "Prevailing product": st.column_config.SelectboxColumn(
            options=PREVAILING_OPTIONS,
            required=True,
        ),
        "Warehouse?": st.column_config.CheckboxColumn(
            help="When selected, this depot can receive more than its listed capacity."
        ),
    },
)

opening = stock_editor("Opening stock by depot and product (tons)", "opening_stock")
git = stock_editor("Goods in Transit (GIT) by depot and product (tons)", "git_stock")

space_table = available_space_table(settings, opening, git)
st.subheader("Space available before incoming supply")
st.dataframe(space_table, use_container_width=True, hide_index=True)

st.subheader("Incoming supply")
supply_default = pd.DataFrame({"Product": PRODUCTS, "Available tons": [0] * len(PRODUCTS)})
supply = st.data_editor(
    supply_default,
    key="product_supply",
    hide_index=True,
    use_container_width=True,
    column_config={
        "Product": st.column_config.TextColumn(disabled=True),
        "Available tons": st.column_config.NumberColumn(min_value=0, step=1),
    },
)

st.subheader("Manual tons owed by depot and product")
owed_default = pd.DataFrame([
    {"Depot": d["Depot"], "Product": p, "Tons owed": 0, "Priority": 1}
    for d in DEPOTS for p in PRODUCTS
])
owed = st.data_editor(
    owed_default,
    key="owed_tons",
    hide_index=True,
    use_container_width=True,
    column_config={
        "Depot": st.column_config.TextColumn(disabled=True),
        "Product": st.column_config.TextColumn(disabled=True),
        "Tons owed": st.column_config.NumberColumn(min_value=0, step=1),
        "Priority": st.column_config.NumberColumn(min_value=1, step=1),
    },
)

if st.button("Optimize allocation", type="primary"):
    stock_values = pd.concat([opening[PRODUCTS], git[PRODUCTS]], ignore_index=True)
    if stock_values.isna().any().any() or (stock_values < 0).any().any():
        st.error("Opening stock and GIT must be zero or more for every product.")
    elif not all(float(v).is_integer() for v in stock_values.to_numpy().flatten()):
        st.error("Opening stock and GIT must be entered as whole tons.")
    elif supply["Available tons"].isna().any() or (supply["Available tons"] < 0).any():
        st.error("Incoming supply must be zero or more for every product.")
    elif owed[["Tons owed", "Priority"]].isna().any().any():
        st.error("Enter tons owed and priority for every row.")
    elif (owed["Tons owed"] < 0).any() or (owed["Priority"] < 1).any():
        st.error("Tons owed must be zero or more, and priority must be at least 1.")
    elif not all(float(v).is_integer() for v in supply["Available tons"]):
        st.error("Incoming supply must be entered as whole tons.")
    elif not all(float(v).is_integer() for v in owed["Tons owed"].tolist() + owed["Priority"].tolist()):
        st.error("Tons owed and priority must be whole numbers.")
    else:
        try:
            allocations, mix, targets, status = optimize(settings, supply, owed, opening, git)
            st.success(f"Schedule found ({status}); all incoming supply is allocated.")
            st.subheader("Depot totals after incoming supply")
            st.dataframe(allocations, use_container_width=True, hide_index=True)
            st.subheader("Final prevailing-product mix")
            st.dataframe(mix, use_container_width=True, hide_index=True)
            st.subheader("Shortfall targets and incoming allocations")
            st.dataframe(targets, use_container_width=True, hide_index=True)

            workbook = BytesIO()
            with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
                allocations.to_excel(writer, sheet_name="Depot totals", index=False)
                mix.to_excel(writer, sheet_name="Final product mix", index=False)
                targets.to_excel(writer, sheet_name="Shortfall targets", index=False)
                supply.to_excel(writer, sheet_name="Incoming supply", index=False)
                settings.to_excel(writer, sheet_name="Depot settings", index=False)
                opening.to_excel(writer, sheet_name="Opening stock", index=False)
                git.to_excel(writer, sheet_name="GIT", index=False)

            st.download_button(
                "Download schedule (Excel)",
                workbook.getvalue(),
                "cement_allocation_schedule.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        except Exception as exc:
            st.error(str(exc))

