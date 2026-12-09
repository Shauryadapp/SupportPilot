import os

# Tests open a fresh event loop per test, so pooled database connections must not be
# shared between tests. Setting this here (before the app is imported) means tests
# work even if TESTING was never exported in the shell. A value already set wins.
os.environ.setdefault("TESTING", "true")
