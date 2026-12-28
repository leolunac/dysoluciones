import django.db.models.deletion
from django.conf import settings
from django.db import migrations,models
import gestion_humana.parametros_liquidacion


class Migration(migrations.Migration):
    dependencies=[('gestion_humana','0009_tarifa_auxilio_transporte'),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name='ParametrosLiquidacion',fields=[
        ('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),
        ('vigencia',models.DateField()),
        ('reglas',models.JSONField(validators=[gestion_humana.parametros_liquidacion.validar_reglas])),
        ('motivo',models.CharField(max_length=1000)),
        ('creado',models.DateTimeField(auto_now_add=True)),
        ('creado_por',models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to=settings.AUTH_USER_MODEL)),
    ],options={'ordering':['-vigencia','-pk']})]
