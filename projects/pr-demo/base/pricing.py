"""Order pricing for the shop."""


def subtotal(lines):
    """Sum of quantity x unit price over the order lines."""
    return round(sum(line["qty"] * line["price"] for line in lines), 2)


def apply_discount(amount, percent):
    """Take `percent` off `amount`. Percent is between 0 and 100."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(amount * (1 - percent / 100), 2)
