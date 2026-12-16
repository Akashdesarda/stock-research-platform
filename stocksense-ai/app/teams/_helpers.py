from agno.run import RunContext
from app.skills.tools.strategy import EXCHANGE_KEY, TICKER_KEY


def seed_company_context(run_context: RunContext) -> None:
    """Copy exchange and ticker from run dependencies into team session state.

    Members receive a copy of this state when the leader delegates, so the
    parent must establish company identity before any member runs.
    Existing session values win over empty follow-up dependencies.
    """
    if run_context.session_state is None:
        run_context.session_state = {}
    session_state = run_context.session_state
    dependencies = run_context.dependencies or {}

    exchange = dependencies.get("exchange") or session_state.get(EXCHANGE_KEY)
    ticker = dependencies.get("ticker") or session_state.get(TICKER_KEY)
    if exchange:
        session_state[EXCHANGE_KEY] = str(exchange).lower()
    if ticker:
        session_state[TICKER_KEY] = str(ticker).lower()
