import os
import pytest

# Disable scheduler in all tests
os.environ["TESTING"] = "true"
os.environ["DRY_RUN"] = "true"
os.environ["DATABASE_URL"] = "sqlite:///./test_trading.db"
