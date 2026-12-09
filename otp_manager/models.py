from uuid import uuid4

from django.conf import settings
from django.db import models

# Create your models here.
from phonenumber_field.modelfields import PhoneNumberField


class SMSServiceTemplate_Enum(models.TextChoices):
    SIGNUP = "signup", "ثبت نام"
    AUTO_SIGNUP = "auto_signup", "ثبت نام اتوماتیک"
    LOGIN = "login", "ورود"
    CLOSESANDOGH = 'close_sandogh','بستن صندوق'
    NIGHTORDER = 'night_order','سفارش شب'
    PERSONEL_NIGHT_ORDER = 'personel_night_order','سفارش به نام پرسنل'

class SMSServiceName_Enum(models.TextChoices):
    SMS_IR = "SMS.IR", "SMS.IR"

class OTPVar_Enum(models.TextChoices):
    OTP_CODE = "CODE" , "کد یکبار مصرف"
    FIRST_NAME = "FIRST_NAME" , "نام"
    LAST_NAME = "LAST_NAME" , "نام خانوادگی"
    PHONE = "PHONE" , "شماره تماس"
    NAME = 'NAME','نام'
    VALUE = 'VALUE','مبلغ'
    CLOSE = 'CLOSE','بسته کننده'
    DOUBLE = 'DOUBLE','دوبل'
    SINGLE = 'SINGLE','دوبل'
    HAMBER = 'HAMBER','همبر'
    ORDERID = 'ORDERID','شماره سفارش'
    USER = 'USER','کاربر'
    DATE = 'DATE','تاریخ'
    AMOUNT = 'AMOUNT','مقدار'
    JOBNAME = 'JOBNAME','شغل'
    PRICE = 'PRICE','قیمت'


from django.db import models




class SMS_Service(models.Model):

    sms_panel = models.CharField(
        max_length=10,
        choices=SMSServiceName_Enum.choices
    )


    user_name = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name="نام کاربری"
    )
    password = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name="رمز عبور"
    )
    api_key = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name="کلید API"
    )
    
    line_number = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="شماره خط ارسال"
    )

    class Meta:
        verbose_name = "سرویس پیامک"
        verbose_name_plural = "سرویس‌های پیامک"

    def __str__(self):
        return f"{self.sms_panel} - {self.user_name}"





class SMS_Template(models.Model):

    name = models.CharField(
        max_length=100,
        choices=SMSServiceTemplate_Enum.choices,
        verbose_name="نوع قالب پیامک"
    )

    service = models.ForeignKey(
        SMS_Service,
        on_delete=models.CASCADE,
        related_name="templates",
        verbose_name="سرویس پیامک"
    )

    template_id = models.CharField(
        max_length=200,
        verbose_name="شناسه قالب"
    )

    class Meta:
        verbose_name = "قالب پیامک"
        verbose_name_plural = "قالب‌های پیامک"

    def __str__(self):
        return f"{self.service} - {self.get_name_display()}"
    




class SMS_Persons(models.Model):
    f_name = models.CharField(
        max_length=200,
        verbose_name="نام"
    )
    l_name = models.CharField(
        max_length=200,
        verbose_name="نام خانوادگی"
    )

    phone = models.BigIntegerField(blank=False,null=False, unique=True,verbose_name='شماره تماس')


    def __str__(self):
        return f"{self.f_name} {self.l_name} - {self.phone}"
    

class SMS_Recievers(models.Model):


    template = models.ForeignKey(
        SMS_Template,
        on_delete=models.CASCADE,
        related_name="sms_template",
        verbose_name="قالب پیامک"
    )

    persons = models.ForeignKey(
        SMS_Persons,
        on_delete=models.CASCADE,
        related_name="sms_person",
        verbose_name="دریافت کننده"
    )


class BulkSMS(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    filename = models.CharField(max_length=255)
    message = models.TextField(blank=True)
    service = models.ForeignKey(SMS_Service, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at',)


class BulkSMSRecipient(models.Model):
    class Status(models.TextChoices):
        INVALID = 'invalid', 'معیوب'
        PENDING = 'pending', 'در انتظار ارسال'
        ACCEPTED = 'accepted', 'پذیرفته‌شده توسط SMS.ir'
        BLOCKED = 'blocked', 'فهرست مسدود'
        REJECTED = 'rejected', 'ردشده توسط SMS.ir'
        UNKNOWN = 'unknown', 'وضعیت نامشخص'

    batch = models.ForeignKey(BulkSMS, on_delete=models.CASCADE, related_name='recipients')
    row_number = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    input_phone = models.CharField(max_length=100)
    phone = models.CharField(max_length=11, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    detail = models.CharField(max_length=255, blank=True)
    provider_id = models.PositiveBigIntegerField(null=True, blank=True)
    pack_id = models.CharField(max_length=64, blank=True)
    attempted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('row_number',)
        constraints = [
            models.UniqueConstraint(fields=('batch', 'row_number'), name='bulk_sms_unique_row'),
        ]
        indexes = [models.Index(fields=('batch', 'status', 'row_number'))]
