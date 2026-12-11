from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import BatchStep, ProductionBatch, StockLevel, StockMovement

@transaction.atomic
def move_stock(variant, qty, from_loc, to_loc, mtype, user, ref=""):
    if from_loc:
        level = StockLevel.objects.select_for_update().get(variant=variant, location=from_loc)
        if level.quantity < qty:
            raise ValueError("Insufficient stock")          # ← a rule, not a DB operation
        level.quantity = F("quantity") - qty
        level.save()
    if to_loc:
        level, _ = StockLevel.objects.select_for_update().get_or_create(variant=variant, location=to_loc)
        level.quantity = F("quantity") + qty
        level.save()
    StockMovement.objects.create(variant=variant, from_location=from_loc,
        to_location=to_loc, quantity=qty, type=mtype, user=user, reference=ref)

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