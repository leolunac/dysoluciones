"""Recepción física y consulta de saldos de remisiones después del informe."""
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q
from inventario.integracion_operacion import registrar_devolucion_detalle
from .forms import DetalleConciliacionFormSet
from .informes_tecnicos import puede_gestionar_remisiones
from .models import DetalleRemision, RecepcionDevolucionRemision, RemisionTecnico


def puede_recibir_devolucion(usuario, remision):
    return (
        puede_gestionar_remisiones(usuario)
        and remision.entregado_por_id is not None
        and remision.entregado_por_id == usuario.pk
        and remision.tecnico.user_id != usuario.pk
    )


def remision_cerrada(remision, detalles=None):
    """Una remisión cerrada o sin saldo solo admite consulta."""
    if remision.estado == 'CONCILIADA':
        return True
    if detalles is None:
        return remision.esta_conciliada
    return bool(detalles) and all(detalle.esta_conciliado for detalle in detalles)


def devoluciones_pendientes_tecnico(tecnico):
    """Solo sobrantes de remisiones con al menos un informe enviado."""
    return (
        DetalleRemision.objects.filter(remision__tecnico=tecnico)
        .filter(Q(remision__actividades__enviado_en__isnull=False)
                | Q(usos_en_actividades__actividad__enviado_en__isnull=False))
        .filter(cantidad_entregada__gt=F('cantidad_utilizada') + F('cantidad_devuelta'))
        .select_related('remision__cliente', 'remision__entregado_por')
        .distinct().order_by('remision__fecha', 'remision_id', 'pk')
    )


@transaction.atomic
def procesar_recepcion_remision(remision_id, usuario, datos):
    remision = RemisionTecnico.objects.select_for_update().select_related('tecnico').get(pk=remision_id)
    if not puede_recibir_devolucion(usuario, remision):
        raise PermissionDenied('Solo quien entregó los accesorios puede confirmar su recepción; el técnico no puede aceptar su propia devolución.')
    detalles = list(remision.detalles.select_for_update().order_by('pk'))
    if remision_cerrada(remision, detalles):
        # Se revisa bajo bloqueo antes de enlazar o guardar cualquier dato POST.
        formset = DetalleConciliacionFormSet(instance=remision)
        formset._non_form_errors = formset.error_class([
            'Esta remisión ya fue conciliada. Solo admite consulta.',
        ])
        return remision, formset, False
    anteriores = {d.pk: d.cantidad_devuelta for d in detalles}
    formset = DetalleConciliacionFormSet(datos, instance=remision,
        queryset=DetalleRemision.objects.filter(pk__in=anteriores).order_by('pk'))
    if not formset.is_valid():
        return remision, formset, False
    ids = [f.instance.pk for f in formset.forms]
    if len(ids) != len(anteriores) or set(ids) != set(anteriores):
        formset._non_form_errors = formset.error_class(['La remisión cambió o faltan detalles. Recargue la página antes de confirmar.'])
        return remision, formset, False
    incrementos = []
    for formulario in formset.forms:
        detalle = formulario.instance
        if detalle.cantidad_devuelta < anteriores[detalle.pk]:
            formulario.add_error('cantidad_devuelta', 'No puede reducir una devolución ya recibida. Requiere revisión administrativa.')
        elif detalle.cantidad_devuelta > anteriores[detalle.pk]:
            incrementos.append((detalle, detalle.cantidad_devuelta - anteriores[detalle.pk]))
    if any(f.errors for f in formset.forms):
        return remision, formset, False
    if incrementos and datos.get('confirmar_recepcion') != 'on':
        formset._non_form_errors = formset.error_class(['Marque la confirmación de que recibió físicamente las cantidades indicadas.'])
        return remision, formset, False
    try:
        with transaction.atomic():
            formset.save()
            for detalle, incremento in incrementos:
                registrar_devolucion_detalle(detalle, usuario, cantidad_recibida=incremento)
                recepcion = RecepcionDevolucionRemision(
                    detalle=detalle, cantidad=incremento,
                    cantidad_acumulada=detalle.cantidad_devuelta,
                    recibido_por=usuario, observaciones=detalle.observaciones,
                )
                recepcion.full_clean()
                recepcion.save()
            remision.estado = 'CONCILIADA' if remision.esta_conciliada else 'PENDIENTE'
            remision.save(update_fields=['estado', 'actualizado'])
    except ValidationError as exc:
        formset._non_form_errors = formset.error_class(exc.messages)
        return remision, formset, False
    return remision, formset, True
