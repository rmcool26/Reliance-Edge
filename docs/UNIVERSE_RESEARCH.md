# V1 Stock-Options Universe Research

**Research snapshot accessed:** 1 December 2026 (NDTV Profit active-stock-options screen; the page exposes contract rows but does not provide an explicit capture timestamp for each row).

## Selected five-symbol V1 basket

The basket contains the original RELIANCE baseline plus four additional names. The source table presents individual stock-option contracts, including volume and open interest in contracts. It does not provide underlying-wide consolidated volume or a complete liquidity score. The sample values below must therefore be treated as a screening snapshot, not a definitive ranking.

| Symbol | Representative contract | Volume (contracts) | OI (contracts) | Why retained |
|---|---:|---:|---:|---|
| TMPV | 270 CE, 29 Dec 2026 | 10,329 | 5,390 | Multiple TMPV strikes were also prominent, indicating activity across more than one strike in the screen. |
| HDFCBANK | 900 CE, 29 Dec 2026 | 5,275 | 18,827 | Strong displayed volume and OI; other strikes were active too. |
| INFY | 1200 CE, 29 Dec 2026 | 4,563 | 17,765 | High displayed OI alongside active volume. |
| DIVISLAB | 12000 CE, 29 Dec 2026 | 4,592 | 6,085 | Volume/OI balance was stronger than some higher-volume but lower-OI alternatives in the displayed rows. |
| RELIANCE | 1400 CE, 29 Dec 2026 | 3,231 | 23,242 | Retained as the existing system's anchor; strongest displayed OI in this selected sample. |

## Other names considered

- **DIXON:** 14000 CE showed 8,509 volume and 2,962 OI; 13500 CE showed 5,446 volume and 2,630 OI. High activity, but the displayed OI was lower than the selected basket's representative rows.
- **ICICIBANK:** 1700 CE showed 5,374 volume and 4,725 OI. A reasonable future rotation candidate, but slightly lower displayed OI than DIVISLAB's representative row.
- **TATASTEEL:** 170 CE showed 2,976 volume and 10,594 OI. A possible alternative with stronger OI but less displayed contract volume in that row.

## Operating rule

A watchlist symbol is not automatically considered liquid at every strike or expiry. At runtime the system re-resolves the NSE equity and verifies listed stock-option contracts through Upstox. The live option selection rejects candidates with missing/crossed quotes, empty bid/ask size, excessive spread, insufficient volume/OI, absent delta or missing lot-size metadata. If none qualify, that symbol reports NO TRADE.

The list should be reviewed periodically using archived per-contract spreads, displayed size, volume, OI, premium turnover and actual paper-trade slippage. Do not rotate the list based on a single high-volume print.

## Sources

- [NDTV Profit — Most Active Stock Options](https://www.ndtvprofit.com/markets/option-chain/most-active-stock-options)
- [Upstox — Instrument Search API](https://upstox.com/developer/api-documentation/instrument-search/)
- [Upstox — Option Chain API](https://upstox.com/developer/api-documentation/get-pc-option-chain/)
- [Upstox — Rate Limits](https://upstox.com/developer/api-documentation/rate-limiting/)
