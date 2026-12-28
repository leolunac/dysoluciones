"""Versiones autorizadas por Gerencia; jamás se modifican liquidaciones guardadas."""
from decimal import Decimal
from datetime import time
from django.conf import settings
from django.db import models,transaction
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError,PermissionDenied
from .auxilio_transporte import es_gerencia

INICIALES=dict(hora_semana='10000',hora_sabado_dia='12000',hora_especial='14000',
    minimo_emergencia=120,auxilio='10000',emergencias_por_auxilio=2,divisor='210',
    factor_diurno='1.25',factor_nocturno='1.90',factor_sabado='1.90',
    factor_domingo_festivo=None,inicio_nocturno='20:00',cambio_sabado='18:00',
    inicio_normal='07:00',fin_lunes_jueves='16:30',fin_viernes='16:00',festivos=[])


def validar_reglas(r):
    if set(r)!=set(INICIALES):raise ValidationError('Complete todos los parámetros de liquidación.')
    for k in ('hora_semana','hora_sabado_dia','hora_especial','auxilio','divisor','factor_diurno','factor_nocturno','factor_sabado','factor_domingo_festivo'):
        if k=='factor_domingo_festivo' and r[k] is None:continue
        try:
            v=Decimal(str(r[k]))
            if not v.is_finite() or v<=0:raise ValueError()
        except Exception as exc:raise ValidationError(f'Valor positivo requerido: {k}.') from exc
    for k in ('minimo_emergencia','emergencias_por_auxilio'):
        if type(r[k]) is not int or r[k]<1 or r[k]>(1440 if k=='minimo_emergencia' else 100):
            raise ValidationError('Revise el mínimo de minutos y las emergencias por auxilio.')
    try:
        horas={k:time.fromisoformat(r[k]) for k in ('inicio_nocturno','cambio_sabado','inicio_normal','fin_lunes_jueves','fin_viernes')}
        if any(t.second or t.microsecond for t in horas.values()):raise ValueError()
        if not horas['inicio_normal']<min(horas['fin_lunes_jueves'],horas['fin_viernes']) or horas['inicio_nocturno']<max(horas['fin_lunes_jueves'],horas['fin_viernes']):raise ValueError()
        from datetime import date
        for d in r['festivos']:date.fromisoformat(d)
    except (ValueError,TypeError) as exc:raise ValidationError('Revise horas de jornada y fechas festivas.') from exc


class ParametrosLiquidacion(models.Model):
    vigencia=models.DateField()
    reglas=models.JSONField(validators=[validar_reglas])
    motivo=models.CharField(max_length=1000)
    creado_por=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    creado=models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-vigencia','-pk']

    def save(self,*args,**kwargs):
        if not self._state.adding:raise ValidationError('Cree una nueva versión para cambiar los parámetros.')
        self.full_clean()
        return super().save(*args,**kwargs)

    def delete(self,*args,**kwargs):raise ValidationError('Se conserva el historial de parámetros.')

    def snapshot(self):
        return dict(version=self.pk,vigencia=self.vigencia.isoformat(),reglas=self.reglas,
            autorizado_por=self.creado_por.get_username(),creado=self.creado.isoformat())


def vigentes(fecha):
    return ParametrosLiquidacion.objects.filter(vigencia__lte=fecha).select_related('creado_por').first()


@transaction.atomic
def guardar_parametros(usuario,vigencia,reglas,motivo,anterior):
    if not es_gerencia(usuario):raise PermissionDenied('Solo Gerencia puede configurar la liquidación.')
    grupo,_=Group.objects.get_or_create(name='GESTION_GERENCIA')
    Group.objects.select_for_update().get(pk=grupo.pk)
    ultima=ParametrosLiquidacion.objects.order_by('-pk').first()
    if (ultima.pk if ultima else 0)!=anterior:raise ValidationError('Los parámetros cambiaron en otra sesión. Recargue antes de guardar.')
    if not motivo.strip():raise ValidationError('Indique el motivo.')
    return ParametrosLiquidacion.objects.create(vigencia=vigencia,reglas=reglas,motivo=motivo.strip(),creado_por=usuario)
