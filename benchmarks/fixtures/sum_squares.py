from __future__ import annotations

import sys


def main() -> None:
    tokens = sys.stdin.read().split()
    if not tokens:
        return
    n = int(tokens[0])
    nums = [int(x) for x in tokens[1 : n + 1]]
    print(sum(nums))


if __name__ == "__main__":
    main()
