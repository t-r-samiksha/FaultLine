"""The tests never call a real model, whatever is in .env. tests/live_llm.py is run by hand for that."""
import os

os.environ["LLM_ENABLED"] = "false"
