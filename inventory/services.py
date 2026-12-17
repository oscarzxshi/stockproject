from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (
    BatchStep, BatchStepLine, Location, ProductionBatch, StockLevel, StockMovement,
    SaleOrder, SaleOrderEvent, Transfer, TransferEvent,
)


# ---------- the stock engine ----------

@transaction.atomic
def move_stock(variant, qty, from_loc, to_loc, mtype, user, ref=""):
    if qty is None or qty <= 0:
        raise ValueError("Quantity must be greater than zero.")
    if from_loc is None and to_loc is None:
        raise ValueError("A movement needs a source or a destination.")

    if from_loc:
        level = StockLevel.objects.select_for_update().get(variant=variant, location=from_loc)
        if level.quantity < qty:
            raise ValueError(f"Only {level.quantity} in stock.")
        level.quantity = F("quantity") - qty
        level.save()
    if to_loc:
        level, _ = StockLevel.objects.select_for_update().get_or_create(
            variant=variant, location=to_loc, defaults={"quantity": 0})
        level.quantity = F("quantity") + qty
        level.save()

    return StockMovement.objects.create(
        variant=variant, from_location=from_loc, to_location=to_loc,
        quantity=qty, type=mtype, user=user, reference=ref)


# ---------- staged transfers ----------

def wanted_quantities(formset):
    """Total quantity asked for per variant, in case an item is on two rows."""
    wanted = {}
    for f in formset:
        if f.cleaned_data:
            variant = f.cleaned_data["variant"]
            wanted[variant] = wanted.get(variant, 0) + f.cleaned_data["quantity"]
    return wanted


def stock_shortages(location, wanted):
    """Messages for every item that has less stock at `location` than asked for."""
    problems = []
    for variant, qty in wanted.items():
        have = (StockLevel.objects.filter(variant=variant, location=location)
                .values_list("quantity", flat=True).first() or 0)
        if qty > have:
            problems.append(f"{variant}: asked for {qty}, only {have} at {location}.")
    return problems


TRANSITIONS = {
    "REQUESTED": ["PICKED", "CANCELLED"],
    "PICKED": ["IN_TRANSIT", "CANCELLED"],
    "IN_TRANSIT": ["RECEIVED"],
    "RECEIVED": [],
    "CANCELLED": [],
}

ALLOWED_ROLES = {
    "PICKED": {"ADMIN", "WAREHOUSE"},
    "IN_TRANSIT": {"ADMIN", "WAREHOUSE"},
    "RECEIVED": {"ADMIN", "SHOP"},
    "CANCELLED": {"ADMIN", "WAREHOUSE"},
}

ACTION_LABELS = {
    "PICKED": "Mark as picked", "IN_TRANSIT": "Dispatch",
    "RECEIVED": "Confirm received", "CANCELLED": "Cancel transfer",
}


def get_transit_location():
    location, _ = Location.objects.get_or_create(is_transit=True, defaults={"name": "In transit"})
    return location


def available_actions(transfer, user):
    return [
        {"status": s, "label": ACTION_LABELS[s]}
        for s in TRANSITIONS[transfer.status]
        if user.role in ALLOWED_ROLES[s]
    ]


def _move_lines(transfer, source, destination, user, verb):
    for line in transfer.lines.select_related("variant__product"):
        try:
            move_stock(line.variant, line.quantity, source, destination,
                       StockMovement.Type.TRANSFER, user, ref=f"Transfer #{transfer.pk} {verb}")
        except StockLevel.DoesNotExist:
            raise ValueError(f"{line.variant}: no stock at {source}.")
        except ValueError as e:
            raise ValueError(f"{line.variant}: {e}")


@transaction.atomic
def advance_transfer(transfer_id, new_status, user):
    transfer = Transfer.objects.select_for_update().get(pk=transfer_id)

    if new_status not in TRANSITIONS[transfer.status]:
        raise ValueError(f"A {transfer.get_status_display().lower()} transfer can't be moved to {new_status}.")
    if user.role not in ALLOWED_ROLES[new_status]:
        raise PermissionDenied("Your role can't do this step.")

    if new_status == "IN_TRANSIT":
        _move_lines(transfer, transfer.from_location, get_transit_location(), user, "dispatched")
    elif new_status == "RECEIVED":
        _move_lines(transfer, get_transit_location(), transfer.to_location, user, "received")

    transfer.status = new_status
    transfer.save(update_fields=["status"])
    return TransferEvent.objects.create(transfer=transfer, status=new_status, user=user)

# ---------- sale orders ----------
# Stock only leaves when the goods physically go: handed to the carrier, or collected.

SALE_TRANSITIONS = {
    "DELIVERY": {
        "PENDING": ["PICKED", "CANCELLED"],
        "PICKED": ["DISPATCHED", "CANCELLED"],
        "DISPATCHED": ["DELIVERED"],
        "DELIVERED": [],
        "CANCELLED": [],
    },
    "PICKUP": {
        "PENDING": ["PICKED", "CANCELLED"],
        "PICKED": ["COLLECTED", "CANCELLED"],
        "COLLECTED": [],
        "CANCELLED": [],
    },
}

SALE_ROLES = {
    "PICKED": {"ADMIN", "WAREHOUSE", "SHOP"},
    "DISPATCHED": {"ADMIN", "WAREHOUSE"},
    "DELIVERED": {"ADMIN", "WAREHOUSE", "SHOP"},
    "COLLECTED": {"ADMIN", "WAREHOUSE", "SHOP"},
    "CANCELLED": {"ADMIN", "WAREHOUSE", "SHOP"},
}

SALE_ACTION_LABELS = {
    "PICKED": "Mark as picked", "DISPATCHED": "Hand to carrier",
    "DELIVERED": "Confirm delivered", "COLLECTED": "Confirm collected",
    "CANCELLED": "Cancel order",
}


def sale_actions(order, user):
    return [
        {"status": s, "label": SALE_ACTION_LABELS[s]}
        for s in SALE_TRANSITIONS[order.method][order.status]
        if user.role in SALE_ROLES[s]
    ]


@transaction.atomic
def advance_sale_order(order_id, new_status, user, carrier_name="", tracking_number=""):
    order = SaleOrder.objects.select_for_update().get(pk=order_id)

    if new_status not in SALE_TRANSITIONS[order.method].get(order.status, []):
        raise ValueError(
            f"A {order.get_status_display().lower()} order can't be moved to {new_status}.")
    if user.role not in SALE_ROLES[new_status]:
        raise PermissionDenied("Your role can't do this step.")

    fields = ["status"]
    if new_status == "DISPATCHED":
        carrier_name = (carrier_name or "").strip()
        if not carrier_name:
            raise ValueError("Enter the carrier's name before handing the goods over.")
        order.carrier_name = carrier_name
        order.tracking_number = (tracking_number or "").strip()
        fields += ["carrier_name", "tracking_number"]

    if new_status in ("DISPATCHED", "COLLECTED"):
        verb = "dispatched" if new_status == "DISPATCHED" else "collected"
        for line in order.lines.select_related("variant__product"):
            try:
                move_stock(line.variant, line.quantity, order.from_location, None,
                           StockMovement.Type.SALE, user, ref=f"Sale #{order.pk} {verb}")
            except StockLevel.DoesNotExist:
                raise ValueError(f"{line.variant}: no stock at {order.from_location}.")
            except ValueError as e:
                raise ValueError(f"{line.variant}: {e}")

    order.status = new_status
    order.save(update_fields=fields)
    return SaleOrderEvent.objects.create(order=order, status=new_status, user=user)


# ---------- production batches ----------

PRODUCTION_ROLES = {"ADMIN", "WAREHOUSE"}


def quantities_for_send(batch_lines, steps, step):
    """How many of each variant go out with this step: {batch_line_id: quantity}."""
    index = steps.index(step)
    if index == 0:
        return {line.id: line.planned_quantity for line in batch_lines}
    returned = {sl.batch_line_id: sl.quantity_returned for sl in steps[index - 1].lines.all()}
    return {line.id: returned.get(line.id) or 0 for line in batch_lines}


@transaction.atomic
def advance_batch(batch_id, action, user, quantities=None):
    batch = ProductionBatch.objects.select_for_update().get(pk=batch_id)

    if user.role not in PRODUCTION_ROLES:
        raise PermissionDenied("Your role can't do this.")
    if batch.status != ProductionBatch.Status.IN_PROGRESS:
        raise ValueError("This batch is already closed.")

    if action == "cancel":
        batch.status = ProductionBatch.Status.CANCELLED
        batch.save(update_fields=["status"])
        return batch

    batch_lines = list(batch.lines.select_related("variant__product"))
    steps = list(batch.steps.order_by("order"))
    step = next((s for s in steps if s.status != BatchStep.Status.DONE), None)
    if step is None:
        raise ValueError("This batch has no steps left.")

    if action == "send":
        if step.status != BatchStep.Status.PENDING:
            raise ValueError("This step has already been sent.")
        to_send = quantities_for_send(batch_lines, steps, step)
        if sum(to_send.values()) < 1:
            raise ValueError("There is nothing left to send.")
        for line in batch_lines:
            BatchStepLine.objects.create(step=step, batch_line=line, quantity_sent=to_send[line.id])
        step.status = BatchStep.Status.IN_PROGRESS
        step.sent_at = timezone.now()
        step.sent_by = user
        step.save()

    elif action == "receive":
        if step.status != BatchStep.Status.IN_PROGRESS:
            raise ValueError("Send this step out first.")
        quantities = quantities or {}
        step_lines = list(step.lines.select_related("batch_line__variant__product"))

        total = 0
        for sl in step_lines:
            q = quantities.get(sl.batch_line_id)
            if q is None or not 0 <= q <= sl.quantity_sent:
                raise ValueError(f"{sl.batch_line.variant}: enter a number from 0 to {sl.quantity_sent}.")
            sl.quantity_returned = q
            total += q
        if total < 1:
            raise ValueError("At least one piece must come back. Cancel the batch if everything was lost.")

        BatchStepLine.objects.bulk_update(step_lines, ["quantity_returned"])
        step.status = BatchStep.Status.DONE
        step.returned_at = timezone.now()
        step.received_by = user
        step.save()

        if step == steps[-1]:
            batch.status = ProductionBatch.Status.COMPLETED
            batch.save(update_fields=["status"])
            for sl in step_lines:
                sl.batch_line.completed_quantity = sl.quantity_returned
                sl.batch_line.save(update_fields=["completed_quantity"])
                if sl.quantity_returned:
                    move_stock(sl.batch_line.variant, sl.quantity_returned, None, batch.output_location,
                               StockMovement.Type.PRODUCTION_OUTPUT, user, ref=f"Batch #{batch.pk}")
    else:
        raise ValueError("Unknown action.")

    return batch