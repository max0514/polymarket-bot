"""Kalshi/Polymarket cross-venue arbitrage decision core.

The package is a functional core: every decision lives behind a pure reducer,
`arb.reducer.step`, which takes a state and an event and returns the next state
plus the actions to perform. Nothing here reads a clock, a socket, or a
database — time and connectivity arrive as events so that replaying a recorded
event log reproduces a run exactly.
"""
