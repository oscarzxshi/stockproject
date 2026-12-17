from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    Customer, Location, Partner, ProcessStage, Product, ProductionBatch, SaleOrder,
    StockLevel, StockMovement, Transfer, User, Variant,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """For tables that only the app's own code should change."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class VariantInline(admin.TabularInline):
    model = Variant
    extra = 1


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "identifier", "standard_wholesale_price")
    list_filter = ("category",)
    search_fields = ("name", "identifier")
    inlines = [VariantInline]


@admin.register(Variant)
class VariantAdmin(admin.ModelAdmin):
    list_display = ("product", "colour", "sku")
    list_select_related = ("product",)
    search_fields = ("sku", "product__name")


@admin.register(User)
class StaffUserAdmin(UserAdmin):
    list_display = ("username", "role", "is_staff", "is_active")
    fieldsets = UserAdmin.fieldsets + (("Stock Manager", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Stock Manager", {"fields": ("role",)}),)


@admin.register(StockLevel)
class StockLevelAdmin(ReadOnlyAdmin):
    list_display = ("variant", "location", "quantity")
    list_filter = ("location",)
    list_select_related = ("variant__product", "location")


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = ("timestamp", "type", "variant", "from_location", "to_location", "quantity", "user")
    list_filter = ("type",)
    list_select_related = ("variant__product", "from_location", "to_location", "user")


@admin.register(Transfer)
class TransferAdmin(ReadOnlyAdmin):
    list_display = ("id", "from_location", "to_location", "status", "created_at")


@admin.register(ProductionBatch)
class ProductionBatchAdmin(ReadOnlyAdmin):
    list_display = ("id", "status", "output_location", "created_at")


@admin.register(SaleOrder)
class SaleOrderAdmin(ReadOnlyAdmin):
    list_display = ("id", "customer", "method", "status", "from_location", "created_at")


admin.site.register(Customer)
admin.site.register(Location)
admin.site.register(Partner)
admin.site.register(ProcessStage)