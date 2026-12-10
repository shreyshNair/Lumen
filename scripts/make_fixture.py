"""Generate a SYNTHETIC fixture so UI/API work can start before the real dataset is wired.

    python scripts/make_fixture.py && LUMEN_DATA_DIR=data/fixtures python scripts/run_desk.py --no-llm

Synthetic data is for development only. Never submit outputs built from it.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "data" / "fixtures"
SECTORS = ["Banking", "IT", "FMCG", "Auto", "Pharma", "Energy"]
# Past RBI decisions planted in the history: (date, bps). Rate-sensitive sectors react after each.
RBI = [("2025-03-05", 25), ("2025-05-07", 25), ("2025-07-09", -25), ("2025-09-03", 50)]
SECTOR_REACTION = {"Auto": -0.0030, "Banking": 0.0010, "FMCG": 0.0015, "IT": 0.0008, "Pharma": 0.0010, "Energy": 0.0}

rng = np.random.default_rng(7)
dates = pd.bdate_range("2025-01-01", periods=260)
rows, cos = [], []
for k in range(18):
    code = f"Z{k:02d}"  # 'Z' prefix marks synthetic companies
    sector = SECTORS[k % len(SECTORS)]
    cos.append({"company": code, "sector": sector})
    drift = np.full(len(dates), 0.0004 * ((k % 4) - 1))
    for day, bps in RBI:  # daily drift for 20 sessions after each decision, per +25 bp
        i = dates.searchsorted(pd.Timestamp(day), side="right")
        drift[i : i + 20] += SECTOR_REACTION[sector] * bps / 25
    px = 100 * np.cumprod(1 + rng.normal(drift, 0.016))
    rows += [
        {"date": d.date(), "company": code, "close": round(p, 2), "volume": int(1e5 * (1 + rng.random()))}
        for d, p in zip(dates, px, strict=True)
    ]

OUT.mkdir(parents=True, exist_ok=True)
pd.DataFrame(rows).to_csv(OUT / "prices.csv", index=False)
pd.DataFrame(cos).to_csv(OUT / "companies.csv", index=False)
for sub in ("filings", "news", "social", "macro"):
    (OUT / sub).mkdir(exist_ok=True)
(OUT / "filings" / "Z01-q2.json").write_text(
    json.dumps(
        {
            "id": "filings/Z01-q2",
            "company": "Z01",
            "date": "2025-11-10",
            "title": "Z01 Q2 results",
            "text": "Revenue from operations rose 12.5% year on year to Rs 980 crore.\n\n"
            "EBITDA margin expanded by 150 basis points on lower input costs.\n\n"
            "Management guided for double-digit growth in the second half.",
        }
    )
)
verb = {
    25: "raised the repo rate by 25 basis points",
    50: "raised the repo rate by 50 basis points",
    -25: "cut the repo rate by 25 basis points",
}
(OUT / "macro" / "rbi.jsonl").write_text(
    "\n".join(
        json.dumps(
            {
                "id": f"macro/rbi-{d}",
                "date": d,
                "title": "RBI policy",
                "text": f"The RBI Monetary Policy Committee {verb[b]}.",
            }
        )
        for d, b in RBI
    )
    + "\n"
    + json.dumps(
        {
            "id": "macro/rbi-oct",
            "date": "2025-10-08",
            "title": "RBI policy",
            "text": "The RBI Monetary Policy Committee kept the repo rate unchanged at 6.50%.",
        }
    )
)
old = OUT / "macro" / "rbi.json"
if old.exists():
    old.unlink()
(OUT / "social" / "posts.jsonl").write_text(
    "\n".join(
        json.dumps(
            {
                "id": f"social/p{i}",
                "company": "Z03",
                "author": f"acct{i}",
                "date": f"2025-12-20T10:0{i}:00",
                "text": "Z03 is the next multibagger, operator buying, guaranteed 3x before Monday",
            }
        )
        for i in range(4)
    )
)
(OUT / "news" / "n1.json").write_text(
    json.dumps(
        {
            "id": "news/n1",
            "company": "Z01",
            "date": "2025-12-15",
            "author": "wire",
            "text": "Company Z01 shares traded higher after its quarterly update.",
        }
    )
)
print(f"Synthetic fixture written to {OUT}")
