import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    AdjustmentForm, BatchForm, MovementFilterForm, ProductForm, ReceiveForm,
    SaleForm, StepFormSet, TransferForm, VariantFormSet,
)
from .models import (
    BatchStep, Location, ProcessStage, Product, ProductionBatch, StockLevel,
    StockMovement, Variant,
)
from .services import PRODUCTION_ROLES, advance_batch, move_stock

# Create your views here.

def index(request):
    return render(request, "inventory/layout.html") 

class StaffLoginView(LoginView):
    template_name = "inventory/login.html"

@login_required
def products(request):
    products = Product.objects.prefetch_related("variants").order_by("category", "name")
    return render(request, "inventory/products.html", {"products": products})

@login_required
def add_product(request):
    if request.user.role not in ("ADMIN", "WAREHOUSE"):
        messages.error(request, "You don't have permission to add products.")
        return redirect("products")

    if request.method == "POST":
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save()
            formset = VariantFormSet(request.POST, instance=product)
            if formset.is_valid():
                formset.save()
                messages.success(request, f"{product.name} added.")
                return redirect("products")
        else:
            formset = VariantFormSet(request.POST)
    else:
        form = ProductForm()
        formset = VariantFormSet()

    return render(request, "inventory/add_product.html", {"form": form, "formset": formset})

@login_required
def product_detail(request, product_id):
    variants = Variant.objects.annotate(
        total_stock=Sum("stock_level__quantity")
    ).prefetch_related(
        Prefetch("stock_level", queryset=StockLevel.objects.select_related("location"))
    )
    product = get_object_or_404(
        Product.objects.prefetch_related(Prefetch("variants", queryset=variants)),
        pk=product_id,
    )
    return render(request, "inventory/product_detail.html", {"product": product})

@login_required
def stock(request):
    locations = Location.objects.order_by("name")

    location = None
    location_id = request.GET.get("location", "")
    if location_id.isdigit():
        location = locations.filter(pk=location_id).first()
    if location is None:
        location = locations.first()

    levels = StockLevel.objects.none()
    if location:
        levels = (
            StockLevel.objects.filter(location=location)
            .select_related("variant__product")
            .order_by("variant__product__name", "variant__colour")
        )

    page_obj = Paginator(levels, 20).get_page(request.GET.get("page"))

    return render(request, "inventory/stock.html", {
        "locations": locations,
        "location": location,
        "page_obj": page_obj,
    })

def _form_page(request, form, title, button):
    return render(request, "inventory/stock_form.html", {"form": form, "title": title, "button": button})

def _apply(form, **move):
    """Run move_stock, turning failures into a form error. Returns True on success."""
    try:
        move_stock(**move)
    except ValueError as e:
        form.add_error(None, str(e))
    except StockLevel.DoesNotExist:
        form.add_error(None, "There is no stock of this item at that location.")
    else:
        return True
    return False

@login_required
def receive(request):
    form = ReceiveForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if _apply(form, variant=d["variant"], qty=d["quantity"], from_loc=None, to_loc=d["location"],
                  mtype=StockMovement.Type.RECEIPT, user=request.user, ref=d["reference"]):
            messages.success(request, f"Received {d['quantity']} x {d['variant']} into {d['location']}.")
            return redirect("receive")
    return _form_page(request, form, "Receive stock", "Receive")

@login_required
def sale(request):
    form = SaleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if _apply(form, variant=d["variant"], qty=d["quantity"], from_loc=d["location"], to_loc=None,
                  mtype=StockMovement.Type.SALE, user=request.user, ref=d["reference"]):
            messages.success(request, f"Sold {d['quantity']} x {d['variant']}.")
            return redirect("sale")
    return _form_page(request, form, "Record a sale", "Record sale")

@login_required
def adjustment(request):
    form = AdjustmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        adding = d["direction"] == "ADD"
        if _apply(form, variant=d["variant"], qty=d["quantity"],
                  from_loc=None if adding else d["location"], to_loc=d["location"] if adding else None,
                  mtype=StockMovement.Type.ADJUSTMENT, user=request.user, ref=d["reason"]):
            messages.success(request, "Stock adjusted.")
            return redirect("adjustment")
    return _form_page(request, form, "Adjust stock", "Save adjustment")

@login_required
def transfer(request):
    form = TransferForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if _apply(form, variant=d["variant"], qty=d["quantity"], from_loc=d["from_location"],
                  to_loc=d["to_location"], mtype=StockMovement.Type.TRANSFER, user=request.user):
            messages.success(request, f"Moved {d['quantity']} x {d['variant']} to {d['to_location']}.")
            return redirect("transfer")
    return _form_page(request, form, "Transfer stock", "Transfer")

@login_required
def history(request):
    form = MovementFilterForm(request.GET or None)
    movements = StockMovement.objects.select_related(
        "variant__product", "from_location", "to_location", "user"
    ).order_by("-timestamp", "-id")

    if form.is_valid():
        d = form.cleaned_data
        if d["variant"]:
            movements = movements.filter(variant=d["variant"])
        if d["location"]:
            movements = movements.filter(Q(from_location=d["location"]) | Q(to_location=d["location"]))
        if d["type"]:
            movements = movements.filter(type=d["type"])
        if d["user"]:
            movements = movements.filter(user=d["user"])
        if d["date_from"]:
            movements = movements.filter(timestamp__date__gte=d["date_from"])
        if d["date_to"]:
            movements = movements.filter(timestamp__date__lte=d["date_to"])

    page_obj = Paginator(movements, 15).get_page(request.GET.get("page"))

    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "inventory/history.html", {
        "form": form,
        "page_obj": page_obj,
        "querystring": params.urlencode(),
    })

@login_required
def production(request):
    current = request.GET.get("status", "")
    qs = (ProductionBatch.objects.select_related("variant__product", "created_by")
          .prefetch_related(Prefetch("steps", queryset=BatchStep.objects.select_related("stage", "partner")))
          .order_by("-created_at"))
    if current in ProductionBatch.Status.values:
        qs = qs.filter(status=current)
    return render(request, "inventory/production.html", {
        "batches": qs, "statuses": ProductionBatch.Status.choices, "current": current,
        "can_edit": request.user.role in PRODUCTION_ROLES,
    })


@login_required
def batch_new(request):
    if request.user.role not in PRODUCTION_ROLES:
        messages.error(request, "You don't have permission to start production batches.")
        return redirect("production")

    if request.method == "POST":
        form = BatchForm(request.POST)
        formset = StepFormSet(request.POST, prefix="steps")
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                batch = form.save(commit=False)
                batch.created_by = request.user
                batch.save()
                position = 0
                for f in formset:
                    if not f.cleaned_data or f.cleaned_data.get("DELETE"):
                        continue
                    position += 1
                    BatchStep.objects.create(
                        batch=batch, order=position,
                        stage=f.cleaned_data["stage"], partner=f.cleaned_data.get("partner"))
            messages.success(request, f"Batch #{batch.pk} started.")
            return redirect("production_detail", batch_id=batch.pk)
    else:
        form = BatchForm()
        formset = StepFormSet(prefix="steps", initial=[
            {"stage": s.pk} for s in ProcessStage.objects.filter(in_default_route=True)])

    return render(request, "inventory/production_new.html", {"form": form, "formset": formset})


@login_required
def batch_detail(request, batch_id):
    batch = get_object_or_404(
        ProductionBatch.objects.select_related("variant__product", "output_location", "created_by")
        .prefetch_related(Prefetch(
            "steps", queryset=BatchStep.objects.select_related("stage", "partner", "sent_by", "received_by"))),
        pk=batch_id)
    return render(request, "inventory/production_detail.html",
                  {"batch": batch, "can_act": request.user.role in PRODUCTION_ROLES})


@login_required
@require_POST
def batch_action(request, batch_id):
    try:
        data = json.loads(request.body)
        action = data.get("action")
        raw = data.get("quantity")
        quantity = int(raw) if raw not in (None, "") else None
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    try:
        advance_batch(batch_id, action, request.user, quantity)
    except ProductionBatch.DoesNotExist:
        return JsonResponse({"error": "Batch not found."}, status=404)
    except PermissionDenied as e:
        return JsonResponse({"error": str(e) or "Not allowed."}, status=403)
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)
    return JsonResponse({"ok": True})


@login_required
def wip(request):
    steps = (BatchStep.objects
             .filter(status=BatchStep.Status.IN_PROGRESS, batch__status=ProductionBatch.Status.IN_PROGRESS)
             .select_related("batch__variant__product", "stage", "partner")
             .order_by("partner__name", "sent_at"))
    return render(request, "inventory/production_wip.html", {"steps": steps})

@login_required
def variant_search(request):
    variants = Variant.objects.select_related("product")
    for term in request.GET.get("q", "").split():
        variants = variants.filter(
            Q(product__name__icontains=term) | Q(colour__icontains=term)
            | Q(sku__icontains=term) | Q(product__identifier__icontains=term))
    variants = variants.order_by("product__name", "colour")[:10]
    return JsonResponse({"results": [
        {"id": v.id, "label": str(v), "sku": v.sku} for v in variants]})