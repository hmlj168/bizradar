# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jarvis-Drawf. See LICENSE for details.

import os
import logging
from pathlib import Path

# Configure basic logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

# Attempt to load .env file from ~/.hermes/.env
env_file_path = Path.home() / ".hermes" / ".env"
if env_file_path.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=str(env_file_path))
        logger.debug(f"Loaded .env from {env_file_path}")
    except ImportError:
        logger.warning("python-dotenv not installed, cannot auto-load .env file. TAVILY_API_KEY must be set in the environment.")
    except Exception as e:
        logger.error(f"Failed to load .env file {env_file_path}: {e}")

# --- Original tavily_search.py content starts here ---
from tavily import TavilyClient

def search(query: str, max_results: int = 3, **kwargs):
    """
    Search the web using Tavily API.

    Args:
        query (str): The search query.
        max_results (int): Number of results to return. Default is 3.
        **kwargs: Additional arguments passed to tavily_client.search().

    Returns:
        dict: The search results from Tavily.
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise ValueError("TAVILY_API_KEY environment variable is not set. Please configure it in ~/.hermes/.env")

    try:
        tavily_client = TavilyClient(api_key=api_key)
    except Exception as e:
        logger.error(f"Failed to initialize TavilyClient with provided API key: {e}")
        raise

    try:
        response = tavily_client.search(
            query=query,
            max_results=max_results,
            **kwargs
        )
        return response
    except Exception as e:
        logger.error(f"Tavily API call failed: {e}")
        raise


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python tavily_search.py '<query>' [max_results]")
        sys.exit(1)

    query = sys.argv[1]
    max_results = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    try:
        results = search(query, max_results)
        print(results)
    except Exception as e:
        logger.error(f"Execution failed: {e}")
        sys.exit(1)
