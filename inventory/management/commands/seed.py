import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from inventory.models import (
    Customer, Location, Partner, ProcessStage, Product, SaleOrder, SaleOrderEvent,
    SaleOrderLine, StockLevel, StockMovement, User, Variant,
)
from inventory.services import advance_sale_order, move_stock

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

        order_count = self.seed_sales(warehouse, admin, warehouse_user)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded 2 locations, 10 products, {variant_count} variants, 3 users, "
            f"4 stages, 3 partners and {order_count} sample sales."
        ))

    def seed_sales(self, warehouse, admin, warehouse_user):
        """A few weeks of sample sales so the dashboard charts have something to show."""
        if SaleOrder.objects.exists():
            return 0

        customers = [Customer.objects.get_or_create(
            name=name, defaults={"phone": "07000 000000", "address": f"{i} Sample Street"})[0]
            for i, name in enumerate(["Northside Outfitters", "Corner Boutique", "Harbour Workwear"], 1)]
        variants = list(Variant.objects.filter(stock_level__location=warehouse).distinct())
        now = timezone.now()
        made = 0

        for _ in range(24):
            method = random.choice(["DELIVERY", "PICKUP"])
            age = timedelta(days=random.randint(0, 55), hours=random.randint(0, 8))
            order = SaleOrder.objects.create(
                customer=random.choice(customers), method=method, from_location=warehouse,
                delivery_address="1 Sample Street" if method == "DELIVERY" else "",
                created_by=admin)
            SaleOrderEvent.objects.create(order=order, status="PENDING", user=admin)
            for variant in random.sample(variants, k=random.randint(1, 3)):
                SaleOrderLine.objects.create(order=order, variant=variant, quantity=random.randint(1, 4))

            # most orders finish; some stay open so "open orders" has data
            path = {"DELIVERY": ["PICKED", "DISPATCHED", "DELIVERED"], "PICKUP": ["PICKED", "COLLECTED"]}[method]
            path = path[:random.choice([0, 1, len(path) - 1, len(path), len(path)])]
            try:
                for status in path:
                    extra = ("DHL", "TRK" + str(order.pk)) if status == "DISPATCHED" else ()
                    advance_sale_order(order.id, status, warehouse_user, *extra)
            except ValueError:
                pass  # ran out of stock: leave the order at the stage it reached

            # spread the history over the past weeks
            SaleOrder.objects.filter(pk=order.pk).update(created_at=now - age)
            for step, event in enumerate(order.events.order_by("id")):
                SaleOrderEvent.objects.filter(pk=event.pk).update(
                    timestamp=now - age + timedelta(hours=step * 3))
            made += 1

        return made
