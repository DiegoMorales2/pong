"""
Emergency script: market-sell all open positions.
Usage: python scripts/flatten_all.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def main() -> None:
    response = input("FLATTEN ALL POSITIONS? This will sell everything. Type 'yes' to confirm: ")
    if response.strip().lower() != "yes":
        print("Aborted.")
        return

    from backend.database import SessionLocal
    from backend.models import Position
    from backend.execution.dead_mans_switch import _flatten_position

    with SessionLocal() as db:
        positions = db.query(Position).filter(Position.qty > 0).all()

    if not positions:
        print("No open positions.")
        return

    print(f"Flattening {len(positions)} positions...")
    for pos in positions:
        try:
            _flatten_position(pos.ticker, pos.qty)
            print(f"  ✓ {pos.ticker}: sold {pos.qty:.4f} shares")
        except Exception as e:
            print(f"  ✗ {pos.ticker}: FAILED — {e}")

    print("Done.")


if __name__ == "__main__":
    main()
