from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (
    BatchStep, Location, ProductionBatch, StockLevel, StockMovement,
    Transfer, TransferEvent,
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


# ---------- production batches ----------

PRODUCTION_ROLES = {"ADMIN", "WAREHOUSE"}


@transaction.atomic
def advance_batch(batch_id, action, user, quantity=None):
    batch = ProductionBatch.objects.select_for_update().get(pk=batch_id)

    if user.role not in PRODUCTION_ROLES:
        raise PermissionDenied("Your role can't do this.")
    if batch.status != ProductionBatch.Status.IN_PROGRESS:
        raise ValueError("This batch is already closed.")

    if action == "cancel":
        batch.status = ProductionBatch.Status.CANCELLED
        batch.save(update_fields=["status"])
        return batch

    steps = list(batch.steps.order_by("order"))
    step = next((s for s in steps if s.status != BatchStep.Status.DONE), None)
    if step is None:
        raise ValueError("This batch has no steps left.")

    if action == "send":
        if step.status != BatchStep.Status.PENDING:
            raise ValueError("This step has already been sent.")
        index = steps.index(step)
        step.quantity_sent = steps[index - 1].quantity_returned if index else batch.planned_quantity
        step.status = BatchStep.Status.IN_PROGRESS
        step.sent_at = timezone.now()
        step.sent_by = user
        step.save()

    elif action == "receive":
        if step.status != BatchStep.Status.IN_PROGRESS:
            raise ValueError("Send this step out first.")
        if quantity is None or not 1 <= quantity <= step.quantity_sent:
            raise ValueError(f"Enter a quantity between 1 and {step.quantity_sent}.")
        step.quantity_returned = quantity
        step.status = BatchStep.Status.DONE
        step.returned_at = timezone.now()
        step.received_by = user
        step.save()

        if step == steps[-1]:
            batch.status = ProductionBatch.Status.COMPLETED
            batch.completed_quantity = quantity
            batch.save(update_fields=["status", "completed_quantity"])
            move_stock(batch.variant, quantity, None, batch.output_location,
                       StockMovement.Type.PRODUCTION_OUTPUT, user, ref=f"Batch #{batch.pk}")
    else:
        raise ValueError("Unknown action.")

    return batch