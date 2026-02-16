"""
Configuration for Aqua ↔ Thalex arbitrage.

Defines venues, instrument mappings (same economic exposure on both sides),
cost assumptions, and execution preferences.
"""

from dataclasses import dataclass, field
from typing import Optional


# -----------------------------------------------------------------------------
# Venue / instrument identifiers
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class DefiInstrument:
    """
    On-chain / 1inch / Aqua side: what we swap or fill.
    E.g. USDC → ETH on a given chain, or an intent that gets filled via Fusion.
    """
    chain_id: int           # e.g. 1 (Ethereum), 137 (Polygon)
    sell_token: str         # e.g. "USDC", contract address
    buy_token: str          # e.g. "WETH"
    # Optional: intent / Fusion style (resolver, auction) vs plain DEX swap
    use_intent_fill: bool = False


@dataclass(frozen=True)
class ThalexInstrument:
    """
    CeFi / Thalex side: derivative that tracks the same exposure.
    E.g. ETH perp, ETH future, or a synthetic that implies ETH/USDC ratio.
    """
    symbol: str             # e.g. "ETH-PERP", "ETH-25Q1"
    is_perp: bool = True   # perp vs dated future/option
    quote_ccy: str = "USD"  # settlement / quote currency


@dataclass
class ExposurePair:
    """
    The "same exposure" we want to arb: one leg on DeFi, one on Thalex.
    Hedge rule: e.g. delta-hedge (1 unit spot ≈ 1 unit derivative),
    or notional match (same USD value on both sides).
    """
    defi: DefiInstrument
    thalex: ThalexInstrument
    # How we size the hedge: "delta" = 1:1 units, "notional" = match USD value
    hedge_rule: str = "delta"


# -----------------------------------------------------------------------------
# Cost and risk parameters (used in edge calculation and backtest)
# -----------------------------------------------------------------------------

@dataclass
class DefiCosts:
    """All costs on the on-chain / 1inch side."""
    dex_fee_bps: float = 30.0        # basis points, e.g. 0.30%
    gas_wei_estimate: int = 150_000  # gas units for swap
    gas_price_gwei: float = 30.0     # conservative gas price
    # Slippage / price impact: we use a buffer (e.g. bps)
    slippage_bps: float = 50.0
    # If using intent/Fusion: extra buffer for auction fill variance
    intent_fill_buffer_bps: float = 20.0


@dataclass
class ThalexCosts:
    """Costs on Thalex: fees, funding (for perps), spread."""
    maker_fee_bps: float = 0.0
    taker_fee_bps: float = 5.0
    funding_rate_8h_bps: float = 0.0  # approximate; can be updated from API
    spread_buffer_bps: float = 10.0   # assume we pay a bit of spread


@dataclass
class ArbConfig:
    """
    Full config for one arb strategy: exposure pair + costs + execution policy.
    """
    exposure: ExposurePair
    defi_costs: DefiCosts = field(default_factory=DefiCosts)
    thalex_costs: ThalexCosts = field(default_factory=ThalexCosts)
    # Minimum edge (in bps) to consider trade
    min_edge_bps: float = 20.0
    # Latency / execution risk buffer (bps)
    latency_risk_bps: float = 15.0
    # Default execution sequence: "hedge_first" (Thalex then DeFi) or "defi_first"
    default_sequence: str = "hedge_first"
    # Max notional per trade (USD) for risk limits
    max_notional_per_trade: float = 100_000.0
