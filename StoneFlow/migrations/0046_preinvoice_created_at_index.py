from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('StoneFlow', '0045_preinvoice_is_sell')]

    operations = [
        migrations.AddIndex(
            model_name='preinvoice',
            index=models.Index(fields=['created_at'], name='preinvoice_created_at_idx'),
        ),
    ]
