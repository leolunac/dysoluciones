from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('operacion', '0042_tecnico_foto'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.CreateModel(
        name='RecepcionDevolucionRemision',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('cantidad', models.DecimalField(decimal_places=2, max_digits=10)),
            ('cantidad_acumulada', models.DecimalField(decimal_places=2, max_digits=10)),
            ('recibido_en', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ('observaciones', models.TextField(blank=True)),
            ('detalle', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recepciones', to='operacion.detalleremision')),
            ('recibido_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='devoluciones_remision_recibidas', to=settings.AUTH_USER_MODEL)),
        ],
        options={
            'ordering': ['-recibido_en', '-pk'],
            'constraints': [
                models.UniqueConstraint(fields=('detalle', 'cantidad_acumulada'), name='recepcion_remision_acumulada_unica'),
                models.CheckConstraint(condition=models.Q(cantidad__gt=0), name='recepcion_remision_cantidad_positiva'),
                models.CheckConstraint(condition=models.Q(cantidad_acumulada__gte=models.F('cantidad')), name='recepcion_remision_acumulada_valida'),
            ],
        },
    )]
