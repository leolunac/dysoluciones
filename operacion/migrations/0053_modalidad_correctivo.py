from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('operacion', '0052_programacion_mensual_sin_tecnico')]
    operations = [migrations.AddField(model_name='actividadtecnico', name='modalidad_correctivo',
        field=models.CharField(blank=True, default='', max_length=10,
            choices=[('NORMAL', 'Normal'), ('EMERGENCIA', 'Emergencia'), ('EXTENDIDO', 'Horario extendido')],
            verbose_name='Modalidad reportada del correctivo',
            help_text='Declaración del técnico, sujeta a verificación para pago.'))]
