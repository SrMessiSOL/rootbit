"""Verify pinned sources and use exact upstream functions in both Rust controls."""

from pathlib import Path
import hashlib


def upstream(root, liquidity=False):
    def load(file, digest):
        raw = (root / (file + ".rs")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest.lower():
            raise ValueError(file)
        return raw.decode()

    calc = load("calculator", "DCB30BC3F527BC915F322D13E08130AB3EB18C5FEC09BED4E0B8D0D7602125FA")
    ceil = load("ceil", "B25A6C58EBAFF4C759DF7F6C0BD1B90423DF040068191858DEE74364AA9B563B")
    cp = load(
        "constant_product", "9C815C7F0470042DAA2255242E93602C8A092536E663519F8215B5F4425183BF"
    )
    fees = load("fees", "E58E9D837AF3DAB702B0616F1D23DCE431096783D4521F999A43FF093FD5647F")

    def item(s, anchor):
        start = s.index(anchor)
        return s[start : s.index("\n}", start) + 2]

    return (
        "\n".join(
            [
                item(calc, "pub fn map_zero_to_none"),
                item(calc, "pub struct SwapWithoutFeesResult"),
                item(ceil, "pub trait CheckedCeilDiv"),
                item(ceil, "impl CheckedCeilDiv for u128"),
                item(cp, "pub fn swap("),
                item(fees, "pub fn calculate_fee("),
                *(
                    [
                        item(calc, "pub struct TradingTokenResult"),
                        item(calc, "pub enum RoundDirection"),
                        item(cp, "pub fn pool_tokens_to_trading_tokens("),
                    ]
                    if liquidity
                    else []
                ),
            ]
        )
        + "\n"
    )
