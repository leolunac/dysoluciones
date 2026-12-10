from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gestion_comercial", "0015_cotizacion_es_prueba")]
    operations = [
        migrations.AddField(
            model_name="liquidacion",
            name="es_prueba",
            field=models.BooleanField(
                default=False, editable=False, db_index=True,
                help_text="Liquidación de prueba excluida del panel y del consolidado comercial.",
            ),
        ),
    ]
