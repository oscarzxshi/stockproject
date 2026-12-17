from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        WAREHOUSE = "WAREHOUSE", "Warehouse staff"
        SHOP = "SHOP", "Shop staff"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.SHOP)

    def __str__(self):
        return self.username


class Product(models.Model):
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=50)
    standard_wholesale_price = models.DecimalField(max_digits=8, decimal_places=2)
    identifier = models.CharField(max_length=10, unique=True)

    def __str__(self):
        return self.name


class Variant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    colour = models.CharField(max_length=50)
    sku = models.CharField(max_length=50, unique=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "colour"], name="unique_product_colour"),
        ]

    def __str__(self):
        return f"{self.product.name} - {self.colour}"


class Location(models.Model):
    name = models.CharField(max_length=50, unique=True)
    is_transit = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class StockLevel(models.Model):
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="stock_level")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="stock_levels")
    quantity = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["variant", "location"], name="unique_stock_level"),
        ]

    def __str__(self):
        return f"{self.variant} @ {self.location}: {self.quantity}"


class StockMovement(models.Model):
    class Type(models.TextChoices):
        RECEIPT = "RECEIPT", "receipt"
        TRANSFER = "TRANSFER", "transfer"
        SALE = "SALE", "sale"
        ADJUSTMENT = "ADJUSTMENT", "adjustment"
        PRODUCTION_OUTPUT = "PRODUCTION_OUTPUT", "production output"

    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="movements")
    type = models.CharField(max_length=50, choices=Type.choices, default=Type.RECEIPT)
    from_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, related_name="sent", null=True, blank=True)
    to_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, related_name="received", null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="movement_created")
    quantity = models.PositiveIntegerField()
    reference = models.CharField(max_length=100, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_type_display()} {self.quantity} x {self.variant}"


# ---------- staged transfers ----------

def build_steps(flow, status, status_class):
    """Progress-bar data: each stage of `flow` marked done, current or todo."""
    if status not in flow:
        return []
    labels = dict(status_class.choices)
    position = flow.index(status)
    steps = []
    for i, stage in enumerate(flow):
        finished = i < position or (i == position and i == len(flow) - 1)
        state = "done" if finished else "current" if i == position else "todo"
        steps.append({"label": labels[stage], "state": state})
    return steps


class Transfer(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        PICKED = "PICKED", "Picked"
        IN_TRANSIT = "IN_TRANSIT", "In transit"
        RECEIVED = "RECEIVED", "Received"
        CANCELLED = "CANCELLED", "Cancelled"

    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="transfers_out")
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="transfers_in")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="transfers_created")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def badge_class(self):
        return {
            "REQUESTED": "text-bg-secondary", "PICKED": "text-bg-info",
            "IN_TRANSIT": "text-bg-warning", "RECEIVED": "text-bg-success",
            "CANCELLED": "text-bg-danger",
        }[self.status]

    @property
    def steps(self):
        flow = ["REQUESTED", "PICKED", "IN_TRANSIT", "RECEIVED"]
        return build_steps(flow, self.status, self.Status)

    def __str__(self):
        return f"Transfer #{self.pk}"


class TransferLine(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="transfer_lines")
    quantity = models.PositiveIntegerField()


class TransferEvent(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=20, choices=Transfer.Status.choices)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="transfer_events")
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["timestamp", "id"]


# ---------- production ----------

class Partner(models.Model):
    name = models.CharField(max_length=100)
    contact = models.CharField(max_length=200, blank=True)

    def __str__(self):
        return self.name


class ProcessStage(models.Model):
    name = models.CharField(max_length=50, unique=True)
    default_order = models.PositiveSmallIntegerField(default=0)
    in_default_route = models.BooleanField(default=True)

    class Meta:
        ordering = ["default_order", "name"]

    def __str__(self):
        return self.name


class ProductionBatch(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    cloth_used = models.DecimalField(max_digits=8, decimal_places=1, default=0)
    output_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="batches")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="batches_created")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def total_planned(self):
        return sum(line.planned_quantity for line in self.lines.all())

    @property
    def current_step(self):
        if self.status != self.Status.IN_PROGRESS:
            return None
        return next((s for s in self.steps.all() if s.status != BatchStep.Status.DONE), None)

    @property
    def badge_class(self):
        return {"IN_PROGRESS": "text-bg-warning", "COMPLETED": "text-bg-success",
                "CANCELLED": "text-bg-danger"}[self.status]

    def __str__(self):
        return f"Batch #{self.pk}"


class BatchLine(models.Model):
    """One variant being made in a batch."""
    batch = models.ForeignKey(ProductionBatch, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="batch_lines")
    planned_quantity = models.PositiveIntegerField()
    completed_quantity = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["batch", "variant"], name="unique_batch_variant")]


class BatchStep(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        IN_PROGRESS = "IN_PROGRESS", "At partner"
        DONE = "DONE", "Done"

    batch = models.ForeignKey(ProductionBatch, on_delete=models.CASCADE, related_name="steps")
    order = models.PositiveSmallIntegerField()
    stage = models.ForeignKey(ProcessStage, on_delete=models.PROTECT)
    partner = models.ForeignKey(Partner, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    sent_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    received_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["order"]
        constraints = [models.UniqueConstraint(fields=["batch", "order"], name="unique_step_order")]

    @property
    def total_sent(self):
        lines = list(self.lines.all())
        return sum(l.quantity_sent for l in lines) if lines else None

    @property
    def total_returned(self):
        lines = list(self.lines.all())
        if not lines or any(l.quantity_returned is None for l in lines):
            return None
        return sum(l.quantity_returned for l in lines)

    @property
    def badge_class(self):
        return {"PENDING": "text-bg-secondary", "IN_PROGRESS": "text-bg-warning",
                "DONE": "text-bg-success"}[self.status]


class BatchStepLine(models.Model):
    """How many of one variant went out to, and came back from, one step."""
    step = models.ForeignKey(BatchStep, on_delete=models.CASCADE, related_name="lines")
    batch_line = models.ForeignKey(BatchLine, on_delete=models.CASCADE, related_name="step_lines")
    quantity_sent = models.PositiveIntegerField()
    quantity_returned = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["batch_line_id"]
        constraints = [models.UniqueConstraint(fields=["step", "batch_line"], name="unique_step_line")]


# ---------- sales ----------

class Customer(models.Model):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class SaleOrder(models.Model):
    class Method(models.TextChoices):
        DELIVERY = "DELIVERY", "Third-party delivery"
        PICKUP = "PICKUP", "Customer pickup"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Ordered"
        PICKED = "PICKED", "Picked"
        DISPATCHED = "DISPATCHED", "With carrier"
        DELIVERED = "DELIVERED", "Delivered"
        COLLECTED = "COLLECTED", "Collected"
        CANCELLED = "CANCELLED", "Cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    method = models.CharField(max_length=10, choices=Method.choices)
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="sale_orders")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    reference = models.CharField(max_length=100, blank=True)
    delivery_address = models.CharField(max_length=300, blank=True)
    carrier_name = models.CharField(max_length=100, blank=True)
    tracking_number = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="sale_orders_created")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def badge_class(self):
        return {
            "PENDING": "text-bg-secondary", "PICKED": "text-bg-info",
            "DISPATCHED": "text-bg-warning", "DELIVERED": "text-bg-success",
            "COLLECTED": "text-bg-success", "CANCELLED": "text-bg-danger",
        }[self.status]

    @property
    def carrier_summary(self):
        if not self.carrier_name:
            return ""
        return f"{self.carrier_name} \u00b7 tracking {self.tracking_number}" if self.tracking_number else self.carrier_name

    @property
    def steps(self):
        flow = {
            "DELIVERY": ["PENDING", "PICKED", "DISPATCHED", "DELIVERED"],
            "PICKUP": ["PENDING", "PICKED", "COLLECTED"],
        }[self.method]
        return build_steps(flow, self.status, self.Status)

    def __str__(self):
        return f"Sale #{self.pk}"


class SaleOrderLine(models.Model):
    order = models.ForeignKey(SaleOrder, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="sale_lines")
    quantity = models.PositiveIntegerField()


class SaleOrderEvent(models.Model):
    order = models.ForeignKey(SaleOrder, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=12, choices=SaleOrder.Status.choices)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="sale_order_events")
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["timestamp", "id"]
