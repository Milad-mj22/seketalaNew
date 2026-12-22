from secrets import token_urlsafe
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from attendance.models import Device
from attendance.protocol import token_digest


class Command(BaseCommand):
    help = "Issue a bearer token for an attendance device."

    def add_arguments(self, parser):
        parser.add_argument("device_uuid", type=UUID)
        parser.add_argument("--rotate", action="store_true", help="Replace the device's existing token.")

    def handle(self, *args, device_uuid, rotate, **options):
        token = token_urlsafe(32)
        digest = token_digest(token)
        try:
            with transaction.atomic(durable=True):
                updated = rotate and Device.objects.filter(id=device_uuid).update(token_digest=digest)
                if not updated:
                    Device.objects.create(id=device_uuid, token_digest=digest)
        except IntegrityError as error:
            if not rotate and Device.objects.filter(id=device_uuid).exists():
                raise CommandError("This device already has a token. Use --rotate to replace it.") from error
            raise
        self.stdout.write(token)
