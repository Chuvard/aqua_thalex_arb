"""
Arb edge calculation: is it worth it?

Step 3: Edge = (Price gap) − (all fees + expected slippage + hedge costs + latency risk buffer).
Only trade if edge stays positive under conservative assumptions.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from .config import ArbConfig, DefiCosts, ThalexCosts
from .models import (
    ArbOpportunity,
    DefiQuote,
    ExecutionSequence,
    ThalexBookSnapshot,
)


def wei_to_eth(wei: int) -> float:
    """Convert wei to ETH (1e18)."""
    return wei / 1e18


def gas_cost_usd(
    gas_wei: int,
    gas_price_gwei: float,
    eth_price_usd: float,
) -> float:
    """Gas cost in USD: gas_units * gas_price_gwei * 1e9 wei/gwei * eth_price."""
    eth_cost = gas_wei * gas_price_gwei * 1e-9
    return eth_cost * eth_price_usd


def total_cost_bps(
    config: ArbConfig,
    defi_quote: Optional[DefiQuote],
    thalex_snapshot: ThalexBookSnapshot,
    notional_usd: float,
    defi_price: float,
) -> float:
    """
    Total cost in basis points: DEX fee + gas (amortized over notional) +
    slippage + Thalex fees + spread buffer + latency risk buffer.
    """
    cfg = config
    dc, tc = cfg.defi_costs, cfg.thalex_costs

    # DeFi costs in bps
    defi_fee_bps = dc.dex_fee_bps + dc.slippage_bps
    if dc.gas_wei_estimate and dc.gas_price_gwei and notional_usd > 0 and defi_price > 0:
        gas_usd = gas_cost_usd(dc.gas_wei_estimate, dc.gas_price_gwei, defi_price)
        defi_fee_bps += (gas_usd / notional_usd) * 10_000
    if defi_quote and getattr(cfg.exposure.defi, "use_intent_fill", False):
        defi_fee_bps += dc.intent_fill_buffer_bps

    # Thalex costs in bps (assume taker for speed)
    thalex_fee_bps = tc.taker_fee_bps + tc.spread_buffer_bps

    return defi_fee_bps + thalex_fee_bps + cfg.latency_risk_bps


def compute_opportunity(
    defi_quote: DefiQuote,
    thalex_snapshot: ThalexBookSnapshot,
    config: ArbConfig,
    notional_usd: float,
    recommended_sequence: Optional[ExecutionSequence] = None,
) -> ArbOpportunity:
    """
    Compute arb edge from DeFi quote and Thalex book.
    Price gap = Thalex mid (or execution price) minus DeFi effective price
    (or vice versa depending on direction). We trade when Thalex is richer
    (sell derivative, buy spot) or when DeFi is richer (buy derivative, sell spot).
    """
    defi_price = defi_quote.effective_price
    thalex_mid = thalex_snapshot.mid_price or (
        (thalex_snapshot.best_bid + thalex_snapshot.best_ask) / 2
    )
    # Gap: positive when Thalex > DeFi (we sell Thalex, buy DeFi)
    price_gap = thalex_mid - defi_price
    gap_bps = (price_gap / defi_price) * 10_000 if defi_price else 0.0

    total_cost_bps_val = total_cost_bps(
        config, defi_quote, thalex_snapshot, notional_usd, defi_price
    )
    edge_bps = gap_bps - total_cost_bps_val

    # Choose execution sequence: hedge_first is safer when Thalex fill is more reliable
    if recommended_sequence is None:
        recommended_sequence = ExecutionSequence(config.default_sequence)

    suggested_notional = min(notional_usd, config.max_notional_per_trade)

    return ArbOpportunity(
        defi_price=defi_price,
        thalex_price=thalex_mid,
        price_gap=price_gap,
        gap_bps=gap_bps,
        total_cost_bps=total_cost_bps_val,
        edge_bps=edge_bps,
        recommended_sequence=recommended_sequence,
        suggested_notional=suggested_notional,
        timestamp=datetime.now(timezone.utc),
    )
