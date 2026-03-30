import streamlit as st
import pandas as pd

from data_fetcher import fetch_all_market_data, normalize_trim_prices
from trim_service import build_trim_arbitrage_section

st.set_page_config(page_title="TGFC Beef Dashboard", layout="wide")

st.title("TGFC Beef Trim Arbitrage Dashboard")

# Fetch data
data = fetch_all_market_data()
data = normalize_trim_prices(data)

trim_data = build_trim_arbitrage_section(data)

if not trim_data:
    st.error("Missing 90s or 50s pricing.")
    st.stop()

# Top metrics
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("90s", f"${trim_data['price_90']:.2f}")
c2.metric("50s", f"${trim_data['price_50']:.2f}")
c3.metric("LPV", f"${trim_data['lean_point_value']:.4f}")
c4.metric("Lean Value", f"${trim_data['lean_value']:.2f}")
c5.metric("Fat Intercept", f"${trim_data['fat_value']:.2f}")

# Warning if fat is negative
if trim_data["fat_value"] < 0:
    st.warning("Wide 90s/50s spread causing negative implied fat value. Use as relative signal only.")

# Table
df = pd.DataFrame(trim_data["rows"])
df["trim"] = df["trim"].astype(str) + "CL"

st.subheader("Trim Arbitrage Table")
st.dataframe(df, use_container_width=True)

# Highlight strong signals
st.subheader("Key Signals")
for row in trim_data["rows"]:
    if row["spread"] is not None and abs(row["spread"]) > 0.25:
        side = "CHEAP" if row["spread"] < 0 else "RICH"
        st.write(f"{row['trim']}CL is ${abs(row['spread']):.2f} {side}")
