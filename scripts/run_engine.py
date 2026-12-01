from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from app.engine import MultiSymbolEngine

if __name__ == "__main__":
    desk = MultiSymbolEngine()
    try:
        desk.run_forever()
    except KeyboardInterrupt:
        print("\nStopping RELIANCE Edge multi-stock engine...")
    finally:
        desk.shutdown()
