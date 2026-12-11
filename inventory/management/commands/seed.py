import random

from django.core.management.base import BaseCommand

from inventory.models import (
    Location, Partner, ProcessStage, Product, StockLevel, StockMovement, User, Variant,
)
from inventory.services import move_stock

COLOURS = ["Black", "White", "Navy", "Grey", "Olive"]
CATEGORIES = ["T-Shirts", "Hoodies", "Jeans", "Jackets", "Shirts"]
STYLES = ["Basic", "Classic", "Relaxed", "Slim"]


def make_user(username, role, **extra):
    user, created = User.objects.get_or_create(username=username, defaults={"role": role, **extra})
    if created:
        user.set_password("password123")
        user.save()
    return user


class Command(BaseCommand):
    help = "Populate the database with sample data"

    def handle(self, *args, **options):
        warehouse, _ = Location.objects.get_or_create(name="Warehouse")
        shop, _ = Location.objects.get_or_create(name="Shop")

        admin = make_user("admin", User.Role.ADMIN, is_staff=True, is_superuser=True)
        warehouse_user = make_user("warehouse_staff", User.Role.WAREHOUSE)
        make_user("shop_staff", User.Role.SHOP)

        variant_count = 0
        for i in range(1, 11):
            category = random.choice(CATEGORIES)
            product, _ = Product.objects.get_or_create(
                identifier=f"P{i:03}",
                defaults={
                    "name": f"{random.choice(STYLES)} {category[:-1]}",
                    "category": category,
                    "standard_wholesale_price": round(random.uniform(8, 35), 2),
                },
            )

            for colour in random.sample(COLOURS, k=4):
                variant, _ = Variant.objects.get_or_create(
                    product=product, colour=colour,
                    defaults={"sku": f"{product.identifier}-{colour[:3].upper()}"},
                )
                variant_count += 1

                if not StockLevel.objects.filter(variant=variant).exists():
                    qty = random.randint(20, 100)
                    move_stock(variant, qty, None, warehouse, StockMovement.Type.RECEIPT, admin)

                    transfer_qty = random.randint(5, min(20, qty))
                    move_stock(variant, transfer_qty, warehouse, shop,
                               StockMovement.Type.TRANSFER, warehouse_user)

        for order, name in enumerate(["Cutting", "Assembly", "Dyeing", "Ironing"], start=1):
            ProcessStage.objects.get_or_create(name=name, defaults={"default_order": order})
        for name in ["Sample Assembly Workshop", "Sample Dye Works", "Sample Pressing Co"]:
            Partner.objects.get_or_create(name=name)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded 2 locations, 10 products, {variant_count} variants, 3 users, "
            "4 stages and 3 partners."
        ))