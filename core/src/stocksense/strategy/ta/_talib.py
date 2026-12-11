"""Optional TA-Lib import helper.

Provides a lazy stub so that ``stocksense.strategy`` can be imported
(e.g. for catalog discovery) without the native TA-Lib library installed.
Actual indicator calls will raise a helpful ImportError if TA-Lib is missing.
"""

from __future__ import annotations

try:
    import talib  # type: ignore[import-not-found]
except ImportError as _e:  # pragma: no cover - exercised when TA-Lib not installed
    from types import ModuleType

    class _TalibStub(ModuleType):
        """Stub that raises on attribute access when TA-Lib is not installed."""

        def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
            raise ImportError(
                "talib is not installed. Technical indicators require TA-Lib. "
                "Install with `pip install TA-Lib` or `uv add install TA-Lib. "
                "See https://ta-lib.org/ for installation instructions."
            ) from _e

    talib = _TalibStub("talib")  # type: ignore[assignment]
    _TALIB_AVAILABLE = False
    _TALIB_ERROR = _e
else:
    _TALIB_AVAILABLE = True
    _TALIB_ERROR = None

__all__ = ["_TALIB_AVAILABLE", "_TALIB_ERROR", "talib"]
