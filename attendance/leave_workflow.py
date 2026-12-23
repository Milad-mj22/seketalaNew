from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from .leave_quota import validate_leave_quota
from .models import LeaveRequest, LeaveRole, LeaveStep, LeaveWorkflowAssignment


class UnavailableWorkflow(Exception):
    pass


def advance(leave):
    status = LeaveStep.Status
    waiting = leave.steps.filter(status=status.QUEUED)
    remaining_layers = list(waiting.order_by("layer").values_list("layer", flat=True).distinct())
    reached_at = timezone.now()
    for layer in remaining_layers:
        steps = waiting.filter(layer=layer)
        steps.filter(role=LeaveRole.OBSERVER).update(status=status.DELIVERED, reached_at=reached_at)
        if steps.filter(role=LeaveRole.APPROVER).update(status=status.PENDING, reached_at=reached_at):
            return
    LeaveRequest.objects.filter(pk=leave.pk).update(status=LeaveRequest.Status.APPROVED)


def submit_leave(owner, *, submission_id, **details):
    try:
        with transaction.atomic():
            # Lock submissions for this owner. On SQLite, the insert takes the write lock.
            if connection.features.has_select_for_update:
                get_user_model().objects.select_for_update().get(pk=owner.pk)
            leave = LeaveRequest.objects.create(pk=submission_id, owner=owner, **details)
            assignments = list(LeaveWorkflowAssignment.objects.filter(
                workflow__leave_type=leave.leave_type, workflow__enabled=True,
            ).select_related("assignee"))
            if not any(item.role == LeaveRole.APPROVER for item in assignments):
                raise UnavailableWorkflow("گردش تأیید برای این نوع مرخصی هنوز فعال نشده است.")
            if any(not item.assignee.is_active for item in assignments):
                raise UnavailableWorkflow("حساب یکی از مسئولان گردش غیرفعال است. با مدیر سامانه تماس بگیرید.")

            validate_leave_quota(leave)
            LeaveStep.objects.bulk_create([
                LeaveStep(
                    leave=leave, layer=item.layer, assignee=item.assignee, role=item.role,
                    assignee_label=item.assignee.get_full_name() or item.assignee.get_username(),
                )
                for item in assignments
            ])
            advance(leave)
            return leave
    except IntegrityError:
        existing = LeaveRequest.objects.filter(pk=submission_id).first()
        if existing and existing.owner_id == owner.pk:
            return existing
        if existing:
            raise UnavailableWorkflow("شناسهٔ این فرم قابل استفاده نیست. فرم را دوباره باز کنید.") from None
        raise


@transaction.atomic
def delete_pending_leave(leave, *, owner):
    pending = LeaveRequest.Status.PENDING
    requests = LeaveRequest.objects.filter(pk=leave.pk, owner=owner, status=pending)
    # Take the same write lock as decide_leave before cascading the deletion.
    if not requests.update(status=pending):
        return False
    requests.delete()
    return True


@transaction.atomic
def decide_leave(leave, *, step_id, user, decision):
    status = LeaveStep.Status
    pending = LeaveRequest.Status.PENDING
    # Serialize decisions for the same request, including on SQLite.
    locked = LeaveRequest.objects.filter(pk=leave.pk, status=pending).update(status=pending)
    if not locked:
        return False

    pending_steps = leave.steps.filter(status=status.PENDING)
    updated = pending_steps.filter(pk=step_id, assignee=user, role=LeaveRole.APPROVER).update(
        status=decision, decided_at=timezone.now(),
    )
    if not updated:
        return False

    if decision == LeaveRequest.Status.REJECTED:
        leave.steps.filter(status__in=[status.PENDING, status.QUEUED]).update(status=status.SKIPPED)
        LeaveRequest.objects.filter(pk=leave.pk).update(status=LeaveRequest.Status.REJECTED)
    elif not pending_steps.exists():
        advance(leave)
    return True
