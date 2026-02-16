# Aqua ↔ Thalex arbitrage

Backtest, data connector, and execution logic for crypto arbitrage between:

- **DeFi side**: 1inch ecosystem (swaps, quotes, intent fills). Aqua is a shared-liquidity layer so the same capital can back multiple strategies without fragmentation.
- **CeFi side**: Thalex order books / derivatives via API.

When the same economic exposure is priced differently and the gap covers all costs, you trade both sides to lock in the spread.

---

## Process (high level)

1. **Define the same exposure**  
   E.g. spot token on-chain vs derivative on Thalex that tracks it; choose hedge rule (delta-hedge, notional match).

2. **Collect live prices and costs**  
   - On-chain: executable swap (expected fill), DEX fee, gas, slippage; for intents (Fusion), factor resolver/auction fill.  
   - Thalex: best bid/ask, depth, funding/fees, placeability.

3. **Compute arb edge**  
   Edge = (Price gap) − (fees + slippage + hedge costs + latency buffer).  
   Only trade if edge &gt; 0 under conservative assumptions.

4. **Choose execution sequence**  
   - **Hedge-first**: open hedge on Thalex first, then on-chain leg (safer, Thalex is fast).  
   - **DeFi-first**: on-chain first, then Thalex (when on-chain opportunity is fleeting or intent fill is favorable).

5. **Execute both legs**  
   On-chain: swap / fill intent. Thalex: market/limit/RFQ as needed.

6. **Monitor, unwind, P&L**  
   Track realized P&L, fees, gas, funding. Close hedge when exposure is neutralized or spread mean-reverts. Handle partial fills, failed tx, delays.

---

## Layout

```
aqua_thalex_arb/
├── __init__.py       # Package exports
├── config.py         # Exposure pairs, Defi/Thalex costs, min edge, execution policy
├── models.py         # DefiQuote, ThalexBookSnapshot, ArbOpportunity, LegResult, PositionState
├── data_connector.py # DefiConnector (1inch), ThalexConnector, ArbDataConnector
├── edge.py           # Edge = gap − costs; compute_opportunity, total_cost_bps
├── execution.py      # RoundTripExecutor (hedge_first / defi_first), suggest_unwind
├── backtest.py       # BacktestEngine, Tick, BacktestResult, run_example_backtest
└── README.md
```

---

## Usage

### Backtest (synthetic data)

```python
from aqua_thalex_arb import BacktestEngine, make_tick, ArbConfig
from aqua_thalex_arb.config import DefiInstrument, ThalexInstrument, ExposurePair
from datetime import datetime, timedelta

# Same exposure: USDC→ETH on-chain vs ETH-PERP on Thalex
pair = ExposurePair(
    defi=DefiInstrument(chain_id=1, sell_token="USDC", buy_token="WETH"),
    thalex=ThalexInstrument(symbol="ETH-PERP", is_perp=True),
    hedge_rule="delta",
)
config = ArbConfig(exposure=pair, min_edge_bps=25.0, default_sequence="hedge_first")

# Build ticks (in production, use historical 1inch + Thalex data)
ticks = [
    make_tick(
        datetime.utcnow() + timedelta(minutes=i),
        defi_price=3000.0,
        thalex_bid=3009.0,
        thalex_ask=3011.0,
        thalex_mid=3010.0,
    )
    for i in range(100)
]

engine = BacktestEngine(config=config, notional_per_trade=50_000.0)
result = engine.run(ticks, equity_curve=True)
print("Total P&L USD:", result.total_pnl_usd, "Round trips:", result.num_round_trips)
```

### Live: data + edge + execution

```python
from aqua_thalex_arb import ArbDataConnector, compute_opportunity, RoundTripExecutor
from aqua_thalex_arb.config import ArbConfig, ExposurePair, DefiInstrument, ThalexInstrument

conn = ArbDataConnector()
config = ArbConfig(exposure=ExposurePair(
    defi=DefiInstrument(1, "USDC", "WETH"),
    thalex=ThalexInstrument("ETH-PERP"),
))

# Step 2: collect prices
defi_quote = conn.get_defi_quote(1, "USDC", "WETH", 10_000.0)
thalex_book = conn.get_thalex_book("ETH-PERP")
if not defi_quote or not thalex_book:
    return

# Step 3: edge
opportunity = compute_opportunity(defi_quote, thalex_book, config, 10_000.0)
if opportunity.edge_bps < config.min_edge_bps:
    return

# Step 5: execute (sequence from config or opportunity.recommended_sequence)
executor = RoundTripExecutor(config=config)
result = executor.execute(opportunity, opportunity.suggested_notional)
if result.round_trip:
    print("Realized P&L USD:", result.round_trip.realized_pnl_usd)
```

---

## Where Aqua fits

Aqua is a shared liquidity layer: the same capital can back multiple strategies (arb, market-making, inventory) without splitting across many pools. In this stack it helps:

- Allocate capital between arb, MM, and inventory dynamically.
- Reduce idle capital and fragmentation across strategies.

---

## Dependencies

- Python 3.8+
- No hard dependencies in the core modules; for live use you will add `requests` (or similar) for 1inch and Thalex API calls.
