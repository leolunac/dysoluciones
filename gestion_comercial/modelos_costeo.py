"""Costeo optativo: nunca cambia las liquidaciones históricas."""
from django.conf import settings
from django.db import models


class ConfiguracionCosteo(models.Model):
    nombre = models.CharField(max_length=100)
    vigente_desde = models.DateField(unique=True)
    reglas = models.JSONField()
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-vigente_desde', '-pk']

    def __str__(self):
        return f'{self.nombre} · desde {self.vigente_desde:%d/%m/%Y}'


class CosteoServicio(models.Model):
    liquidacion = models.OneToOneField('Liquidacion', on_delete=models.PROTECT, related_name='costeo_servicio')
    informe_origen = models.OneToOneField('operacion.ActividadTecnico', on_delete=models.PROTECT)
    servicio = models.OneToOneField('operacion.Emergencia', null=True, blank=True, on_delete=models.PROTECT)
    configuracion = models.ForeignKey(ConfiguracionCosteo, on_delete=models.PROTECT)
    reglas_snapshot = models.JSONField()
    origen_snapshot = models.JSONField(default=list)
    version = models.PositiveIntegerField(default=1)
    administracion = models.DecimalField(max_digits=5, decimal_places=2)
    utilidad = models.DecimalField(max_digits=5, decimal_places=2)
    iva = models.DecimalField(max_digits=5, decimal_places=2)
    costo_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    costo_cobrable = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    valor_administracion = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    valor_utilidad = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cotizacion = models.ForeignKey('Cotizacion', on_delete=models.PROTECT, null=True, blank=True)
    cotizacion_snapshot = models.JSONField(default=dict)
    modalidad = models.CharField(max_length=15, choices=[('COSTOS', 'Base de cobro más administración y utilidad'), ('COTIZACION', 'Valor global de cotización')], default='COSTOS')
    alcance_revisado = models.BooleanField(default=False)
    observaciones_alcance = models.TextField(blank=True)


    @property
    def base_cobro_total(self):
        from decimal import Decimal
        return sum((linea.subtotal_base_cobro for linea in self.lineas.all() if linea.cobrable), Decimal('0.00'))


class LineaCosteo(models.Model):
    costeo = models.ForeignKey(CosteoServicio, on_delete=models.CASCADE, related_name='lineas')
    detalle = models.OneToOneField('DetalleLiquidacion', on_delete=models.PROTECT, related_name='linea_costeo')
    clave = models.CharField(max_length=100)
    origen = models.JSONField(default=dict)
    cantidad_real = models.DecimalField(max_digits=12, decimal_places=4)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    costo_unitario = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # NULL conserva el calculo anterior hasta que el autor guarda una nueva base.
    base_cobro_unitario = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    costo_confirmado = models.BooleanField(default=False)
    cobrable = models.BooleanField(default=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['costeo', 'clave'], name='costeo_linea_origen_unico')]
        ordering = ['pk']

    @property
    def base_unitaria_efectiva(self):
        return self.costo_unitario if self.base_cobro_unitario is None else self.base_cobro_unitario

    @property
    def subtotal_base_cobro(self):
        from decimal import Decimal, ROUND_HALF_UP
        return (self.cantidad * self.base_unitaria_efectiva).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)

    @property
    def costo(self):
        from decimal import Decimal, ROUND_HALF_UP
        return (self.cantidad * self.costo_unitario).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


class EventoCosteo(models.Model):
    costeo = models.ForeignKey(CosteoServicio, on_delete=models.PROTECT, related_name='eventos')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha = models.DateTimeField(auto_now_add=True)
    accion = models.CharField(max_length=80)
    datos = models.JSONField(default=dict)

    class Meta:
        ordering = ['-pk']
