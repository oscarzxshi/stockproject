"""The sidebar menu: one place that says what each page is for and who sees it."""
from .services import PRODUCTION_ROLES

# (label, url name, icon, short hint, url names that count as "on this page", roles or None for all)
MENU = [
    ("Overview", [
        ("Dashboard", "index", "speedometer2", "Today at a glance",
         {"index"}, None),
    ]),
    ("Sell", [
        ("Sales", "sales", "receipt", "Orders for delivery or pickup",
         {"sales", "sale_detail"}, None),
        ("New sale", "sale_new", "plus-circle", "Start an order for a customer",
         {"sale_new"}, None),
    ]),
    ("Stock", [
        ("Stock levels", "stock", "boxes", "What is where right now",
         {"stock"}, None),
        ("Products", "products", "tag", "Items, colours and prices",
         {"products", "product_detail", "add_product"}, None),
        ("Receive", "receive", "box-arrow-in-down", "Book in a delivery",
         {"receive"}, None),
        ("Transfers", "transfers", "arrow-left-right", "Move stock between locations",
         {"transfers", "transfer_new", "transfer_detail"}, None),
        ("Adjust", "adjustment", "sliders", "Correct counts, damage, losses",
         {"adjustment"}, None),
    ]),
    ("Make", [
        ("Production", "production", "scissors", "Batches at your partners",
         {"production", "production_new", "production_wip", "production_detail"},
         PRODUCTION_ROLES),
    ]),
    ("Records", [
        ("History", "history", "clock-history", "Every stock movement",
         {"history"}, None),
    ]),
]


def menu_for(role, current):
    """Sections the role may see, each item marked active when `current` is one of its pages."""
    sections = []
    for title, items in MENU:
        shown = [
            {"label": label, "url_name": url_name, "icon": icon, "hint": hint,
             "active": current in pages}
            for label, url_name, icon, hint, pages, roles in items
            if roles is None or role in roles
        ]
        if shown:
            sections.append({"title": title, "items": shown})
    return sections
