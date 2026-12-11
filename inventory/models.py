from django.db import models
from django.contrib.auth.models import AbstractUser

# Create your models here.

class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "admin"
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
    def __str__(self):
        return f"{self.product.name} - {self.colour}"
    
class Location(models.Model):
    name = models.CharField(max_length=50)

    def __str__(self):
        return self.name

class StockLevel(models.Model):
    variant = models.ForeignKey(Variant, on_delete=models.CASCADE, related_name="stock_level")
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="stock_level")
    quantity = models.PositiveIntegerField(default=0)

class StockMovement(models.Model):
    class Type(models.TextChoices):
        RECEIPT = "RECEIPT", "receipt"
        TRANSFER = "TRANSFER", "transfer"
        SALE = "SALE", "sale"
        ADJUSTMENT = "ADJUSTMENT", "adjustment"
        PRODUCTION_OUTPUT = "PRODUCTION_OUTPUT", "production output"

    type = models.CharField(max_length=50, choices=Type.choices, default=Type.RECEIPT)

    variant = models.ForeignKey(Variant, on_delete=models.CASCADE, related_name="movements")
    from_location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="sent", null=True, blank=True)
    to_location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="received", null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="movement_created")
    quantity = models.PositiveIntegerField(default=0)
    reference = models.CharField(max_length=100, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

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

    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="batches")
    planned_quantity = models.PositiveIntegerField()
    cloth_used = models.DecimalField(max_digits=8, decimal_places=1, default=0)
    output_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="batches")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    note = models.CharField(max_length=200, blank=True)
    completed_quantity = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="batches_created")
    created_at = models.DateTimeField(auto_now_add=True)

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
    quantity_sent = models.PositiveIntegerField(null=True, blank=True)
    quantity_returned = models.PositiveIntegerField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    received_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["order"]
        constraints = [models.UniqueConstraint(fields=["batch", "order"], name="unique_step_order")]

    @property
    def badge_class(self):
        return {"PENDING": "text-bg-secondary", "IN_PROGRESS": "text-bg-warning",
                "DONE": "text-bg-success"}[self.status]