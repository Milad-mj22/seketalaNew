from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('DataAnalysis', '0015_alter_fooditems_sepdar_code')]

    operations = [
        migrations.AddIndex(
            model_name='invoice',
            index=models.Index(fields=['created_at'], name='sales_invoice_created_idx'),
        ),
    ]
