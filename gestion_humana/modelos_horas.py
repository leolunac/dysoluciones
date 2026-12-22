"""Revisiones separadas del informe técnico y del costeo comercial."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class RevisionHorasTecnico(models.Model):
    actividad = models.ForeignKey('operacion.ActividadTecnico', on_delete=models.PROTECT,
                                  related_name='revisiones_horas_pago')
    version = models.PositiveIntegerField()
    entrada_verificada = models.DateTimeField()
    salida_verificada = models.DateTimeField()
    contexto = models.CharField(max_length=10, choices=[
        ('NORMAL', 'Normal'), ('CONTINUA', 'Horario extendido'), ('LLAMADO', 'Emergencia')])
    motivo = models.TextField()
    verificacion = models.TextField(help_text='Nombre o referencia de portería y medio de verificación.')
    reporte_original = models.JSONField()
    clasificacion = models.JSONField()
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version']
        constraints = [models.UniqueConstraint(fields=['actividad', 'version'],
                                               name='revision_horas_actividad_version_unica')]
        permissions = [('revisar_horas_tecnicos', 'Puede verificar horas de técnicos para pago')]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Una revisión guardada se conserva. Registre una nueva revisión.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('El historial de verificación se conserva.')
