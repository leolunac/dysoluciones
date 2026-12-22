from django.conf import settings
from django.db import models


class ControlPagoHoras(models.Model):
    actividad = models.OneToOneField('operacion.ActividadTecnico', on_delete=models.PROTECT,
                                     related_name='control_pago_horas')
    revision = models.ForeignKey('gestion_humana.RevisionHorasTecnico', on_delete=models.PROTECT)
    estado = models.CharField(max_length=10, choices=[('APROBADO','Aprobado'),('PAGADO','Pagado'),('ANULADO','Aprobación anulada')])
    valor = models.DecimalField(max_digits=18, decimal_places=2)
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    aprobado_en = models.DateTimeField()
    fecha_pago = models.DateField(null=True,blank=True)
    referencia_pago = models.CharField(max_length=200,blank=True)
    pagado_por = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    registrado_pago_en = models.DateTimeField(null=True,blank=True)

    class Meta:
        permissions = [('gestionar_pagos_horas','Puede aprobar y registrar pagos de horario extendido')]


class EventoPagoHoras(models.Model):
    control = models.ForeignKey(ControlPagoHoras,on_delete=models.PROTECT,related_name='eventos')
    revision = models.ForeignKey('gestion_humana.RevisionHorasTecnico',on_delete=models.PROTECT)
    accion = models.CharField(max_length=10,choices=[('APROBAR','Aprobar'),('PAGAR','Registrar pago'),('ANULAR','Anular aprobación')])
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    creado = models.DateTimeField(auto_now_add=True)
    detalle = models.JSONField()

    class Meta:
        ordering = ['-pk']
