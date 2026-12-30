from pricing import discount_rate


def amount_due(total):
    """Apply the discount returned by pricing."""
    return total * (1 - discount_rate(total) / 100)
