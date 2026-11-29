"""Export frozen research scores and replay inputs from the prior research bundle."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

source, destination = map(Path, sys.argv[1:])
holdings = pd.read_csv(source / "holdings.csv", dtype={"code": str})
holdings = holdings.loc[holdings.book == "model"]
months = pd.read_csv(source / "monthly.csv")
tape = pd.read_csv(source / "raw/tape.csv.gz", dtype={"Code": str})
volume = tape.pivot(index="Date", columns="Code", values="Volume")
amount = tape.pivot(index="Date", columns="Code", values="Amount")
names = holdings.drop_duplicates("code").sort_values("code")
codes = names.code.tolist()
data = {"securities": names[["code", "name"]].values.tolist(), "months": []}
for month in months.itertuples(index=False):
    rows = holdings[holdings.entry == month.entry].set_index("code").loc[codes]
    impact = .003 * np.sqrt(1e9 / amount.loc[:month.signal, codes].tail(20).mean().clip(lower=1e7))
    data["months"].append({"date": month.entry, "end": month.exit,
        "score": [score if valid and volume.at[month.signal, code] > 0 else None
                  for code, score, valid in zip(codes, rows.alpha, rows.valid)],
        "returns": rows.price_return.round(12).tolist(), "impact": impact.round(12).tolist(),
        "canTrade": "".join("1" if flag else "0" for flag in volume.loc[month.entry, codes] > 0),
        "canClose": "".join("1" if flag else "0" for flag in volume.loc[month.exit, codes] > 0)})
destination.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
