from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("operacion", "0044_numeracion_remisiones"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name="actividadtecnico", name="archivada_prueba_en",
            field=models.DateTimeField(
                null=True, blank=True, editable=False, db_index=True,
                help_text="Fecha de archivo de una actividad identificada como prueba.",
            ),
        ),
        migrations.AddField(
            model_name="actividadtecnico", name="archivada_prueba_por",
            field=models.ForeignKey(
                null=True, blank=True, editable=False,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="actividades_prueba_archivadas", to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
