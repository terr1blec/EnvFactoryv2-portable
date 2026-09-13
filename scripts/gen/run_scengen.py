import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scripts.gen.run_gen import run_scengen as main


if __name__ == "__main__":
    asyncio.run(main())
