"""Native (C++) sweep mini-app and its AddressSanitizer driver.

The runner is imported lazily (``python -m distance.native.run_asan``) so that
building the native helper never happens as an import side effect.
"""

__all__ = ["build_native", "run_asan"]
