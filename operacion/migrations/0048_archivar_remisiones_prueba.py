from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('operacion', '0047_retiros_accesorios_guardia'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(model_name='remisiontecnico', name='archivada_prueba_en',
            field=models.DateTimeField(null=True, blank=True, editable=False, db_index=True,
                help_text='Fecha de archivo de esta remisión identificada como prueba.')),
        migrations.AddField(model_name='remisiontecnico', name='archivada_prueba_por',
            field=models.ForeignKey(null=True, blank=True, editable=False,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='remisiones_prueba_archivadas', to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name='remisiontecnico', name='motivo_archivo_prueba',
            field=models.TextField(blank=True, editable=False)),
    ]
