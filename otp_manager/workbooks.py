import re
from zipfile import BadZipFile, ZipFile

import phonenumbers
from django.core.exceptions import ValidationError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .forms import iranian_mobile
from .models import BulkSMSRecipient


NAME_HEADERS = {
    'نام', 'نام و نام خانوادگی', 'نام نام خانوادگی', 'نام کامل', 'نام مشتری', 'نام گیرنده',
    'name', 'full name', 'fullname',
}
PHONE_HEADERS = {
    'شماره همراه', 'شماره موبایل', 'موبایل', 'تلفن همراه', 'شماره تلفن همراه', 'شماره تماس',
    'تلفن', 'شماره', 'mobile', 'phone', 'phone number', 'mobile number',
}
MAX_WORKBOOK_ROWS = 5000


def header_text(value):
    return ' '.join(value.lower().translate(str.maketrans('يك_\u200c', 'یک  ')).split())


def workbook_mobile(text):
    if not re.fullmatch(r'\+?[\d\s().-]+', text):
        raise ValidationError('شماره موبایل معتبر نیست.')
    digits = phonenumbers.normalize_digits_only(text)
    if digits.startswith('98') and len(digits) == 12:
        text = f'+{digits}'
    try:
        phone = phonenumbers.parse(text, 'IR')
    except phonenumbers.NumberParseException as exc:
        raise ValidationError('شماره موبایل معتبر نیست.') from exc
    if phone.extension or not phonenumbers.is_valid_number(phone):
        raise ValidationError('شماره موبایل معتبر نیست.')
    return iranian_mobile(phone)


def read_sms_workbook(upload):
    try:
        with ZipFile(upload) as archive:
            if sum(item.file_size for item in archive.infolist()) > 60 * 1024 * 1024:
                raise ValidationError('حجم محتوای فایل اکسل بیش از حد مجاز است.')
        upload.seek(0)
        workbook = load_workbook(upload, read_only=True, data_only=True, keep_links=False)
        try:
            return read_recipient_rows(workbook.worksheets[0])
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, SyntaxError, IndexError) as exc:
        raise ValidationError('فایل اکسل قابل خواندن نیست.') from exc


def read_recipient_rows(sheet):
    sheet.reset_dimensions()
    recipients = []
    seen = set()
    columns = None
    for row_number, values in enumerate(sheet.iter_rows(max_col=2, values_only=True), start=1):
        if row_number > MAX_WORKBOOK_ROWS + 1:
            raise ValidationError('فایل باید حداکثر ۵٬۰۰۰ ردیف مخاطب داشته باشد.')
        values = tuple('' if value is None else str(value).strip() for value in values)
        if not any(values):
            continue
        if columns is None:
            first, second = map(header_text, values)
            if first in NAME_HEADERS and second in PHONE_HEADERS:
                columns = (0, 1)
                continue
            if first in PHONE_HEADERS and second in NAME_HEADERS:
                columns = (1, 0)
                continue
            columns = (0, 1)

        name, raw_phone = (values[index] for index in columns)
        if len(recipients) == MAX_WORKBOOK_ROWS:
            raise ValidationError('فایل باید حداکثر ۵٬۰۰۰ ردیف مخاطب داشته باشد.')
        row = BulkSMSRecipient(
            row_number=row_number,
            name=name[:200],
            input_phone=raw_phone[:100],
            status=BulkSMSRecipient.Status.INVALID,
        )
        problems = []
        if not name or len(name) > 200:
            problems.append('نام خالی است یا بیش از ۲۰۰ نویسه دارد.')
        try:
            if len(raw_phone) > 100:
                raise ValidationError('شماره موبایل معتبر نیست.')
            row.phone = workbook_mobile(raw_phone)
        except ValidationError as exc:
            problems.extend(exc.messages)
        if not problems:
            if row.phone in seen:
                problems.append('این شماره در ردیف دیگری ثبت شده است.')
            else:
                seen.add(row.phone)
                row.status = BulkSMSRecipient.Status.PENDING
        row.detail = ' '.join(problems)
        recipients.append(row)
    if not recipients:
        raise ValidationError('در برگهٔ اول فایل، ردیف مخاطب پیدا نشد.')
    return recipients
