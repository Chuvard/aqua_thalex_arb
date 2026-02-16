"""
Shared data models for Aqua ↔ Thalex arbitrage.

Represents prices from both venues, computed arb edge, execution legs,
and P&L / position state.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


# -----------------------------------------------------------------------------
# Venue price snapshots (inputs to edge calculation)
# -----------------------------------------------------------------------------

@dataclass
class DefiQuote:
    """
    Executable outcome from on-chain / 1inch side: expected fill and costs.
    If using intent-style (Fusion), this is the expected fill from resolver/auction.
    """
    # Effective price: e.g. how much USDC per 1 ETH (or vice versa)
    effective_price: float
    # Amount we can get (in buy token units) for the given sell amount
    buy_amount: float
    sell_amount: float
    # Costs
    dex_fee_bps: float
    gas_wei_estimate: int
    gas_price_gwei: float
    slippage_bps: float
    # Timestamp when quote was fetched (for staleness checks)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # Optional: raw response id for debugging
    quote_id: Optional[str] = None


@dataclass
class ThalexBookSnapshot:
    """
    Order book / depth from Thalex API: best bid/ask, depth, placeability.
    """
    symbol: str
    best_bid: float
    best_ask: float
    bid_size: float
    ask_size: float
    # Mid or last trade if available
    mid_price: Optional[float] = None
    last_price: Optional[float] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # Funding (for perps); optional
    funding_rate_bps: Optional[float] = None


# -----------------------------------------------------------------------------
# Arb opportunity (is it worth it?)
# -----------------------------------------------------------------------------

class ExecutionSequence(Enum):
    """Which leg we execute first: hedge (Thalex) or DeFi."""
    HEDGE_FIRST = "hedge_first"
    DEFI_FIRST = "defi_first"


@dataclass
class ArbOpportunity:
    """
    Result of edge calculation: price gap minus all costs.
    Only trade when edge_bps > min_edge_bps (from config).
    """
    # Price on DeFi (e.g. effective ETH price from swap)
    defi_price: float
    # Price on Thalex (e.g. mid or execution price for derivative)
    thalex_price: float
    # Gap in same units as prices (e.g. USD per ETH)
    price_gap: float
    # Gap in basis points (relative to defi_price)
    gap_bps: float
    # Total cost estimate (bps): fees + slippage + gas (amortized) + latency buffer
    total_cost_bps: float
    # Edge = gap_bps - total_cost_bps
    edge_bps: float
    # Recommended execution sequence given current conditions
    recommended_sequence: ExecutionSequence
    # Suggested notional (USD) for this trade (capped by config)
    suggested_notional: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# -----------------------------------------------------------------------------
# Execution legs and state
# -----------------------------------------------------------------------------

@dataclass
class LegResult:
    """Result of executing one leg (DeFi or Thalex)."""
    venue: str              # "defi" or "thalex"
    success: bool
    fill_price: Optional[float] = None
    fill_size: Optional[float] = None
    fees_paid: float = 0.0
    tx_hash: Optional[str] = None   # on-chain
    order_id: Optional[str] = None  # exchange
    error_message: Optional[str] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class RoundTripExecution:
    """
    Both legs of one arb round trip: DeFi leg + Thalex leg.
    Order of legs depends on execution sequence (hedge_first vs defi_first).
    """
    opportunity: ArbOpportunity
    sequence: ExecutionSequence
    leg1: LegResult
    leg2: LegResult
    # Realized P&L after both legs (USD)
    realized_pnl_usd: float = 0.0
    total_fees_usd: float = 0.0


# -----------------------------------------------------------------------------
# Position / inventory (for unwind and P&L)
# -----------------------------------------------------------------------------

@dataclass
class PositionState:
    """
    Current exposure: what we hold on DeFi vs Thalex.
    Used to track inventory, unwind when spread mean-reverts, and compute P&L.
    """
    # On-chain: e.g. +1.5 ETH (long), in token units
    defi_quantity: float = 0.0
    defi_token: str = "ETH"
    # Thalex: e.g. -1.5 ETH (short perp), in contracts
    thalex_quantity: float = 0.0
    thalex_symbol: str = "ETH-PERP"
    # Average entry prices (for P&L on unwind)
    defi_avg_price: float = 0.0
    thalex_avg_price: float = 0.0
    # Cumulative fees (USD)
    cumulative_fees_usd: float = 0.0
    last_updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
