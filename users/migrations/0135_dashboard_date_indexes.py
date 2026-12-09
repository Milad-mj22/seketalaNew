from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('users', '0134_alter_foodrawmaterial_created_at_and_more')]

    operations = [
        migrations.AddIndex(
            model_name='buyer',
            index=models.Index(fields=['created_date'], name='buyer_created_date_idx'),
        ),
        migrations.AddIndex(
            model_name='buyeractivity',
            index=models.Index(fields=['timestamp'], name='buyeractivity_timestamp_idx'),
        ),
    ]
