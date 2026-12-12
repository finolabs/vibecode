"""Make checkout tests a regular package so site-packages cannot shadow it."""
import os

# A worker's test run is not itself a worker: drop the inherited role so coordinator-only entries run under test
# (docs/specs/worker-mode.md B1). Tests that need worker mode build their own environment.
os.environ.pop("FNL_RUN_ROLE", None)
