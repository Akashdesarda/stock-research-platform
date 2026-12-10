# StockDB API

## Yahoo Finance data for a security

All paths below are relative to `/api/per-security/{exchange}/{ticker}`.
The endpoints in the following table return JSON arrays of records. Statement records have a line-item
`index` and date-named columns; analyst target records include `ticker`.
Columns depend on Yahoo Finance's available data. Empty tables return `[]`,
and non-finite numeric values are represented as `null`.

| Endpoint | Query parameters | Description |
| --- | --- | --- |
| `/analyst-price-targets` | None | Analyst price targets |
| `/dividends` | `period`: `1d`, `5d`, `1mo`, `3mo`, `6mo`, `1y`, `2y`, `5y` (default), `10y`, `ytd`, or `max` | Dividend history |
| `/balance-sheet` | `period`: `quarterly` (default) or `yearly` | Balance sheet |
| `/income-statement` | `period`: `yearly` (default) or `quarterly` | Income statement |
| `/cash-flow` | None | Annual cash-flow statement |

For example, `GET /api/per-security/nse/tcs/balance-sheet?period=yearly`.
Financials and income statements use the same Yahoo Finance data, so they are
available through the income-statement endpoint.

### Market performance digest

`GET /api/per-security/{exchange}/{ticker}/market-digest` returns a compact
JSON object calculated from up to 253 stored daily closes, without returning
OHLCV rows. It provides market context, not a financial-health assessment or
investment recommendation; interpret it alongside fundamentals.

```json
{
  "stored_daily_observations": 253,
  "price_return_21_sessions_percent": 4.2,
  "price_return_252_sessions_percent": 12.5,
  "distance_from_200_session_simple_moving_average_percent": 5.1,
  "volatility_63_sessions_annualized_percent": 24.3,
  "maximum_drawdown_252_sessions_percent": -18.4,
  "current_drawdown_252_sessions_percent": -8.33
}
```

The figures above are illustrative. All metrics are percentages (`5.0` means
5%), rounded to two decimals; windows count stored daily observations, not
verified exchange sessions. With `C[t]` as the latest close:

| Metric | Definition | Required closes |
| --- | --- | --- |
| `price_return_21_sessions_percent` | `100 * (C[t] / C[t-21] - 1)` | 22 |
| `price_return_252_sessions_percent` | `100 * (C[t] / C[t-252] - 1)` | 253 |
| `distance_from_200_session_simple_moving_average_percent` | `100 * (C[t] / mean(latest 200 closes) - 1)` | 200 |
| `volatility_63_sessions_annualized_percent` | Sample standard deviation of the latest 63 simple close returns, multiplied by `sqrt(252) * 100` | 64 |
| `maximum_drawdown_252_sessions_percent` | Worst `100 * (close / running peak - 1)` within the latest 252 closes | 252 |
| `current_drawdown_252_sessions_percent` | `100 * (latest close / highest of latest 252 closes - 1)` | 252 |

Maximum drawdown is a historical peak-to-subsequent-trough decline; current
drawdown measures the latest close against the highest close in the same window.
Both use 252 closes, whereas the 252-session price change uses 253 closes.
Volatility measures variation in either direction; its annualization is a
convention, not a forecast. None of the metrics is a reliable prediction by
itself.

`stored_daily_observations` describes the retained observation window. Metrics without
enough observations are `null`; there is no shorter-window substitution.
Missing history returns HTTP 404. Null or duplicate dates, impossible future
dates, and invalid closes in the retained window return HTTP 422; invalid
closes include null, non-finite, zero, or negative values. Storage failures
remain server errors.

The digest uses the latest stored observations, which can be stale; its response
does not identify the latest observation date. Missing trading sessions are not
independently detected, and same-day data may be incomplete. Price adjustment
is unverified; corporate actions, including splits and dividends, may distort
the metrics, and price changes are not verified total returns. For further
technical analysis, use `/api/strategy/apply` on a registered dataset.

### Company information

`GET /api/per-security/{exchange}/{ticker}/info` returns the complete Yahoo
Finance information grouped into sections by default (or with `?sections=full`).
Unclassified fields are preserved in `other`, including fields added by Yahoo
in the future. Some fields appear in more than one section for context.
To reduce the information sent to an agent, repeat `sections` to select
curated nested groups, for example:

```
GET /api/per-security/nse/tcs/info?sections=profile&sections=profitability&sections=financial_strength
```

The response contains the Yahoo `symbol` when available and one object per
requested section. Available sections are:

| Section | Contents |
| --- | --- |
| `profile` | Company identity, business description, industry and employees |
| `leadership` | Officers, executive team and compensation date |
| `profitability` | Revenue, profits, margins and returns |
| `financial_strength` | Cash, debt, liquidity and cash flow |
| `growth` | Revenue and earnings growth and per-share figures |
| `valuation` | Market and enterprise value and valuation multiples |
| `dividends` | Dividend rates, yields, payout and dates |
| `market` | Prices, trading context, shares and ownership |
| `analyst_outlook` | Price targets and analyst recommendations |
| `metadata` | Quote and provider metadata |
| `other` | All fields not classified into the above sections |

Fields are included only when Yahoo provides them; a section can be empty.
Values, units and timestamps are returned as provided by Yahoo, not calculated
or normalized by this endpoint. Use the statement endpoints for historical
financial details. `full` cannot be combined with other sections.

### Tests

Live Yahoo Finance tests are excluded by default. To run them from `stockdb/`:

```bash
uv run pytest tests/tests_api/tests_routers/test_per_security.py -m integration
```