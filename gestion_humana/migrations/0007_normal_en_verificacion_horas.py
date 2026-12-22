from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('gestion_humana', '0006_textos_modalidad_horas')]
    operations = [migrations.AlterField(
        model_name='revisionhorastecnico', name='contexto',
        field=models.CharField(max_length=10, choices=[
            ('NORMAL', 'Normal'), ('CONTINUA', 'Horario extendido'), ('LLAMADO', 'Emergencia')]),
    )]
