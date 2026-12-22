import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from attendance.models import AttendanceRecord, Device, EmployeeName
from attendance.protocol import DIGEST_PATTERN, parse_timestamp, parse_uuid


class Command(BaseCommand):
    help = "Import devices, attendance records and employee names from a read-only Flask SQLite database."

    def add_arguments(self, parser):
        parser.add_argument("sqlite_path", type=Path)

    def handle(self, *args, sqlite_path, **options):
        uri = sqlite_path.resolve().as_uri() + "?mode=ro"
        counts = Counter()
        try:
            with closing(sqlite3.connect(uri, uri=True)) as source, transaction.atomic(durable=True):
                source.execute("BEGIN")
                for device_id, digest in source.execute("SELECT id, token_digest FROM devices"):
                    if not isinstance(digest, str) or not DIGEST_PATTERN.fullmatch(digest):
                        raise CommandError(f"Invalid source token digest for device {device_id}.")
                    device, created = Device.objects.get_or_create(
                        id=parse_uuid(device_id), defaults={"token_digest": digest}
                    )
                    self.count(counts, "devices", device.id, created, device.token_digest == digest)

                for record_id, device_id, employee_id, timestamp in source.execute(
                    "SELECT id, device_id, employee_id, occurred_at FROM attendance"
                ):
                    fields = {
                        "device_id": parse_uuid(device_id),
                        "employee_id": parse_uuid(employee_id),
                        "occurred_at": parse_timestamp(timestamp),
                    }
                    record, created = AttendanceRecord.objects.get_or_create(id=parse_uuid(record_id), defaults=fields)
                    self.count(counts, "attendance", record.id, created, created or record.matches(**fields))

                for employee_id, name in source.execute("SELECT employee_id, display_name FROM employee_names"):
                    if not isinstance(name, str) or len(name) > 80:
                        raise CommandError(f"Invalid source display name for employee {employee_id}.")
                    employee, created = EmployeeName.objects.get_or_create(
                        employee_id=parse_uuid(employee_id), defaults={"display_name": name}
                    )
                    self.count(counts, "employee_names", employee.pk, created, employee.display_name == name)
        except (sqlite3.Error, ValueError) as error:
            raise CommandError(f"Could not import Flask attendance database: {error}") from error

        for table in ("devices", "attendance", "employee_names"):
            added, unchanged, conflicts = (counts[table, result] for result in ("added", "unchanged", "conflicts"))
            self.stdout.write(f"{table}: {added} added, {unchanged} unchanged, {conflicts} conflicts")

    def count(self, counts, table, row_id, created, matches):
        if created:
            result = "added"
        elif matches:
            result = "unchanged"
        else:
            result = "conflicts"
            self.stderr.write(f"Conflict in {table} for {row_id}. Kept the Django row.")
        counts[table, result] += 1
