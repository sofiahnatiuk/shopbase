"""Payment gateways: test doubles of real providers, chosen through ``factory.get_gateway()``.

ShopBase never talks to a real payment provider and never sees card data (CLAUDE.md section 3).
"""
