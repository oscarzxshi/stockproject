from django.core.exceptions import PermissionDenied
from django.db import models
from django.test import TestCase
from django.urls import reverse

from .models import (
    BatchStep, Location, Partner, ProcessStage, Product, ProductionBatch,
    StockLevel, StockMovement, Transfer, TransferLine, User, Variant, BatchLine
)
from .services import advance_batch, advance_transfer, get_transit_location, move_stock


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

    def test_sale_with_one_short_line_changes_nothing(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        move_stock(self.white, 2, None, self.shop, "RECEIPT", self.user)
        response = self.post("sale", {"location": self.shop.id, "reference": ""},
                             [(self.black, 3), (self.white, 5)])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.level(self.black), 10)
        self.assertEqual(self.level(self.white), 2)

    def test_adjustment_remove_then_add(self):
        move_stock(self.black, 10, None, self.shop, "RECEIPT", self.user)
        self.post("adjustment", {"location": self.shop.id, "direction": "REMOVE", "reason": "damaged"},
                  [(self.black, 4)])
        self.assertEqual(self.level(self.black), 6)
        self.post("adjustment", {"location": self.shop.id, "direction": "ADD", "reason": "found"},
                  [(self.black, 1)])
        self.assertEqual(self.level(self.black), 7)