"""Pre-download and cache daily price data for all A-share stocks."""
import argparse
import time
import logging
from prepare import get_stock_list, get_daily_prices, _read_cache

logging.basicConfig(level=logging.WARNING)


def main():
    parser = argparse.ArgumentParser(description="Cache stock price data locally")
    parser.add_argument("--start", default="2018-01-01", help="Start date (default: 2018-01-01)")
    parser.add_argument("--end", default="2026-03-30", help="End date (default: 2026-03-30)")
    parser.add_argument("--limit", type=int, default=0, help="Max stocks to fetch (0 = all)")
    args = parser.parse_args()

    stocks = get_stock_list(filters={"exclude_st": True})
    codes = stocks["code"].tolist()
    if args.limit > 0:
        codes = codes[:args.limit]
    print(f"Total stocks: {len(codes)}")

    cached = 0
    to_fetch = []
    for code in codes:
        cache_key = f"{code}_{args.start}_{args.end}"
        if _read_cache("daily", cache_key) is not None:
            cached += 1
        else:
            to_fetch.append(code)

    print(f"Already cached: {cached}")
    print(f"To fetch: {len(to_fetch)}")

    success = 0
    fail = 0
    for i, code in enumerate(to_fetch):
        try:
            df = get_daily_prices(code, args.start, args.end)
            if len(df) > 0:
                success += 1
            else:
                fail += 1
        except Exception:
            fail += 1

        if (i + 1) % 50 == 0:
            print(f"Progress: {i+1}/{len(to_fetch)} | success={success} fail={fail}")
            time.sleep(1)

    print(f"\nDone! success={success} fail={fail} total_cached={cached + success}")


if __name__ == "__main__":
    main()
