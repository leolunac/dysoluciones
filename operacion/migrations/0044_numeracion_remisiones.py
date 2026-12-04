from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("operacion", "0043_recepcion_devolucion_remision")]

    operations = [
        migrations.CreateModel(
            name="SecuenciaRemision",
            fields=[
                ("anio", models.PositiveIntegerField(primary_key=True, serialize=False)),
                ("ultimo", models.PositiveBigIntegerField(default=0)),
            ],
        ),
        migrations.AlterField(
            model_name="remisiontecnico",
            name="numero_remision",
            field=models.CharField(
                blank=True, max_length=50, unique=True,
                verbose_name="Número de remisión",
                help_text="SIGOB asigna el número automáticamente al guardar la entrega.",
            ),
        ),
    ]
