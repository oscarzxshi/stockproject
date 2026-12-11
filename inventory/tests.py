from django.core.exceptions import PermissionDenied
from django.db import models
from django.test import TestCase
from django.urls import reverse

from .models import (
    BatchStep, Location, Partner, ProcessStage, Product, ProductionBatch,
    StockLevel, StockMovement, User, Variant,
)
from .services import advance_batch, move_stock

# Create your tests here.

class MoveStockTest(TestCase):
    ## Test data generation
    def setUp(self):
        self.shop = Location.objects.create(name="Shop")
        self.warehouse = Location.objects.create(name="Warehouse")
        self.user = User.objects.create_user(username="tester", password="pass")

        product = Product.objects.create(
            name = "Basic Tee", category = "T-Shirts", standard_wholesale_price = 10, identifier="P001"
        )

        self.variant = Variant.objects.create(
            product=product, colour="Black", sku="P001-BLK"
        )

    ## Testing a receipt
    def test_receipt_stock_increase(self):
        move_stock(self.variant, 50, None, self.warehouse, "RECEIPT", self.user)

        level = StockLevel.objects.get(variant=self.variant, location=self.warehouse)
        self.assertEqual(level.quantity, 50)
        self.assertEqual(StockMovement.objects.count(), 1)

    ## Testing a transfer
    def test_transfer_stock_move_between_locations(self):
        move_stock(self.variant, 50, None, self.warehouse, "RECEIPT", self.user)
        move_stock(self.variant, 20, self.warehouse, self.shop, "TRANSFER", self.user)

        warehouse_level = StockLevel.objects.get(variant=self.variant, location=self.warehouse)
        shop_level = StockLevel.objects.get(variant=self.variant, location=self.shop)

        self.assertEqual(warehouse_level.quantity, 30)
        self.assertEqual(shop_level.quantity, 20)
        self.assertEqual(StockMovement.objects.count(), 2)

    ## Testing a sale
    def test_sale_stock_decrease(self):
        move_stock(self.variant, 50, None, self.shop, "RECEIPT", self.user)
        move_stock(self.variant, 2, self.shop, None, "SALE", self.user)

        level = StockLevel.objects.get(variant=self.variant, location=self.shop)
        self.assertEqual(level.quantity, 48)

    ## Testing insufficient stock
    def test_cannot_oversell(self):
            move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.user)

            with self.assertRaises(ValueError):
                move_stock(self.variant, 999, self.shop, None, "SALE", self.user)

            # stock should be unchanged, not partially decremented
            level = StockLevel.objects.get(variant=self.variant, location=self.shop)
            self.assertEqual(level.quantity, 10)

    ## Testing rollback on failure
    def test_failed_movement_is_fully_rolled_back(self):
        move_stock(self.variant, 10, None, self.shop, "RECEIPT", self.user)

        with self.assertRaises(ValueError):
            move_stock(self.variant, 999, self.shop, None, "SALE", self.user)

        # no StockMovement should have been written for the failed attempt
        self.assertEqual(StockMovement.objects.filter(type="SALE").count(), 0)

    ## General testing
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

class ProductionTests(TestCase):
    def setUp(self):
        self.warehouse = Location.objects.create(name="Warehouse")
        self.admin = User.objects.create_user(username="a", password="x", role="ADMIN")
        self.shop_user = User.objects.create_user(username="s", password="x", role="SHOP")
        product = Product.objects.create(name="Tee", category="T", standard_wholesale_price=10, identifier="P001")
        self.variant = Variant.objects.create(product=product, colour="Navy", sku="P001-NAV")

        self.batch = ProductionBatch.objects.create(
            variant=self.variant, planned_quantity=100,
            output_location=self.warehouse, created_by=self.admin)
        cut = ProcessStage.objects.create(name="Cutting")
        dye = ProcessStage.objects.create(name="Dyeing")
        works = Partner.objects.create(name="Dye Works")
        BatchStep.objects.create(batch=self.batch, order=1, stage=cut)
        BatchStep.objects.create(batch=self.batch, order=2, stage=dye, partner=works)

    def stock(self):
        row = StockLevel.objects.filter(variant=self.variant, location=self.warehouse).first()
        return row.quantity if row else 0

    def test_stock_added_only_when_last_step_returns(self):
        advance_batch(self.batch.id, "send", self.admin)
        advance_batch(self.batch.id, "receive", self.admin, 98)
        self.assertEqual(self.stock(), 0)

        advance_batch(self.batch.id, "send", self.admin)
        self.assertEqual(self.batch.steps.get(order=2).quantity_sent, 98)
        advance_batch(self.batch.id, "receive", self.admin, 95)

        self.assertEqual(self.stock(), 95)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, "COMPLETED")

    def test_cannot_receive_before_sending(self):
        with self.assertRaises(ValueError):
            advance_batch(self.batch.id, "receive", self.admin, 10)

    def test_cannot_return_more_than_sent(self):
        advance_batch(self.batch.id, "send", self.admin)
        with self.assertRaises(ValueError):
            advance_batch(self.batch.id, "receive", self.admin, 101)

    def test_shop_user_cannot_advance(self):
        with self.assertRaises(PermissionDenied):
            advance_batch(self.batch.id, "send", self.shop_user)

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