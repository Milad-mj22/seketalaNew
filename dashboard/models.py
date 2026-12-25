from urllib.parse import urlencode

from django.db import models


class CustomerCampaign(models.Model):
    batch = models.OneToOneField('otp_manager.BulkSMS', on_delete=models.CASCADE)
    filters = models.JSONField()

    @property
    def filter_query(self):
        return urlencode(self.filters)
