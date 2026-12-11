"""Retiro directo del ejecutor de guardia y aprobación posterior sin doble stock."""
import hashlib
import json
import uuid
from decimal import Decimal, InvalidOperation
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from inventario.models import ProductoInventario
from inventario.integracion_operacion import registrar_entrega_remision
from .guardias import _turno_vigente
from .informes_tecnicos import puede_gestionar_remisiones
from .permisos_bitacora import es_usuario_externo
from .models import (Tecnico, TurnoGuardia, Emergencia, RemisionTecnico, DetalleRemision,
                     RetiroAccesoriosGuardia, DetalleRetiroGuardia)
from .utils import registrar_evento


def _interno(usuario):
    return usuario.is_authenticated and usuario.is_active and not es_usuario_externo(usuario)


def turno_retiro(usuario):
    turno = _turno_vigente(usuario, solo_telefono=False) if _interno(usuario) else None
    return turno if turno and turno.atencion.user_id == usuario.pk else None


def puede_ver_retiros(usuario):
    return bool(_interno(usuario) and (puede_gestionar_remisiones(usuario)
        or Tecnico.objects.filter(user=usuario, activo=True).exists()))


def consulta_retiros(usuario):
    if not puede_ver_retiros(usuario):
        raise PermissionDenied('No tiene permiso para consultar retiros de guardia.')
    q = RetiroAccesoriosGuardia.objects.all()
    if not puede_gestionar_remisiones(usuario):
        q = q.filter(retirado_por=usuario)
    return q.select_related('guardia__telefono', 'guardia__atencion', 'servicio__cliente',
        'remision', 'retirado_por', 'revisado_por').prefetch_related('detalles')


def _bloquear_turno(usuario):
    turno = turno_retiro(usuario)
    if not turno:
        raise PermissionDenied('Solo el ejecutor de una guardia vigente puede registrar el retiro.')
    list(Tecnico.objects.select_for_update().filter(pk__in=[turno.telefono_id, turno.atencion_id]).order_by('pk').values_list('pk', flat=True))
    turno = TurnoGuardia.objects.select_for_update().get(pk=turno.pk)
    actual = turno_retiro(usuario)
    if not actual or actual.pk != turno.pk:
        raise PermissionDenied('La guardia terminó o cambió. No se registró el retiro.')
    return turno


def _normalizar(lineas):
    normalizadas = []
    try:
        for linea in lineas:
            cantidad = Decimal(str(linea['cantidad']))
            producto = int(getattr(linea['producto'], 'pk', linea['producto']))
            if not cantidad.is_finite() or cantidad <= 0 or cantidad != cantidad.quantize(Decimal('0.01')) or cantidad > Decimal('99999999.99'):
                raise ValueError()
            normalizadas.append((producto, cantidad))
    except (InvalidOperation, ValueError, TypeError, KeyError):
        raise ValidationError('Revise accesorios y cantidades positivas con hasta dos decimales.')
    if not normalizadas or len(normalizadas) > 20 or len({p for p, c in normalizadas}) != len(normalizadas):
        raise ValidationError('Seleccione entre 1 y 20 accesorios diferentes, sin repetirlos.')
    return sorted(normalizadas)


@transaction.atomic
def registrar_retiro(usuario, servicio_id, lineas, solicitud, observaciones='', confirmado=False):
    turno = _bloquear_turno(usuario)
    if not confirmado:
        raise ValidationError('Confirme que retira físicamente los accesorios y cantidades indicados.')
    try:
        solicitud = uuid.UUID(str(solicitud))
        servicio_id = int(servicio_id)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError('Solicitud inválida. Recargue el formulario.')
    lineas = _normalizar(lineas)
    observaciones = str(observaciones).strip()
    carga = [turno.pk, servicio_id, usuario.pk, [(p, str(c.quantize(Decimal('0.01')))) for p, c in lineas], observaciones]
    huella = hashlib.sha256(json.dumps(carga, ensure_ascii=False).encode()).hexdigest()
    existente = RetiroAccesoriosGuardia.objects.filter(solicitud=solicitud).first()
    if existente:
        if existente.retirado_por_id != usuario.pk or existente.huella != huella:
            raise ValidationError('La solicitud ya fue utilizada con otros datos.')
        return existente, False
    servicio = Emergencia.objects.select_for_update().filter(pk=servicio_id, guardia=turno,
        tecnico=turno.atencion, estado__in=['PENDIENTE', 'EN_PROCESO']).first()
    if not servicio:
        raise ValidationError('El caso debe estar activo y asignado al ejecutor de esta guardia.')
    productos = {p.pk: p for p in ProductoInventario.objects.select_for_update().filter(
        pk__in=[p for p, c in lineas], activo=True, accesorio__activo=True,
    ).select_related('accesorio').order_by('pk')}
    if len(productos) != len(lineas):
        raise ValidationError('Uno de los accesorios ya no está activo en inventario.')
    remision = RemisionTecnico.objects.create(tecnico=turno.atencion, cliente=servicio.cliente,
        servicio=servicio, entregado_por=None,
        observaciones=f'Retiro directo en guardia #{turno.pk}, registrado por {usuario.get_username()}. Pendiente de revisión de coordinación.\n{observaciones}')
    retiro = RetiroAccesoriosGuardia.objects.create(solicitud=solicitud, huella=huella,
        guardia=turno, servicio=servicio, remision=remision, retirado_por=usuario, observaciones=observaciones)
    for producto_id, cantidad in lineas:
        producto = productos[producto_id]
        DetalleRetiroGuardia.objects.create(retiro=retiro, producto=producto,
            codigo=producto.accesorio.codigo, descripcion=producto.accesorio.descripcion, cantidad=cantidad)
        DetalleRemision.objects.create(remision=remision, accesorio=producto.accesorio, cantidad_entregada=cantidad)
    # Usa las mismas reglas de stock e idempotencia de las entregas ordinarias.
    # Si falta stock o falla la auditoría se revierte también la remisión completa.
    registrar_entrega_remision(remision, usuario)
    registrar_evento(servicio, 'Retiro de accesorios en guardia',
        f'Retiro #{retiro.pk}, remisión {remision.numero_remision}. Registrado por el técnico de atención; pendiente de revisión.', usuario.get_username(), '🧰')
    return retiro, True


@transaction.atomic
def revisar_retiro(usuario, retiro_id, observaciones='', confirmado=False):
    if not _interno(usuario) or not puede_gestionar_remisiones(usuario):
        raise PermissionDenied('Solo coordinación puede revisar la salida y asumir la recepción.')
    if not confirmado:
        raise ValidationError('Confirme la revisión y que asumirá la recepción física de los sobrantes.')
    retiro = RetiroAccesoriosGuardia.objects.select_for_update().get(pk=retiro_id)
    if retiro.retirado_por_id == usuario.pk:
        raise PermissionDenied('El técnico no puede aprobar su propio retiro.')
    if retiro.estado == 'REVISADO':
        return retiro, False
    remision = RemisionTecnico.objects.select_for_update().get(pk=retiro.remision_id)
    if remision.entregado_por_id is not None:
        raise ValidationError('La remisión ya tiene un responsable. Requiere revisión administrativa.')
    remision.entregado_por = usuario
    remision.save(update_fields=['entregado_por', 'actualizado'])
    retiro.estado = 'REVISADO'
    retiro.revisado_por = usuario
    retiro.revisado_en = timezone.now()
    retiro.observacion_revision = str(observaciones).strip()
    retiro.save(update_fields=['estado', 'revisado_por', 'revisado_en', 'observacion_revision'])
    return retiro, True
