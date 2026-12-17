# Cement Allocation Optimizer

A Streamlit app for allocating incoming cement supply across six depots. It accounts for each depot’s capacity, warehouse status, prevailing product, opening stock, goods in transit (GIT), and manually entered tons owed.

## Products

The optimizer handles four products:

- Classic
- Supaset
- Supafix C0
- Supafix C1

Each depot has a default prevailing product. You can change the prevailing product between Classic and Supaset.

| Depot | Capacity (tons) | Default prevailing product |
|---|---:|---|
| Aba | 3,400 | Classic |
| Enugu | 5,000 | Supaset |
| Onitsha | 2,000 | Classic |
| Owerri | 3,500 | Classic |
| Port-Harcourt | 1,900 | Supaset |
| Uyo | 6,500 | Supaset |

## What the app does

- Lets you enter incoming supply for each product.
- Lets you enter opening stock and GIT separately for every depot and product.
- Shows each depot’s available space before incoming supply and remaining space after allocation.
- Lets you mark a depot as having a warehouse. Warehouse depots can receive more than their listed capacity.
- Lets you enter tons owed for each depot/product pair and set priorities.
- Allocates all entered incoming supply, subject to depot capacity rules.
- Provides an allocation schedule, final depot product mix, shortfall target details, and an Excel download.

## Allocation rules

### Depot capacity

For depots without a warehouse, the total of opening stock, GIT, and incoming allocation cannot exceed the depot’s listed capacity.

Available space before incoming supply is:

`Capacity − opening stock − GIT`

A warehouse removes the hard capacity limit. The app displays **No limit** for warehouse depots.

### Prevailing product mix

The app aims for each depot’s final stock to contain:

- 60% of the selected prevailing product
- 40% combined across the other three products

The mix is measured after adding opening stock, GIT, and incoming allocation. The 60/40 ratio is a target; the optimizer gets as close as it can while following supply, capacity, and shortfall rules.

### Tons owed

An owed amount raises that depot’s target for the relevant product. The same quantity is deducted equally from the targets of all other depots for that product.

The starting distribution is based on depot space remaining after opening stock and GIT. For a warehouse depot, the listed capacity is used as its distribution weight, while its capacity limit is removed.

Priority weights influence how closely the optimizer follows the adjusted depot/product targets when those targets conflict with the 60/40 mix or capacity limits.

### Supply

All incoming supply entered for each product must be allocated. If the supply cannot fit within the available capacity of depots without warehouses, the optimizer reports that no feasible schedule exists. Mark a depot as having a warehouse or adjust the supply or stock inputs.

## Run locally

Python 3.14 is recommended for the included dependencies. Open PowerShell in the app folder and run:

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 -m streamlit run app.py
```

Keep the PowerShell window open while using the app. Open the local address Streamlit prints, usually `http://localhost:8501`.

## Deploy on Streamlit Community Cloud

1. Put `app.py`, `requirements.txt`, and this `README.md` in the root of a GitHub repository.
2. Sign in to Streamlit Community Cloud with GitHub and grant it access to the repository.
3. Create an app using that repository, its branch, and `app.py` as the app file.
4. Select Python 3.14 in the deployment settings, then deploy.

Depot names, capacities, and default prevailing products are built into the app, so `Depot.csv` is not required.
