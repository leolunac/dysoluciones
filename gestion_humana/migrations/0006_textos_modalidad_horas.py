from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('gestion_humana', '0005_revision_horas_tecnico')]
    operations = [migrations.AlterField(
        model_name='revisionhorastecnico', name='contexto',
        field=models.CharField(max_length=10, choices=[
            ('CONTINUA', 'Horario extendido'), ('LLAMADO', 'Emergencia')]),
    )]
