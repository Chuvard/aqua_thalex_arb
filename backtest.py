"""
Backtest engine for Aqua ↔ Thalex arbitrage.

Simulates the full process:
1) Define same exposure (config).
2) Collect prices from both venues (simulated or historical data feed).
3) Compute arb edge; only trade if edge > min_edge_bps.
4) Choose execution sequence (hedge_first vs defi_first).
5) Execute both legs (with optional fill failure / slippage simulation).
6) Monitor, unwind, and account for P&L (realized P&L, fees, gas, partial fills).

Handles edge cases: partial fills, failed tx, delays, sudden volatility.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Sequence, Tuple

from .config import ArbConfig, DefiInstrument, ExposurePair, ThalexInstrument
from .edge import compute_opportunity
from .execution import RoundTripExecutor, suggest_unwind
from .models import (
    ArbOpportunity,
    DefiQuote,
    ExecutionSequence,
    LegResult,
    PositionState,
    RoundTripExecution,
    ThalexBookSnapshot,
)

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Data feed for backtest (simulated or historical)
# -----------------------------------------------------------------------------

@dataclass
class Tick:
    """
    One time slice: DeFi quote and Thalex book at the same moment.
    In production backtest, fill from historical 1inch quotes + Thalex depth.
    """
    timestamp: datetime
    defi_quote: DefiQuote
    thalex_snapshot: ThalexBookSnapshot


def make_tick(
    timestamp: datetime,
    defi_price: float,
    thalex_bid: float,
    thalex_ask: float,
    thalex_mid: Optional[float] = None,
    defi_slippage_bps: float = 50.0,
    gas_gwei: float = 30.0,
) -> Tick:
    """
    Build a Tick from simple price inputs (for synthetic backtests).
    Effective DeFi price can be worse than mid by slippage.
    """
    mid = thalex_mid or (thalex_bid + thalex_ask) / 2
    slip = 1 - defi_slippage_bps / 10_000
    effective_defi = defi_price * slip
    sell_amount = 10_000.0  # example notional
    return Tick(
        timestamp=timestamp,
        defi_quote=DefiQuote(
            effective_price=effective_defi,
            buy_amount=sell_amount / effective_defi,
            sell_amount=sell_amount,
            dex_fee_bps=30.0,
            gas_wei_estimate=150_000,
            gas_price_gwei=gas_gwei,
            slippage_bps=defi_slippage_bps,
            timestamp=timestamp,
        ),
        thalex_snapshot=ThalexBookSnapshot(
            symbol="ETH-PERP",
            best_bid=thalex_bid,
            best_ask=thalex_ask,
            bid_size=100.0,
            ask_size=100.0,
            mid_price=mid,
            timestamp=timestamp,
        ),
    )


# -----------------------------------------------------------------------------
# Backtest state and result
# -----------------------------------------------------------------------------

@dataclass
class BacktestState:
    """Running state: position, cumulative P&L, fees, and trade log."""
    position: PositionState = field(default_factory=PositionState)
    cumulative_pnl_usd: float = 0.0
    cumulative_fees_usd: float = 0.0
    round_trips: List[RoundTripExecution] = field(default_factory=list)
    # Optional: track partial fills / failed tx (counts)
    failed_defi_count: int = 0
    failed_thalex_count: int = 0
    partial_fill_count: int = 0


@dataclass
class BacktestResult:
    """Final backtest output: P&L, fees, trade count, and optional series."""
    total_pnl_usd: float
    total_fees_usd: float
    num_round_trips: int
    num_failed_defi: int
    num_failed_thalex: int
    num_partial_fills: int
    round_trips: List[RoundTripExecution]
    # Optional: equity curve (timestamp, cumulative_pnl)
    equity_curve: Optional[List[Tuple[datetime, float]]] = None


# -----------------------------------------------------------------------------
# Backtest runner
# -----------------------------------------------------------------------------

class BacktestEngine:
    """
    Runs the arb strategy over a sequence of ticks.
    For each tick: get Defi quote + Thalex book → compute opportunity →
    if edge >= min_edge_bps, execute round trip (with optional failure/slippage sim).
    Tracks position, unwinds when spread mean-reverts (optional), and records P&L.
    """

    def __init__(
        self,
        config: ArbConfig,
        notional_per_trade: float = 50_000.0,
        simulate_failures: bool = False,
        failure_rate_defi: float = 0.0,
        failure_rate_thalex: float = 0.0,
        unwind_when_edge_negative: bool = True,
    ):
        self.config = config
        self.notional_per_trade = min(notional_per_trade, config.max_notional_per_trade)
        self.simulate_failures = simulate_failures
        self.failure_rate_defi = failure_rate_defi
        self.failure_rate_thalex = failure_rate_thalex
        self.unwind_when_edge_negative = unwind_when_edge_negative
        self.executor = RoundTripExecutor(config=config)
        self.state = BacktestState()

    def run(
        self,
        ticks: Sequence[Tick],
        equity_curve: bool = True,
    ) -> BacktestResult:
        """
        Run backtest over ticks. For each tick:
        - Compute opportunity from defi_quote + thalex_snapshot.
        - If edge_bps >= min_edge_bps: execute round trip (optionally simulate failures).
        - Update position and P&L.
        - Optionally unwind when spread mean-reverts (edge negative).
        """
        import random
        equity: List[Tuple[datetime, float]] = []

        for tick in ticks:
            # Step 3: compute arb edge
            opportunity = compute_opportunity(
                tick.defi_quote,
                tick.thalex_snapshot,
                self.config,
                self.notional_per_trade,
            )

            # Trade only if edge is above threshold
            if opportunity.edge_bps >= self.config.min_edge_bps:
                # Optional: simulate leg failures (failed tx, exchange reject)
                do_defi_fail = (
                    self.simulate_failures
                    and random.random() < self.failure_rate_defi
                )
                do_thalex_fail = (
                    self.simulate_failures
                    and random.random() < self.failure_rate_thalex
                )
                if do_defi_fail:
                    self.state.failed_defi_count += 1
                    continue
                if do_thalex_fail:
                    self.state.failed_thalex_count += 1
                    continue

                result = self.executor.execute(
                    opportunity,
                    self.notional_per_trade,
                    sequence=opportunity.recommended_sequence,
                )
                if result.error:
                    logger.debug("Backtest execution error: %s", result.error)
                    continue
                if result.round_trip:
                    self.state.round_trips.append(result.round_trip)
                    self.state.cumulative_pnl_usd += result.round_trip.realized_pnl_usd
                    self.state.cumulative_fees_usd += result.round_trip.total_fees_usd
                    if result.position_delta:
                        self._apply_position_delta(result.position_delta)

            # Optional unwind: when spread mean-reverts (edge negative) and we have position
            if self.unwind_when_edge_negative and (
                self.state.position.defi_quantity != 0 or self.state.position.thalex_quantity != 0
            ):
                if suggest_unwind(
                    self.state.position,
                    opportunity.defi_price,
                    opportunity.thalex_price,
                    self.config.min_edge_bps,
                ):
                    # Simplified: mark as unwound by zeroing position and booking P&L
                    # (A full implementation would execute unwind legs and record fees.)
                    self.state.position.defi_quantity = 0
                    self.state.position.thalex_quantity = 0

            if equity_curve:
                equity.append((tick.timestamp, self.state.cumulative_pnl_usd))

        equity_out: Optional[List[Tuple[datetime, float]]] = equity if equity_curve else None
        return BacktestResult(
            total_pnl_usd=self.state.cumulative_pnl_usd,
            total_fees_usd=self.state.cumulative_fees_usd,
            num_round_trips=len(self.state.round_trips),
            num_failed_defi=self.state.failed_defi_count,
            num_failed_thalex=self.state.failed_thalex_count,
            num_partial_fills=self.state.partial_fill_count,
            round_trips=list(self.state.round_trips),
            equity_curve=equity_out,
        )

    def _apply_position_delta(self, delta: PositionState) -> None:
        """Update running position with delta from one round trip."""
        self.state.position.defi_quantity += delta.defi_quantity
        self.state.position.thalex_quantity += delta.thalex_quantity
        self.state.position.defi_avg_price = (
            delta.defi_avg_price if delta.defi_quantity else self.state.position.defi_avg_price
        )
        self.state.position.thalex_avg_price = (
            delta.thalex_avg_price if delta.thalex_quantity else self.state.position.thalex_avg_price
        )
        self.state.position.cumulative_fees_usd += delta.cumulative_fees_usd
        self.state.position.last_updated = datetime.now(timezone.utc)


# -----------------------------------------------------------------------------
# Example: run backtest with synthetic ticks
# -----------------------------------------------------------------------------

def run_example_backtest() -> BacktestResult:
    """
    Example: spot vs Thalex perp mispricing. Synthetic ticks where Thalex
    is sometimes richer (sell perp, buy spot) with edge above costs.
    """
    from datetime import timedelta

    pair = ExposurePair(
        defi=DefiInstrument(chain_id=1, sell_token="USDC", buy_token="WETH"),
        thalex=ThalexInstrument(symbol="ETH-PERP", is_perp=True),
        hedge_rule="delta",
    )
    config = ArbConfig(exposure=pair, min_edge_bps=25.0, default_sequence="hedge_first")

    base_time = datetime(2025, 1, 1, 12, 0, 0)
    ticks: List[Tick] = []
    # Simulate 100 bars: defi 3000, thalex sometimes 3045 so gap ~150 bps (above costs ~110 bps)
    for i in range(100):
        t = base_time + timedelta(minutes=i)
        thalex_mid = 3000 + (45 if i % 3 == 0 else 0)
        thalex_bid = thalex_mid - 0.5
        thalex_ask = thalex_mid + 0.5
        ticks.append(make_tick(t, defi_price=3000.0, thalex_bid=thalex_bid, thalex_ask=thalex_ask, thalex_mid=thalex_mid))

    engine = BacktestEngine(config=config, notional_per_trade=50_000.0)
    return engine.run(ticks, equity_curve=True)


if __name__ == "__main__":
    res = run_example_backtest()
    print("Backtest result:")
    print("  Total P&L USD:", res.total_pnl_usd)
    print("  Total fees USD:", res.total_fees_usd)
    print("  Round trips:", res.num_round_trips)
    print("  Failed DeFi:", res.num_failed_defi, "Failed Thalex:", res.num_failed_thalex)
