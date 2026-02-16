"""
Data connector: live prices and costs from both venues.

- DeFi / 1inch side: executable swap outcome (expected fill) and all costs
  (DEX fee, gas, slippage). Intent-style (Fusion) fills come via resolver/auction.
- Thalex side: best bid/ask, depth, funding/fees via API.

Used by both live execution and backtest (backtest can use historical or
simulated quotes).
"""

from __future__ import annotations

import logging
from typing import Optional

from .config import DefiInstrument, ThalexInstrument
from .models import DefiQuote, ThalexBookSnapshot

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# DeFi / 1inch / Aqua connector
# -----------------------------------------------------------------------------

class DefiConnector:
    """
    Fetches executable swap outcome and costs from on-chain / 1inch ecosystem.
    Aqua is a shared-liquidity layer; strategies run on the same capital.
    In production you would call 1inch API (or Fusion for intent-style) and
    optionally Aqua-specific endpoints for strategy capital.
    """

    def __init__(
        self,
        api_base: str = "https://api.1inch.io",
        api_key: Optional[str] = None,
        request_timeout: float = 5.0,
    ):
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.timeout = request_timeout

    def get_quote(
        self,
        instrument: DefiInstrument,
        sell_amount_wei: Optional[int] = None,
        sell_amount_human: Optional[float] = None,
        buy_amount_wei: Optional[int] = None,
        buy_amount_human: Optional[float] = None,
    ) -> Optional[DefiQuote]:
        """
        Get an executable swap quote: expected fill and costs.
        Specify either sell amount or buy amount (other is derived).
        Amounts: wei for raw units, human for token decimals.

        Returns DefiQuote with effective price, buy/sell amounts, DEX fee,
        gas estimate, and slippage. If using intent (Fusion), the fill is
        from resolver/auction so we add intent_fill_buffer in config.
        """
        # Placeholder: in production, call 1inch Quote or Swap API
        # Example: GET /v5.0/{chain_id}/quote?src={sell_token}&dst={buy_token}&amount={amount}
        try:
            # Simulated response for structure; replace with real HTTP call
            effective_price = self._fetch_effective_price_impl(instrument)
            if effective_price is None:
                return None
            sell_amount = sell_amount_human or 1000.0  # example: 1000 USDC
            buy_amount = sell_amount / effective_price
            return DefiQuote(
                effective_price=effective_price,
                buy_amount=buy_amount,
                sell_amount=sell_amount,
                dex_fee_bps=30.0,
                gas_wei_estimate=150_000,
                gas_price_gwei=30.0,
                slippage_bps=50.0,
            )
        except Exception as e:
            logger.warning("Defi get_quote failed: %s", e)
            return None

    def _fetch_effective_price_impl(self, instrument: DefiInstrument) -> Optional[float]:
        """
        Internal: call 1inch (or Aqua) API and return effective price.
        Override or replace with real HTTP in production.
        """
        # Placeholder: return None to indicate "no quote"; backtest can inject prices
        return None


# -----------------------------------------------------------------------------
# Thalex connector
# -----------------------------------------------------------------------------

class ThalexConnector:
    """
    Reads Thalex order book: best bid/ask, depth, funding (if perp),
    and placeability via API.
    """

    def __init__(
        self,
        api_base: str = "https://api.thalex.com",
        api_key: Optional[str] = None,
        request_timeout: float = 5.0,
    ):
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.timeout = request_timeout

    def get_order_book(
        self,
        instrument: ThalexInstrument,
        depth: int = 5,
    ) -> Optional[ThalexBookSnapshot]:
        """
        Fetch best bid/ask, depth, and optional funding rate for the symbol.
        Used to compute Thalex implied price and spread for edge calculation.
        """
        try:
            # Placeholder: in production, call Thalex REST/WS
            # e.g. GET /v1/orderbook?symbol=ETH-PERP&depth=5
            snapshot = self._fetch_order_book_impl(instrument, depth)
            return snapshot
        except Exception as e:
            logger.warning("Thalex get_order_book failed: %s", e)
            return None

    def _fetch_order_book_impl(
        self,
        instrument: ThalexInstrument,
        depth: int,
    ) -> Optional[ThalexBookSnapshot]:
        """
        Internal: call Thalex API and return book snapshot.
        Override or replace with real HTTP in production.
        """
        # Placeholder: return None; backtest will inject historical/simulated data
        return None


# -----------------------------------------------------------------------------
# Unified connector (both venues)
# -----------------------------------------------------------------------------

class ArbDataConnector:
    """
    Single entry point: collect live prices and costs from both venues
    for a given exposure pair. Used in step 2 of the process:
    "Collect live prices + costs from both venues".
    """

    def __init__(
        self,
        defi: Optional[DefiConnector] = None,
        thalex: Optional[ThalexConnector] = None,
    ):
        self.defi = defi or DefiConnector()
        self.thalex = thalex or ThalexConnector()

    def get_defi_quote(
        self,
        chain_id: int,
        sell_token: str,
        buy_token: str,
        sell_amount_human: float,
        use_intent_fill: bool = False,
    ) -> Optional[DefiQuote]:
        """Get executable swap quote from DeFi side."""
        inst = DefiInstrument(
            chain_id=chain_id,
            sell_token=sell_token,
            buy_token=buy_token,
            use_intent_fill=use_intent_fill,
        )
        return self.defi.get_quote(inst, sell_amount_human=sell_amount_human)

    def get_thalex_book(self, symbol: str, depth: int = 5) -> Optional[ThalexBookSnapshot]:
        """Get order book snapshot from Thalex."""
        inst = ThalexInstrument(symbol=symbol)
        return self.thalex.get_order_book(inst, depth=depth)
