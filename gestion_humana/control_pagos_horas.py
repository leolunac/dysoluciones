from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.utils import timezone
from operacion.models import ActividadTecnico
from .models import ControlPagoHoras, EventoPagoHoras, RevisionHorasTecnico


def importe_revision(revision):
    pago=revision.clasificacion.get('pago_liquidacion', revision.clasificacion.get('pago_extendido',{}))
    if pago.get('estado') != 'CALCULADO':
        return None
    try:
        valor=Decimal(str(pago['total']))
        if not valor.is_finite() or valor <= 0 or valor != valor.quantize(Decimal('.01')):
            return None
        return valor
    except (KeyError, InvalidOperation, ValueError):
        return None


@transaction.atomic
def registrar_accion(usuario, actividad_id, revision_id, accion, *, fecha_pago=None, referencia='', motivo=''):
    if not usuario.is_active or not usuario.has_perm('gestion_humana.revisar_horas_tecnicos') or not usuario.has_perm('gestion_humana.gestionar_pagos_horas'):
        raise PermissionDenied('Necesita permiso de verificación y de gestión de pagos de horas.')
    actividad=ActividadTecnico.objects.select_for_update().get(pk=actividad_id)
    revision=RevisionHorasTecnico.objects.filter(actividad=actividad).order_by('-version').first()
    if not revision or revision.pk != revision_id:
        raise ValidationError('La revisión cambió. Recargue el tablero antes de continuar.')
    if actividad.tipo_actividad != 'CORRECTIVO' or not actividad.enviado_en:
        raise ValidationError('Solo se gestionan correctivos enviados.')
    control=ControlPagoHoras.objects.select_for_update().filter(actividad=actividad).first()
    if control and control.estado == 'PAGADO':
        raise ValidationError('El pago ya está registrado. No se modificó ni se duplicó.')
    if accion == 'APROBAR':
        if actividad.archivada_prueba_en:
            raise ValidationError('No se aprueban informes archivados como pruebas.')
        if control and control.estado == 'APROBADO':
            raise ValidationError('Esta atención ya tiene una aprobación vigente.')
        valor=importe_revision(revision)
        if valor is None:
            raise ValidationError('Falta un importe válido en la última revisión de la atención.')
        valores=dict(revision=revision,estado='APROBADO',valor=valor,aprobado_por=usuario,
                     aprobado_en=timezone.now(),fecha_pago=None,referencia_pago='',pagado_por=None,registrado_pago_en=None)
        control,_=ControlPagoHoras.objects.update_or_create(actividad=actividad,defaults=valores)
    elif accion in ('PAGAR','ANULAR'):
        if not control or control.estado != 'APROBADO' or control.revision_id != revision.pk:
            raise ValidationError('Se requiere la aprobación vigente de esta revisión.')
        if accion == 'PAGAR':
            if not fecha_pago or fecha_pago > timezone.localdate() or not referencia.strip():
                raise ValidationError('Indique fecha no futura y referencia del pago efectivamente realizado.')
            control.estado='PAGADO';control.fecha_pago=fecha_pago;control.referencia_pago=referencia.strip()
            control.pagado_por=usuario;control.registrado_pago_en=timezone.now()
        else:
            if not motivo.strip():
                raise ValidationError('Indique el motivo para anular la aprobación.')
            control.estado='ANULADO'
        control.save()
    else:
        raise ValidationError('Acción no válida.')
    EventoPagoHoras.objects.create(control=control,revision=revision,accion=accion,usuario=usuario,
        detalle={'valor':str(control.valor),'fecha_pago':control.fecha_pago.isoformat() if control.fecha_pago else None,
                 'referencia':control.referencia_pago,'motivo':motivo.strip()})
    return control
