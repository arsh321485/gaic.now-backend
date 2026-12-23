from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('teams_bot', '0012_copy_into_tables'),
    ]

    operations = [
        migrations.AddField(
            model_name='teamsworkspace',
            name='app_version',
            field=models.CharField(blank=True, default='', max_length=20),
        ),
        migrations.AddField(
            model_name='teamsworkspace',
            name='app_update',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
