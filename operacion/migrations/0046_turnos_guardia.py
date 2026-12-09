from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("operacion", "0045_archivar_actividades_prueba"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="TurnoGuardia",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("inicio", models.DateTimeField(verbose_name="Inicio de la guardia")),
                ("fin", models.DateTimeField(verbose_name="Fin de la guardia")),
                ("activo", models.BooleanField(default=True)),
                ("creado_en", models.DateTimeField(auto_now_add=True)),
                ("cancelada_en", models.DateTimeField(blank=True, null=True)),
                ("telefono", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="guardias_telefono", to="operacion.tecnico", verbose_name="Responsable del teléfono")),
                ("atencion", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="guardias_atencion", to="operacion.tecnico", verbose_name="Técnico de atención")),
                ("creado_por", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="guardias_programadas", to=settings.AUTH_USER_MODEL)),
                ("cancelada_por", models.ForeignKey(blank=True, null=True,
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="guardias_finalizadas", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-inicio", "-pk"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(fin__gt=models.F("inicio")),
                        name="guardia_fin_despues_inicio"),
                    models.CheckConstraint(condition=~models.Q(telefono=models.F("atencion")),
                        name="guardia_dos_tecnicos_distintos"),
                ],
            },
        ),
        migrations.AddField(
            model_name="emergencia", name="guardia",
            field=models.ForeignKey(blank=True, null=True, editable=False,
                on_delete=django.db.models.deletion.PROTECT, related_name="servicios", to="operacion.turnoguardia"),
        ),
        migrations.AddField(
            model_name="emergencia", name="recibido_por_usuario",
            field=models.ForeignKey(blank=True, null=True, editable=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="llamadas_guardia_recibidas", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="emergencia", name="solicitud_guardia",
            field=models.UUIDField(blank=True, null=True, editable=False, unique=True),
        ),
    ]
