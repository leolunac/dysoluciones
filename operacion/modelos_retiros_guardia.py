import uuid
from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class RetiroAccesoriosGuardia(models.Model):
    ESTADOS = [('PENDIENTE', 'Retiro registrado; pendiente de revisión'),
               ('REVISADO', 'Revisado por coordinación')]
    solicitud = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    huella = models.CharField(max_length=64, editable=False)
    guardia = models.ForeignKey('operacion.TurnoGuardia', on_delete=models.PROTECT, related_name='retiros_accesorios')
    servicio = models.ForeignKey('operacion.Emergencia', on_delete=models.PROTECT, related_name='retiros_guardia')
    remision = models.OneToOneField('operacion.RemisionTecnico', on_delete=models.PROTECT, related_name='retiro_guardia')
    estado = models.CharField(max_length=15, choices=ESTADOS, default='PENDIENTE', db_index=True)
    observaciones = models.TextField(blank=True)
    retirado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='retiros_guardia_registrados')
    retirado_en = models.DateTimeField(auto_now_add=True)
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='retiros_guardia_revisados')
    revisado_en = models.DateTimeField(null=True, blank=True)
    observacion_revision = models.TextField(blank=True)

    class Meta:
        ordering = ['-retirado_en', '-pk']
        constraints = [models.CheckConstraint(
            condition=(models.Q(estado='PENDIENTE', revisado_por__isnull=True, revisado_en__isnull=True)
                | models.Q(estado='REVISADO', revisado_por__isnull=False, revisado_en__isnull=False)),
            name='retiro_guardia_revision_coherente',
        )]

    def __str__(self):
        return f'Retiro de guardia #{self.pk}'


class DetalleRetiroGuardia(models.Model):
    retiro = models.ForeignKey(RetiroAccesoriosGuardia, on_delete=models.PROTECT, related_name='detalles')
    producto = models.ForeignKey('inventario.ProductoInventario', on_delete=models.PROTECT)
    codigo = models.CharField(max_length=50)
    descripcion = models.CharField(max_length=250)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        ordering = ['producto_id']
        constraints = [models.UniqueConstraint(fields=['retiro', 'producto'], name='retiro_guardia_producto_unico'),
            models.CheckConstraint(condition=models.Q(cantidad__gt=0), name='retiro_guardia_cantidad_positiva')]
