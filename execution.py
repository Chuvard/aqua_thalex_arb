"""
Execution mechanism for Aqua ↔ Thalex arbitrage.

Two main approaches (step 4 in the process):
- Hedge-first (safer): open hedge on Thalex first (fast, low failure rate),
  then do on-chain leg.
- DeFi-first: execute on-chain then hedge on Thalex when on-chain opportunity
  is fleeting or intent fill is favorable.

Execution sequence choice depends on which leg has more execution uncertainty
(on-chain confirmations, MEV, failed tx vs exchange fill risk).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from .config import ArbConfig
from .models import (
    ArbOpportunity,
    ExecutionSequence,
    LegResult,
    PositionState,
    RoundTripExecution,
)

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Execution interfaces (implement these with real APIs in production)
# -----------------------------------------------------------------------------

@dataclass
class DefiExecutionRequest:
    """What we want to do on-chain: swap sell_token -> buy_token."""
    sell_token: str
    buy_token: str
    sell_amount: float
    min_buy_amount: float  # slippage protection
    chain_id: int


@dataclass
class ThalexExecutionRequest:
    """What we want to do on Thalex: e.g. sell (short) derivative."""
    symbol: str
    side: str  # "sell" or "buy"
    quantity: float
    order_type: str = "market"  # or "limit", "rfq"
    limit_price: Optional[float] = None


class DefiExecutor:
    """
    Executes the on-chain leg: swap / fill intent / interact with strategy capital.
    Aqua allows the same capital to back multiple strategies without fragmentation.
    """

    def execute(self, request: DefiExecutionRequest) -> LegResult:
        """
        Submit swap (or intent) and return fill result.
        In production: call 1inch Swap API or send signed tx / intent.
        """
        # Placeholder: simulate success/failure; replace with real execution
        logger.info("Defi execute: %s -> %s amount %s", request.sell_token, request.buy_token, request.sell_amount)
        return LegResult(
            venue="defi",
            success=True,
            fill_price=request.sell_amount / (request.sell_amount / (request.min_buy_amount or 1)),
            fill_size=request.min_buy_amount,
            fees_paid=0.0,
            tx_hash="0x_simulated",
        )


class ThalexExecutor:
    """
    Places orders on Thalex: market/limit/RFQ depending on instrument and liquidity.
    """

    def execute(self, request: ThalexExecutionRequest) -> LegResult:
        """
        Place order on Thalex and return fill result.
        In production: call Thalex order API (REST or WebSocket).
        """
        logger.info("Thalex execute: %s %s qty %s", request.side, request.symbol, request.quantity)
        mid = (request.limit_price or 0.0) or 3000.0  # placeholder
        return LegResult(
            venue="thalex",
            success=True,
            fill_price=mid,
            fill_size=request.quantity,
            fees_paid=0.0,
            order_id="simulated_order_id",
        )


# -----------------------------------------------------------------------------
# Round-trip executor (both legs, sequence choice)
# -----------------------------------------------------------------------------

@dataclass
class ExecutionResult:
    """Outcome of attempting a full round trip."""
    round_trip: Optional[RoundTripExecution] = None
    position_delta: Optional[PositionState] = None
    error: Optional[str] = None


class RoundTripExecutor:
    """
    Executes both legs in the chosen sequence (hedge_first or defi_first).
    Step 5: Execute both legs — on-chain leg + Thalex leg.
    """

    def __init__(
        self,
        config: ArbConfig,
        defi_executor: Optional[DefiExecutor] = None,
        thalex_executor: Optional[ThalexExecutor] = None,
    ):
        self.config = config
        self.defi_executor = defi_executor or DefiExecutor()
        self.thalex_executor = thalex_executor or ThalexExecutor()
        self.exposure = config.exposure

    def execute(
        self,
        opportunity: ArbOpportunity,
        notional_usd: float,
        sequence: Optional[ExecutionSequence] = None,
    ) -> ExecutionResult:
        """
        Execute both legs. Sequence defaults to config.default_sequence.
        - hedge_first: Thalex (hedge) first, then DeFi (spot).
        - defi_first: DeFi first, then Thalex hedge.
        """
        sequence = sequence or ExecutionSequence(self.config.default_sequence)
        # Cap notional
        notional_usd = min(notional_usd, self.config.max_notional_per_trade)

        # Size in units: delta-hedge = same units; notional = match USD value
        if self.config.exposure.hedge_rule == "delta":
            # 1 unit spot = 1 unit derivative
            size_units = notional_usd / opportunity.defi_price
        else:
            size_units = notional_usd / opportunity.defi_price

        defi_req = DefiExecutionRequest(
            sell_token=self.exposure.defi.sell_token,
            buy_token=self.exposure.defi.buy_token,
            sell_amount=notional_usd if self.exposure.defi.sell_token.upper() in ("USDC", "USDT") else size_units,
            min_buy_amount=size_units * (1 - self.config.defi_costs.slippage_bps / 10_000),
            chain_id=self.exposure.defi.chain_id,
        )
        thalex_side = "sell" if opportunity.thalex_price > opportunity.defi_price else "buy"
        thalex_req = ThalexExecutionRequest(
            symbol=self.exposure.thalex.symbol,
            side=thalex_side,
            quantity=size_units,
            order_type="market",
            limit_price=opportunity.thalex_price,
        )

        if sequence == ExecutionSequence.HEDGE_FIRST:
            leg1 = self.thalex_executor.execute(thalex_req)
            if not leg1.success:
                return ExecutionResult(error=f"Thalex leg failed: {leg1.error_message}")
            leg2 = self.defi_executor.execute(defi_req)
            if not leg2.success:
                # Hedge is open; need to unwind or retry DeFi — real system would handle this
                return ExecutionResult(error=f"DeFi leg failed after hedge: {leg2.error_message}")
        else:
            leg1 = self.defi_executor.execute(defi_req)
            if not leg1.success:
                return ExecutionResult(error=f"DeFi leg failed: {leg1.error_message}")
            leg2 = self.thalex_executor.execute(thalex_req)
            if not leg2.success:
                return ExecutionResult(error=f"Thalex leg failed after DeFi: {leg2.error_message}")

        # Build round trip and compute realized P&L
        round_trip = RoundTripExecution(
            opportunity=opportunity,
            sequence=sequence,
            leg1=leg1,
            leg2=leg2,
            realized_pnl_usd=self._compute_pnl(opportunity, leg1, leg2, size_units),
            total_fees_usd=(leg1.fees_paid or 0) + (leg2.fees_paid or 0),
        )
        position_delta = self._position_delta(round_trip, size_units)
        return ExecutionResult(round_trip=round_trip, position_delta=position_delta)

    def _compute_pnl(
        self,
        opportunity: ArbOpportunity,
        leg1: LegResult,
        leg2: LegResult,
        size_units: float,
    ) -> float:
        """Realized P&L from both legs (simplified: spread captured minus fees)."""
        # Simplified: edge in bps applied to notional
        notional = size_units * opportunity.defi_price
        pnl_bps = opportunity.edge_bps
        return notional * (pnl_bps / 10_000) - (leg1.fees_paid or 0) - (leg2.fees_paid or 0)

    def _position_delta(self, round_trip: RoundTripExecution, size_units: float) -> PositionState:
        """Delta to add to current position state after this round trip."""
        # Long spot on DeFi, short on Thalex (or opposite depending on direction)
        defi_qty = size_units if round_trip.leg2.venue == "defi" else 0.0
        thalex_qty = -size_units if round_trip.leg1.venue == "thalex" and round_trip.leg1.fill_size else 0.0
        if round_trip.leg2.venue == "defi" and round_trip.leg1.venue == "thalex":
            thalex_qty = -size_units
            defi_qty = size_units
        return PositionState(
            defi_quantity=defi_qty,
            defi_token=self.exposure.defi.buy_token,
            thalex_quantity=thalex_qty,
            thalex_symbol=self.exposure.thalex.symbol,
            defi_avg_price=round_trip.leg2.fill_price or 0,
            thalex_avg_price=round_trip.leg1.fill_price or 0,
            cumulative_fees_usd=round_trip.total_fees_usd,
        )


# -----------------------------------------------------------------------------
# Unwind: close hedge when spread mean-reverts or exposure is neutralized
# -----------------------------------------------------------------------------

def suggest_unwind(
    position: PositionState,
    current_defi_price: float,
    current_thalex_price: float,
    min_edge_bps: float,
) -> bool:
    """
    Suggest whether to unwind: e.g. when spread has mean-reverted (edge gone or negative)
    or when we want to realize P&L. Step 6: close hedge when on-chain exposure
    is neutralized or when spread mean-reverts.
    """
    if position.defi_quantity == 0 and position.thalex_quantity == 0:
        return False
    # Simple rule: unwind when current spread (thalex - defi) is below threshold
    spread_bps = (current_thalex_price - current_defi_price) / current_defi_price * 10_000
    return abs(spread_bps) < min_edge_bps
