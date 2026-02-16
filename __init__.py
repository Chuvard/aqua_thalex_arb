"""
Aqua ↔ Thalex arbitrage: backtest, data connector, and execution.

Core idea: watch the same economic exposure priced in two places
- DeFi: 1inch / Aqua (swaps, quotes, intent fills)
- CeFi: Thalex order books / derivatives

When the spread covers all costs, trade both sides to lock in the edge.

Modules:
- config: exposure pairs, costs, execution policy
- models: DefiQuote, ThalexBookSnapshot, ArbOpportunity, LegResult, PositionState
- data_connector: DefiConnector, ThalexConnector, ArbDataConnector
- edge: compute_opportunity, total_cost_bps
- execution: RoundTripExecutor, DefiExecutor, ThalexExecutor, suggest_unwind
- backtest: BacktestEngine, Tick, BacktestResult, run_example_backtest
"""

from .config import (
    ArbConfig,
    DefiCosts,
    DefiInstrument,
    ExposurePair,
    ThalexCosts,
    ThalexInstrument,
)
from .models import (
    ArbOpportunity,
    DefiQuote,
    ExecutionSequence,
    LegResult,
    PositionState,
    RoundTripExecution,
    ThalexBookSnapshot,
)
from .data_connector import (
    ArbDataConnector,
    DefiConnector,
    ThalexConnector,
)
from .edge import compute_opportunity, total_cost_bps
from .execution import (
    DefiExecutor,
    DefiExecutionRequest,
    RoundTripExecutor,
    suggest_unwind,
    ThalexExecutor,
    ThalexExecutionRequest,
)
from .backtest import (
    BacktestEngine,
    BacktestResult,
    BacktestState,
    Tick,
    make_tick,
    run_example_backtest,
)

__all__ = [
    # config
    "ArbConfig",
    "DefiCosts",
    "DefiInstrument",
    "ExposurePair",
    "ThalexCosts",
    "ThalexInstrument",
    # models
    "ArbOpportunity",
    "DefiQuote",
    "ExecutionSequence",
    "LegResult",
    "PositionState",
    "RoundTripExecution",
    "ThalexBookSnapshot",
    # data
    "ArbDataConnector",
    "DefiConnector",
    "ThalexConnector",
    # edge
    "compute_opportunity",
    "total_cost_bps",
    # execution
    "DefiExecutor",
    "DefiExecutionRequest",
    "RoundTripExecutor",
    "suggest_unwind",
    "ThalexExecutor",
    "ThalexExecutionRequest",
    # backtest
    "BacktestEngine",
    "BacktestResult",
    "BacktestState",
    "Tick",
    "make_tick",
    "run_example_backtest",
]
