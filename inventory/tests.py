from django.core.exceptions import PermissionDenied
from django.db import models
from django.test import TestCase
from django.urls import reverse

from .models import (
    BatchStep, Location, Partner, ProcessStage, Product, ProductionBatch,
    Customer, SaleOrder, SaleOrderLine, StockLevel, StockMovement, Transfer, TransferLine,
    User, Variant, BatchLine
)
from . import reports
from .navigation import menu_for
from .services import (
    advance_batch, advance_sale_order, advance_transfer, get_transit_location, move_stock,
)


class MoveStockTest(TestCase):
    def setUp(self):
        self.shop = Location.objects.create(name="Shop")
        self.warehouse = Location.objects.create(name="Warehouse")
        self.user = User.objects.create_user(username="tester", password="pass")

        product = Product.objects.create(
            name="Basic Tee", category="T-Shirts", standard_wholesale_price=10, identifier="P001")
        self.variant = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")

    def test_receipt_stock_increase(self):
        move_stock(self.variant, 50, None, self.warehouse, "RECEIPT", self.user)

        level = StockLevel.objects.get(variant=self.variant, location=self.warehouse)
        self.assertEqual(level.quantity, 50)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_transfer_stock_move_between_locations(self):
        move_stock(self.variant, 50, None, self.warehouse, "RECEIPT", self.user)
        move_stock(self.variant, 20, self.warehouse, self.shop, "TRANSFER", self.user)

        warehouse_level = StockLevel.objects.get(variant=self.variant, location=self.warehouse)
        shop_level = StockLevel.objects.get(variant=self.variant, location=self.shop)

        self.assertEqual(warehouse_level.quantity, 30)
        self.assertEqual(shop_level.quantity, 20)
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_sale_stock_decrease(self):
        move_stock(self.variant, 50, None, self.shop, "RECEIPT", self.user)
        move_stock(self.variant, 2, self.shop, None, "SALE", self.user)

        level = StockLevel.objects.get(variant=self.variant, location=self.shop)
        self.assertEqual(level.quantity, 48)

    def test_cannot_oversell(self):
        move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.user)

        with self.assertRaises(ValueError):
            move_stock(self.variant, 999, self.shop, None, "SALE", self.user)

        level = StockLevel.objects.get(variant=self.variant, location=self.shop)
        self.assertEqual(level.quantity, 10)

    def test_failed_movement_is_fully_rolled_back(self):
        move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.user)

        with self.assertRaises(ValueError):
            move_stock(self.variant, 999, self.shop, None, "SALE", self.user)

        self.assertEqual(StockMovement.objects.filter(type="SALE").count(), 0)

    def test_rejects_zero_quantity(self):
        with self.assertRaises(ValueError):
            move_stock(self.variant, 0, None, self.warehouse, "RECEIPT", self.user)

    def test_stock_level_matches_sum_of_movements(self):
        move_stock(self.variant, 50, None, self.warehouse, "RECEIPT", self.user)
        move_stock(self.variant, 20, self.warehouse, self.shop, "TRANSFER", self.user)
        move_stock(self.variant, 5, self.shop, None, "SALE", self.user)

        for level in StockLevel.objects.all():
            incoming = StockMovement.objects.filter(
                variant=level.variant, to_location=level.location
            ).aggregate(total=models.Sum("quantity"))["total"] or 0

            outgoing = StockMovement.objects.filter(
                variant=level.variant, from_location=level.location
            ).aggregate(total=models.Sum("quantity"))["total"] or 0

            self.assertEqual(level.quantity, incoming - outgoing)


class VariantSearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="u", password="x", role="SHOP")
        shirt = Product.objects.create(
            name="Oxford Shirt", category="Shirts", standard_wholesale_price=18, identifier="P011")
        Variant.objects.create(product=shirt, colour="White", sku="P011-WHT")
        Variant.objects.create(product=shirt, colour="Navy", sku="P011-NAV")

    def test_requires_login(self):
        response = self.client.get(reverse("variant_search"))
        self.assertEqual(response.status_code, 302)

    def test_every_word_must_match(self):
        self.client.login(username="u", password="x")
        data = self.client.get(reverse("variant_search"), {"q": "oxford white"}).json()
        self.assertEqual([r["sku"] for r in data["results"]], ["P011-WHT"])


class TransferWorkflowTests(TestCase):
    def setUp(self):
        self.warehouse = Location.objects.create(name="Warehouse")
        self.shop = Location.objects.create(name="Shop")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        self.shop_user = User.objects.create_user(username="s", password="x", role="SHOP")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.variant = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")
        move_stock(self.variant, 10, None, self.warehouse, "RECEIPT", self.admin)

        self.transfer = Transfer.objects.create(
            from_location=self.warehouse, to_location=self.shop, created_by=self.admin)
        TransferLine.objects.create(transfer=self.transfer, variant=self.variant, quantity=4)

    def level(self, location):
        row = StockLevel.objects.filter(variant=self.variant, location=location).first()
        return row.quantity if row else 0

    def test_stock_only_moves_at_dispatch_and_receipt(self):
        advance_transfer(self.transfer.id, "PICKED", self.admin)
        self.assertEqual(self.level(self.warehouse), 10)

        advance_transfer(self.transfer.id, "IN_TRANSIT", self.admin)
        transit = get_transit_location()
        self.assertEqual(self.level(self.warehouse), 6)
        self.assertEqual(self.level(transit), 4)

        advance_transfer(self.transfer.id, "RECEIVED", self.shop_user)
        self.assertEqual(self.level(transit), 0)
        self.assertEqual(self.level(self.shop), 4)

    def test_cannot_skip_a_stage(self):
        with self.assertRaises(ValueError):
            advance_transfer(self.transfer.id, "RECEIVED", self.admin)

    def test_failed_dispatch_changes_nothing(self):
        TransferLine.objects.filter(transfer=self.transfer).update(quantity=99)
        advance_transfer(self.transfer.id, "PICKED", self.admin)
        with self.assertRaises(ValueError):
            advance_transfer(self.transfer.id, "IN_TRANSIT", self.admin)
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "PICKED")
        self.assertEqual(self.level(self.warehouse), 10)

    def test_shop_user_cannot_dispatch(self):
        advance_transfer(self.transfer.id, "PICKED", self.admin)
        with self.assertRaises(PermissionDenied):
            advance_transfer(self.transfer.id, "IN_TRANSIT", self.shop_user)


class ProductionTests(TestCase):
    def setUp(self):
        self.warehouse = Location.objects.create(name="Warehouse")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        self.shop_user = User.objects.create_user(username="s", password="x", role="SHOP")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.navy = Variant.objects.create(product=product, colour="Navy", sku="P001-NAV")
        self.grey = Variant.objects.create(product=product, colour="Grey", sku="P001-GRY")

        self.batch = ProductionBatch.objects.create(
            output_location=self.warehouse, created_by=self.admin)
        self.navy_line = BatchLine.objects.create(batch=self.batch, variant=self.navy, planned_quantity=60)
        self.grey_line = BatchLine.objects.create(batch=self.batch, variant=self.grey, planned_quantity=40)

        cut = ProcessStage.objects.create(name="Cutting")
        dye = ProcessStage.objects.create(name="Dyeing")
        works = Partner.objects.create(name="Dye Works")
        BatchStep.objects.create(batch=self.batch, order=1, stage=cut)
        BatchStep.objects.create(batch=self.batch, order=2, stage=dye, partner=works)

    def stock(self, variant):
        row = StockLevel.objects.filter(variant=variant, location=self.warehouse).first()
        return row.quantity if row else 0

    def test_each_variant_is_added_when_last_step_returns(self):
        advance_batch(self.batch.id, "send", self.admin)
        advance_batch(self.batch.id, "receive", self.admin,
                      {self.navy_line.id: 58, self.grey_line.id: 39})
        self.assertEqual(self.stock(self.navy), 0)

        advance_batch(self.batch.id, "send", self.admin)
        step_two = self.batch.steps.get(order=2)
        self.assertEqual(step_two.lines.get(batch_line=self.navy_line).quantity_sent, 58)
        self.assertEqual(step_two.lines.get(batch_line=self.grey_line).quantity_sent, 39)

        advance_batch(self.batch.id, "receive", self.admin,
                      {self.navy_line.id: 55, self.grey_line.id: 39})
        self.assertEqual(self.stock(self.navy), 55)
        self.assertEqual(self.stock(self.grey), 39)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, "COMPLETED")

    def test_cannot_receive_before_sending(self):
        with self.assertRaises(ValueError):
            advance_batch(self.batch.id, "receive", self.admin,
                          {self.navy_line.id: 1, self.grey_line.id: 1})

    def test_cannot_return_more_than_sent(self):
        advance_batch(self.batch.id, "send", self.admin)
        with self.assertRaises(ValueError):
            advance_batch(self.batch.id, "receive", self.admin,
                          {self.navy_line.id: 61, self.grey_line.id: 10})

    def test_something_must_come_back(self):
        advance_batch(self.batch.id, "send", self.admin)
        with self.assertRaises(ValueError):
            advance_batch(self.batch.id, "receive", self.admin,
                          {self.navy_line.id: 0, self.grey_line.id: 0})

    def test_shop_user_cannot_advance(self):
        with self.assertRaises(PermissionDenied):
            advance_batch(self.batch.id, "send", self.shop_user)


class MultiLineViewTests(TestCase):
    def setUp(self):
        self.shop = Location.objects.create(name="Shop")
        self.user = User.objects.create_user(username="u", password="x", role="SHOP")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.black = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")
        self.white = Variant.objects.create(product=product, colour="White", sku="P001-WHT")
        self.client.login(username="u", password="x")

    def post(self, url_name, header, rows):
        data = dict(header)
        data.update({"lines-TOTAL_FORMS": len(rows), "lines-INITIAL_FORMS": 0,
                     "lines-MIN_NUM_FORMS": 1, "lines-MAX_NUM_FORMS": 1000})
        for i, (variant, qty) in enumerate(rows):
            data[f"lines-{i}-variant"] = variant.id
            data[f"lines-{i}-quantity"] = qty
        return self.client.post(reverse(url_name), data)

    def level(self, variant):
        row = StockLevel.objects.filter(variant=variant, location=self.shop).first()
        return row.quantity if row else 0

    def test_receive_adds_every_line(self):
        self.post("receive", {"location": self.shop.id, "reference": "DN-1"},
                  [(self.black, 10), (self.white, 5)])
        self.assertEqual(self.level(self.black), 10)
        self.assertEqual(self.level(self.white), 5)

    def sale_header(self, **extra):
        header = {"method": "PICKUP", "from_location": self.shop.id, "customer": "",
                  "new_customer_name": "Acme Ltd", "new_customer_phone": "",
                  "delivery_address": "", "reference": ""}
        header.update(extra)
        return header

    def test_sale_with_one_short_line_creates_nothing(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        move_stock(self.white, 2, None, self.shop, "RECEIPT", self.user)
        response = self.post("sale_new", self.sale_header(), [(self.black, 3), (self.white, 5)])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SaleOrder.objects.count(), 0)
        self.assertEqual(Customer.objects.count(), 0)
        self.assertEqual(self.level(self.black), 10)

    def test_new_sale_does_not_touch_stock_yet(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        self.post("sale_new", self.sale_header(), [(self.black, 3)])
        order = SaleOrder.objects.get()
        self.assertEqual(order.status, "PENDING")
        self.assertEqual(order.customer.name, "Acme Ltd")
        self.assertEqual(self.level(self.black), 10)

    def test_delivery_needs_an_address(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        self.post("sale_new", self.sale_header(method="DELIVERY"), [(self.black, 3)])
        self.assertEqual(SaleOrder.objects.count(), 0)

    def test_customer_needed(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        self.post("sale_new", self.sale_header(new_customer_name=""), [(self.black, 3)])
        self.assertEqual(SaleOrder.objects.count(), 0)

    def test_adjustment_remove_then_add(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        self.post("adjustment", {"location": self.shop.id, "direction": "REMOVE", "reason": "damaged"},
                  [(self.black, 4)])
        self.assertEqual(self.level(self.black), 6)
        self.post("adjustment", {"location": self.shop.id, "direction": "ADD", "reason": "found"},
                  [(self.black, 1)])
        self.assertEqual(self.level(self.black), 7)


class SaleOrderWorkflowTests(TestCase):
    def setUp(self):
        self.shop = Location.objects.create(name="Shop")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        self.warehouse_user = User.objects.create_user(username="w", password="x", role="WAREHOUSE")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.variant = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")
        move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.admin)
        self.customer = Customer.objects.create(name="Acme", address="1 High St")

    def make(self, method):
        order = SaleOrder.objects.create(
            customer=self.customer, method=method, from_location=self.shop,
            delivery_address="1 High St" if method == "DELIVERY" else "", created_by=self.admin)
        SaleOrderLine.objects.create(order=order, variant=self.variant, quantity=4)
        return order

    def level(self):
        row = StockLevel.objects.filter(variant=self.variant, location=self.shop).first()
        return row.quantity if row else 0

    def test_pickup_stock_leaves_when_collected(self):
        order = self.make("PICKUP")
        advance_sale_order(order.id, "PICKED", self.admin)
        self.assertEqual(self.level(), 10)
        advance_sale_order(order.id, "COLLECTED", self.admin)
        self.assertEqual(self.level(), 6)
        move = StockMovement.objects.filter(type="SALE").get()
        self.assertIsNone(move.to_location)

    def test_delivery_stock_leaves_at_dispatch_and_carrier_is_saved(self):
        order = self.make("DELIVERY")
        advance_sale_order(order.id, "PICKED", self.admin)
        advance_sale_order(order.id, "DISPATCHED", self.warehouse_user, "DHL", "JD123")
        self.assertEqual(self.level(), 6)
        order.refresh_from_db()
        self.assertEqual((order.carrier_name, order.tracking_number), ("DHL", "JD123"))
        advance_sale_order(order.id, "DELIVERED", self.admin)
        self.assertEqual(self.level(), 6)

    def test_dispatch_needs_a_carrier(self):
        order = self.make("DELIVERY")
        advance_sale_order(order.id, "PICKED", self.admin)
        with self.assertRaises(ValueError):
            advance_sale_order(order.id, "DISPATCHED", self.admin, "  ")
        self.assertEqual(self.level(), 10)

    def test_pickup_cannot_be_dispatched_and_delivery_cannot_be_collected(self):
        pickup = self.make("PICKUP")
        advance_sale_order(pickup.id, "PICKED", self.admin)
        with self.assertRaises(ValueError):
            advance_sale_order(pickup.id, "DISPATCHED", self.admin, "DHL")
        delivery = self.make("DELIVERY")
        advance_sale_order(delivery.id, "PICKED", self.admin)
        with self.assertRaises(ValueError):
            advance_sale_order(delivery.id, "COLLECTED", self.admin)

    def test_cannot_skip_a_stage(self):
        order = self.make("PICKUP")
        with self.assertRaises(ValueError):
            advance_sale_order(order.id, "COLLECTED", self.admin)

    def test_cannot_cancel_after_goods_left(self):
        order = self.make("DELIVERY")
        advance_sale_order(order.id, "PICKED", self.admin)
        advance_sale_order(order.id, "DISPATCHED", self.admin, "DHL")
        with self.assertRaises(ValueError):
            advance_sale_order(order.id, "CANCELLED", self.admin)

    def test_short_stock_blocks_collection_and_changes_nothing(self):
        order = self.make("PICKUP")
        SaleOrderLine.objects.filter(order=order).update(quantity=99)
        advance_sale_order(order.id, "PICKED", self.admin)
        with self.assertRaises(ValueError):
            advance_sale_order(order.id, "COLLECTED", self.admin)
        order.refresh_from_db()
        self.assertEqual(order.status, "PICKED")
        self.assertEqual(self.level(), 10)

    def test_cancel_before_goods_leave_keeps_stock(self):
        order = self.make("PICKUP")
        advance_sale_order(order.id, "CANCELLED", self.admin)
        self.assertEqual(self.level(), 10)


    def test_steps_follow_the_sale_type_and_status(self):
        order = self.make("DELIVERY")
        self.assertEqual([x["state"] for x in order.steps], ["current", "todo", "todo", "todo"])
        advance_sale_order(order.id, "PICKED", self.admin)
        order.refresh_from_db()
        self.assertEqual([x["state"] for x in order.steps], ["done", "current", "todo", "todo"])

        pickup = self.make("PICKUP")
        self.assertEqual(len(pickup.steps), 3)
        advance_sale_order(pickup.id, "PICKED", self.admin)
        advance_sale_order(pickup.id, "COLLECTED", self.admin)
        pickup.refresh_from_db()
        self.assertEqual([x["state"] for x in pickup.steps], ["done", "done", "done"])

    def test_cancelled_order_has_no_steps(self):
        order = self.make("PICKUP")
        advance_sale_order(order.id, "CANCELLED", self.admin)
        order.refresh_from_db()
        self.assertEqual(order.steps, [])

    def test_summary_numbers(self):
        self.make("PICKUP")
        done = self.make("PICKUP")
        advance_sale_order(done.id, "PICKED", self.admin)
        advance_sale_order(done.id, "COLLECTED", self.admin)
        data = reports.dashboard()["summary"]
        self.assertEqual(data["units_this_week"], 4)
        self.assertEqual(data["open_orders"], 1)
        self.assertEqual(data["to_pick"], 1)


class DashboardReportTests(TestCase):
    def setUp(self):
        self.shop = Location.objects.create(name="Shop")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.black = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")
        self.white = Variant.objects.create(product=product, colour="White", sku="P001-WHT")
        move_stock(self.black, 50, None, self.shop, "RECEIPT", self.admin)
        move_stock(self.white, 50, None, self.shop, "RECEIPT", self.admin)
        self.customer = Customer.objects.create(name="Acme")

    def order(self, method, lines, *steps):
        order = SaleOrder.objects.create(
            customer=self.customer, method=method, from_location=self.shop,
            delivery_address="1 High St" if method == "DELIVERY" else "", created_by=self.admin)
        for variant, qty in lines:
            SaleOrderLine.objects.create(order=order, variant=variant, quantity=qty)
        for status in steps:
            advance_sale_order(order.id, status, self.admin, "DHL")
        return order

    def test_weekly_sales_split_by_type_and_ignores_unshipped(self):
        self.order("PICKUP", [(self.black, 3)], "PICKED", "COLLECTED")
        self.order("DELIVERY", [(self.black, 2), (self.white, 4)], "PICKED", "DISPATCHED")
        self.order("PICKUP", [(self.black, 9)], "PICKED")  # not collected yet: not a sale
        weekly = reports.weekly_sales()
        self.assertEqual(len(weekly["labels"]), reports.WEEKS)
        self.assertEqual(weekly["pickup"][-1], 3)
        self.assertEqual(weekly["delivery"][-1], 6)

    def test_open_orders_count_each_stage(self):
        self.order("PICKUP", [(self.black, 1)])
        self.order("DELIVERY", [(self.black, 1)], "PICKED")
        self.order("DELIVERY", [(self.black, 1)], "PICKED", "DISPATCHED")
        self.order("PICKUP", [(self.black, 1)], "PICKED", "COLLECTED")  # finished: not open
        data = reports.open_orders()
        self.assertEqual(data["pickup"], [1, 0, 0])
        self.assertEqual(data["delivery"], [0, 1, 1])

    def test_top_sellers_rank_by_units(self):
        self.order("PICKUP", [(self.black, 2), (self.white, 5)], "PICKED", "COLLECTED")
        top = reports.top_sellers()
        self.assertEqual(top["units"], [5, 2])
        self.assertEqual(top["labels"][0], "Tee (White)")

    def test_low_stock_lists_only_real_locations_at_or_below_limit(self):
        move_stock(self.black, 45, self.shop, None, "SALE", self.admin)  # 5 left
        move_stock(self.white, 40, self.shop, get_transit_location(), "TRANSFER", self.admin)  # 10 left
        low = reports.low_stock()
        self.assertEqual([(r["sku"], r["quantity"]) for r in low],
                         [("P001-BLK", 5), ("P001-WHT", 10)])

    def test_dashboard_page_renders(self):
        self.order("PICKUP", [(self.black, 2)], "PICKED", "COLLECTED")
        self.client.login(username="a", password="x")
        response = self.client.get(reverse("index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="chart-data"')


class SidebarMenuTests(TestCase):
    def labels(self, role, current="index"):
        return [i["label"] for sec in menu_for(role, current) for i in sec["items"]]

    def test_every_menu_link_points_at_a_real_url(self):
        for section in menu_for("ADMIN", "index"):
            for item in section["items"]:
                self.assertTrue(reverse(item["url_name"]))

    def test_shop_staff_do_not_see_production(self):
        self.assertIn("Production", self.labels("WAREHOUSE"))
        self.assertIn("Production", self.labels("ADMIN"))
        self.assertNotIn("Production", self.labels("SHOP"))

    def test_only_the_current_page_is_active(self):
        active = [i["label"] for s in menu_for("ADMIN", "sale_detail") for i in s["items"] if i["active"]]
        self.assertEqual(active, ["Sales"])
        active = [i["label"] for s in menu_for("ADMIN", "sale_new") for i in s["items"] if i["active"]]
        self.assertEqual(active, ["New sale"])

    def test_pages_show_the_menu_and_login_does_not(self):
        User.objects.create_user(username="s", password="x", role="SHOP")
        self.assertNotContains(self.client.get(reverse("login")), "side-link")
        self.client.login(username="s", password="x")
        html = self.client.get(reverse("transfers")).content.decode()
        self.assertIn("side-link active", html)
        self.assertNotIn("Batches at your partners", html)


class FullStoryTests(TestCase):
    """The whole story from a clean database: receive 100, transfer 30, sell 2, adjust -1."""

    def setUp(self):
        self.warehouse = Location.objects.create(name="Warehouse")
        self.shop = Location.objects.create(name="Shop")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        self.shop_user = User.objects.create_user(username="s", password="x", role="SHOP")
        product = Product.objects.create(
            name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.variant = Variant.objects.create(product=product, colour="Black", sku="P001-BLK")

    def lines(self, header, qty):
        data = dict(header)
        data.update({"lines-TOTAL_FORMS": 1, "lines-INITIAL_FORMS": 0, "lines-MIN_NUM_FORMS": 1,
                     "lines-MAX_NUM_FORMS": 1000, "lines-0-variant": self.variant.id,
                     "lines-0-quantity": qty})
        return data

    def level(self, location):
        row = StockLevel.objects.filter(variant=self.variant, location=location).first()
        return row.quantity if row else 0

    def test_receive_transfer_sell_adjust(self):
        self.client.login(username="a", password="x")

        self.client.post(reverse("receive"), self.lines(
            {"location": self.warehouse.id, "reference": "DN-1"}, 100))
        self.assertEqual(self.level(self.warehouse), 100)

        self.client.post(reverse("transfer_new"), self.lines(
            {"from_location": self.warehouse.id, "to_location": self.shop.id, "note": ""}, 30))
        transfer = Transfer.objects.get()
        for new_status in ("PICKED", "IN_TRANSIT", "RECEIVED"):
            response = self.client.post(
                reverse("transfer_status", args=[transfer.id]), {"status": new_status},
                content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.level(self.warehouse), 70)
        self.assertEqual(self.level(self.shop), 30)
        self.assertEqual(self.level(get_transit_location()), 0)

        self.client.post(reverse("sale_new"), self.lines(
            {"method": "PICKUP", "from_location": self.shop.id, "customer": "",
             "new_customer_name": "Acme", "new_customer_phone": "", "delivery_address": "",
             "reference": ""}, 2))
        order = SaleOrder.objects.get()
        for new_status in ("PICKED", "COLLECTED"):
            response = self.client.post(
                reverse("sale_status", args=[order.id]), {"status": new_status},
                content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.level(self.shop), 28)

        self.client.post(reverse("adjustment"), self.lines(
            {"location": self.shop.id, "direction": "REMOVE", "reason": "damaged"}, 1))
        self.assertEqual(self.level(self.shop), 27)
        self.assertEqual(self.level(self.warehouse), 70)

        # the history lists exactly these movements, and the levels are the sum of them
        types = list(StockMovement.objects.order_by("id").values_list("type", flat=True))
        self.assertEqual(types, ["RECEIPT", "TRANSFER", "TRANSFER", "SALE", "ADJUSTMENT"])
        response = self.client.get(reverse("history"))
        self.assertEqual(len(response.context["page_obj"]), 5)
        for level in StockLevel.objects.all():
            incoming = StockMovement.objects.filter(
                variant=level.variant, to_location=level.location
            ).aggregate(total=models.Sum("quantity"))["total"] or 0
            outgoing = StockMovement.objects.filter(
                variant=level.variant, from_location=level.location
            ).aggregate(total=models.Sum("quantity"))["total"] or 0
            self.assertEqual(level.quantity, incoming - outgoing)

    def test_shop_user_is_blocked_from_warehouse_only_actions(self):
        move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.admin)
        order = SaleOrder.objects.create(
            customer=Customer.objects.create(name="Acme"), method="DELIVERY",
            from_location=self.shop, delivery_address="1 High St", created_by=self.admin)
        SaleOrderLine.objects.create(order=order, variant=self.variant, quantity=2)
        advance_sale_order(order.id, "PICKED", self.admin)

        self.client.login(username="s", password="x")
        response = self.client.post(
            reverse("sale_status", args=[order.id]),
            {"status": "DISPATCHED", "carrier_name": "DHL"}, content_type="application/json")
        self.assertEqual(response.status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, "PICKED")
        self.assertEqual(self.level(self.shop), 10)

