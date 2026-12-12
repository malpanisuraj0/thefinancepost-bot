def fmt_num(n: float | int | None, style: str = "indian") -> str:
    if n is None:
        return "-"
    n = float(n)
    if style == "indian":
        steps = [(1e7, "Cr"), (1e5, "L"), (1e3, "K")]
    else:
        steps = [(1e9, "B"), (1e6, "M"), (1e3, "K")]
    for div, suf in steps:
        if n >= div:
            v = n / div
            s = f"{v:.1f}" if v < 100 else f"{v:.0f}"
            return s.rstrip("0").rstrip(".") + suf
    return f"{int(n)}"
