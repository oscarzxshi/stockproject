import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    AdjustHeaderForm, BatchForm, LineFormSet, MovementFilterForm, ProductForm,
    ReceiveHeaderForm, SaleHeaderForm, StepFormSet, TransferHeaderForm,
    TransferLineFormSet, VariantFormSet,
)
from .models import (
    BatchLine, BatchStep, BatchStepLine, Location, ProcessStage, Product, ProductionBatch,
    StockLevel, StockMovement, Transfer, TransferEvent, Variant,
)
from .services import (
    PRODUCTION_ROLES, advance_batch, advance_transfer, available_actions, move_stock,
    quantities_for_send,
)


class StaffLoginView(LoginView):
    template_name = "inventory/login.html"


@login_required
def index(request):
    return render(request, "inventory/index.html")


# ---------- products ----------

@login_required
def products(request):
    q = request.GET.get("q", "").strip()
    items = Product.objects.prefetch_related("variants").order_by("category", "name")
    for term in q.split():
        items = items.filter(
            Q(name__icontains=term) | Q(category__icontains=term) | Q(identifier__icontains=term)
            | Q(variants__colour__icontains=term) | Q(variants__sku__icontains=term))
    return render(request, "inventory/products.html", {"products": items.distinct(), "q": q})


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
def add_product(request):
    if request.user.role not in ("ADMIN", "WAREHOUSE"):
        messages.error(request, "You don't have permission to add products.")
        return redirect("products")

    form = ProductForm(request.POST or None)
    formset = VariantFormSet(request.POST or None)

    if request.method == "POST":
        form_ok = form.is_valid()
        formset_ok = formset.is_valid()
        if form_ok and formset_ok:
            with transaction.atomic():
                product = form.save()
                formset.instance = product
                formset.save()
            messages.success(request, f"{product.name} added.")
            return redirect("products")

    return render(request, "inventory/add_product.html", {"form": form, "formset": formset})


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


# ---------- stock ----------

@login_required
def stock(request):
    locations = Location.objects.order_by("is_transit", "name")

    location = None
    location_id = request.GET.get("location", "")
    if location_id.isdigit():
        location = locations.filter(pk=location_id).first()
    if location is None:
        location = locations.first()

    q = request.GET.get("q", "").strip()
    levels = StockLevel.objects.none()
    if location:
        levels = StockLevel.objects.filter(location=location).select_related("variant__product")
        for term in q.split():
            levels = levels.filter(
                Q(variant__product__name__icontains=term) | Q(variant__colour__icontains=term)
                | Q(variant__sku__icontains=term) | Q(variant__product__category__icontains=term))
        levels = levels.order_by("variant__product__name", "variant__colour")

    page_obj = Paginator(levels, 20).get_page(request.GET.get("page"))

    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "inventory/stock.html", {
        "locations": locations, "location": location, "page_obj": page_obj,
        "q": q, "querystring": params.urlencode(),
    })


# ---------- sale / receive / adjust: one header plus several item rows ----------

def _sale_move(d):
    return {"from_loc": d["location"], "to_loc": None,
            "mtype": StockMovement.Type.SALE, "ref": d["reference"]}


def _receive_move(d):
    return {"from_loc": None, "to_loc": d["location"],
            "mtype": StockMovement.Type.RECEIPT, "ref": d["reference"]}


def _adjust_move(d):
    adding = d["direction"] == "ADD"
    return {"from_loc": None if adding else d["location"],
            "to_loc": d["location"] if adding else None,
            "mtype": StockMovement.Type.ADJUSTMENT, "ref": d["reason"]}


def _lines_view(request, header_class, move_for, title, button, success, url_name):
    header = header_class(request.POST or None)
    formset = LineFormSet(request.POST or None, prefix="lines")

    if request.method == "POST":
        header_ok = header.is_valid()
        lines_ok = formset.is_valid()
        if header_ok and lines_ok:
            lines = [(f.cleaned_data["variant"], f.cleaned_data["quantity"])
                     for f in formset if f.cleaned_data]
            try:
                with transaction.atomic():
                    for variant, qty in lines:
                        try:
                            move_stock(variant=variant, qty=qty, user=request.user,
                                       **move_for(header.cleaned_data))
                        except StockLevel.DoesNotExist:
                            raise ValueError(f"{variant}: no stock at that location.")
                        except ValueError as e:
                            raise ValueError(f"{variant}: {e}")
            except ValueError as e:
                header.add_error(None, str(e))
            else:
                messages.success(request, success.format(n=len(lines)))
                return redirect(url_name)

    return render(request, "inventory/stock_lines.html",
                  {"form": header, "formset": formset, "title": title, "button": button})


@login_required
def sale(request):
    return _lines_view(request, SaleHeaderForm, _sale_move, "Record a sale", "Record sale",
                       "Sale recorded ({n} items).", "sale")


@login_required
def receive(request):
    return _lines_view(request, ReceiveHeaderForm, _receive_move, "Receive stock", "Receive",
                       "Received {n} items.", "receive")


@login_required
def adjustment(request):
    return _lines_view(request, AdjustHeaderForm, _adjust_move, "Adjust stock", "Save adjustment",
                       "Stock adjusted ({n} items).", "adjustment")


# ---------- transfers ----------

@login_required
def transfers(request):
    current = request.GET.get("status", "")
    qs = (Transfer.objects.select_related("from_location", "to_location", "created_by")
          .annotate(line_count=Count("lines")).order_by("-created_at"))
    if current in Transfer.Status.values:
        qs = qs.filter(status=current)
    return render(request, "inventory/transfers.html",
                  {"transfers": qs, "statuses": Transfer.Status.choices, "current": current})


@login_required
def transfer_new(request):
    header = TransferHeaderForm(request.POST or None)
    formset = TransferLineFormSet(request.POST or None)

    if request.method == "POST":
        header_ok = header.is_valid()
        lines_ok = formset.is_valid()
        if header_ok and lines_ok:
            source = header.cleaned_data["from_location"]

            # add up quantities per item, in case the same item is on two rows
            wanted = {}
            for f in formset:
                if f.cleaned_data:
                    variant = f.cleaned_data["variant"]
                    wanted[variant] = wanted.get(variant, 0) + f.cleaned_data["quantity"]

            problems = []
            for variant, qty in wanted.items():
                have = (StockLevel.objects.filter(variant=variant, location=source)
                        .values_list("quantity", flat=True).first() or 0)
                if qty > have:
                    problems.append(f"{variant}: asked for {qty}, only {have} at {source}.")

            if problems:
                header.add_error(None, " ".join(problems))
            else:
                with transaction.atomic():
                    transfer = header.save(commit=False)
                    transfer.created_by = request.user
                    transfer.save()
                    formset.instance = transfer
                    formset.save()
                    TransferEvent.objects.create(
                        transfer=transfer, status=Transfer.Status.REQUESTED, user=request.user)
                messages.success(request, f"Transfer #{transfer.pk} requested.")
                return redirect("transfer_detail", transfer_id=transfer.pk)

    return render(request, "inventory/stock_lines.html", {
        "form": header, "formset": formset,
        "title": "New transfer", "button": "Request transfer",
    })


@login_required
def transfer_detail(request, transfer_id):
    transfer = get_object_or_404(
        Transfer.objects.select_related("from_location", "to_location", "created_by")
        .prefetch_related("lines__variant__product", "events__user"),
        pk=transfer_id,
    )
    return render(request, "inventory/transfer_detail.html",
                  {"transfer": transfer, "actions": available_actions(transfer, request.user)})


@login_required
@require_POST
def transfer_status(request, transfer_id):
    try:
        new_status = json.loads(request.body).get("status")
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    try:
        event = advance_transfer(transfer_id, new_status, request.user)
    except Transfer.DoesNotExist:
        return JsonResponse({"error": "Transfer not found."}, status=404)
    except PermissionDenied as e:
        return JsonResponse({"error": str(e) or "Not allowed."}, status=403)
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)

    transfer = event.transfer
    when = timezone.localtime(event.timestamp)
    return JsonResponse({
        "label": transfer.get_status_display(),
        "badge_class": transfer.badge_class,
        "actions": available_actions(transfer, request.user),
        "event": f"{transfer.get_status_display()} by {event.user.username} · {when:%d %b %Y, %H:%M}",
    })


# ---------- movement history ----------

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
        "form": form, "page_obj": page_obj, "querystring": params.urlencode(),
    })


# ---------- production ----------

# ---------- production ----------

@login_required
def production(request):
    current = request.GET.get("status", "")
    qs = (ProductionBatch.objects.select_related("created_by")
          .prefetch_related(
              "lines__variant__product",
              Prefetch("steps", queryset=BatchStep.objects.select_related("stage", "partner")))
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
        line_formset = LineFormSet(request.POST, prefix="lines")
        step_formset = StepFormSet(request.POST, prefix="steps")
        valid = [form.is_valid(), line_formset.is_valid(), step_formset.is_valid()]

        if all(valid):
            # if the same variant is on two rows, add them together
            wanted = {}
            for f in line_formset:
                if f.cleaned_data:
                    variant = f.cleaned_data["variant"]
                    wanted[variant] = wanted.get(variant, 0) + f.cleaned_data["quantity"]

            with transaction.atomic():
                batch = form.save(commit=False)
                batch.created_by = request.user
                batch.save()
                for variant, qty in wanted.items():
                    BatchLine.objects.create(batch=batch, variant=variant, planned_quantity=qty)
                position = 0
                for f in step_formset:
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
        line_formset = LineFormSet(prefix="lines")
        step_formset = StepFormSet(prefix="steps", initial=[
            {"stage": s.pk} for s in ProcessStage.objects.filter(in_default_route=True)])

    return render(request, "inventory/production_new.html", {
        "form": form, "line_formset": line_formset, "step_formset": step_formset})


@login_required
def batch_detail(request, batch_id):
    batch = get_object_or_404(
        ProductionBatch.objects.select_related("output_location", "created_by")
        .prefetch_related(
            "lines__variant__product",
            Prefetch("steps", queryset=BatchStep.objects.select_related(
                "stage", "partner", "sent_by", "received_by"
            ).prefetch_related(Prefetch(
                "lines", queryset=BatchStepLine.objects.select_related("batch_line__variant__product"))))),
        pk=batch_id)

    step = batch.current_step
    send_rows = []
    if step and step.status == BatchStep.Status.PENDING:
        lines = list(batch.lines.all())
        amounts = quantities_for_send(lines, list(batch.steps.all()), step)
        send_rows = [{"variant": line.variant, "quantity": amounts[line.id]} for line in lines]

    return render(request, "inventory/production_detail.html", {
        "batch": batch, "step": step, "send_rows": send_rows,
        "can_act": request.user.role in PRODUCTION_ROLES,
    })


@login_required
@require_POST
def batch_action(request, batch_id):
    try:
        data = json.loads(request.body)
        action = data.get("action")
        raw = data.get("quantities")
        quantities = {int(k): int(v) for k, v in raw.items()} if raw else None
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    try:
        advance_batch(batch_id, action, request.user, quantities)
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
             .select_related("batch", "stage", "partner")
             .prefetch_related(Prefetch(
                 "lines", queryset=BatchStepLine.objects.select_related("batch_line__variant__product")))
             .order_by("partner__name", "sent_at"))
    return render(request, "inventory/production_wip.html", {"steps": steps})