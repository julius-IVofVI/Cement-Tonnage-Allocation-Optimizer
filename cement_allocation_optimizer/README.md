# Cement allocation optimizer

Run in PowerShell from this folder:

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 -m streamlit run app.py
```

The app hardwires six depots, capacities, and default prevailing products. Prevailing product can be changed between Classic and Supaset. The four schedulable products are Classic, Supaset, Supafix C0, and Supafix C1.

Enter opening stock and Goods in Transit (GIT) for each depot and product. Those tons count toward final depot totals, consume capacity at non-warehouse depots, and count toward the 60/40 mix. Incoming supply is entered separately and all of it must be allocated. The app shows available space before incoming supply and final space after incoming supply. Warehouse depots show “No limit” for available space and have no hard depot-capacity ceiling.

Each depot aims for 60% prevailing product and 40% combined across the other products, measured on opening stock + GIT + incoming allocation. The ratio is a soft target. Manual owed tons adjust incoming product targets: add an owed amount to that depot and deduct it equally from all other depots. Priorities weight how closely the adjusted targets are followed when they conflict with the mix target or capacity.

For baseline shortfall distribution, regular depots are weighted by remaining space after opening stock and GIT. A depot with a warehouse is weighted by its listed capacity, while its hard capacity ceiling is removed.

