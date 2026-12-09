"""Programación y recepción de guardias con acceso limitado al turno vigente."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import (Cliente, Emergencia, Tecnico, TurnoGuardia,
                     UsuarioCliente, UsuarioAdministracion)
from .permisos_bitacora import es_usuario_externo
from .utils import registrar_evento


def tecnicos_guardia_disponibles():
    return Tecnico.objects.filter(activo=True, user__is_active=True).exclude(
        user_id__in=UsuarioCliente.objects.values("user_id"),
    ).exclude(user_id__in=UsuarioAdministracion.objects.values("user_id"))


def puede_programar_guardias(usuario):
    return bool(usuario.is_authenticated and usuario.is_active
        and not es_usuario_externo(usuario)
        and (usuario.is_superuser or usuario.groups.filter(
            name__in=["GESTION_COORDINADOR", "GESTION_SUPERVISOR"]).exists()))


def _turno_vigente(usuario, *, solo_telefono, ahora=None):
    if (not usuario.is_authenticated or not usuario.is_active
            or es_usuario_externo(usuario)):
        return None
    ahora = ahora or timezone.now()
    consulta = TurnoGuardia.objects.filter(
        activo=True, inicio__lte=ahora, fin__gt=ahora,
        telefono__in=tecnicos_guardia_disponibles(),
        atencion__in=tecnicos_guardia_disponibles(),
    )
    if solo_telefono:
        consulta = consulta.filter(telefono__user=usuario)
    else:
        consulta = consulta.filter(Q(telefono__user=usuario) | Q(atencion__user=usuario))
    turnos = list(consulta.select_related("telefono", "atencion")[:2])
    # Ante programación ambigua no se concede acceso.
    return turnos[0] if len(turnos) == 1 else None


def guardia_recepcion_vigente(usuario, ahora=None):
    return _turno_vigente(usuario, solo_telefono=True, ahora=ahora)


def contexto_guardia_tecnico(usuario, tecnico):
    turno = _turno_vigente(usuario, solo_telefono=False)
    if turno and tecnico.pk not in (turno.telefono_id, turno.atencion_id):
        turno = None
    return {"guardia_turno": turno,
            "recibe_guardia": bool(turno and turno.telefono_id == tecnico.pk)}


@transaction.atomic
def finalizar_turno_guardia(guardia_id, usuario):
    if not puede_programar_guardias(usuario):
        raise PermissionDenied("No tiene permiso para programar guardias.")
    list(Tecnico.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
    turno = TurnoGuardia.objects.select_for_update().get(pk=guardia_id)
    if turno.activo:
        turno.activo = False
        turno.cancelada_por = usuario
        turno.cancelada_en = timezone.now()
        turno.save(update_fields=["activo", "cancelada_por", "cancelada_en"])
    return turno


@transaction.atomic
def registrar_llamada_guardia(usuario, formulario):
    turno = guardia_recepcion_vigente(usuario)
    if not turno:
        raise PermissionDenied("No tiene una guardia de recepción vigente.")
    if not formulario.is_valid():
        raise ValidationError("Revise los datos de la llamada.")
    list(Tecnico.objects.select_for_update().filter(
        pk__in=[turno.telefono_id, turno.atencion_id],
    ).order_by("pk").values_list("pk", flat=True))
    # Solo la fila del turno: evita bloqueos de JOIN opcionales y revalida al enviar.
    turno = TurnoGuardia.objects.select_for_update().get(pk=turno.pk)
    actual = guardia_recepcion_vigente(usuario)
    if not actual or actual.pk != turno.pk:
        raise PermissionDenied("La guardia terminó o cambió. La llamada no fue registrada.")
    datos = formulario.cleaned_data
    solicitud = datos["solicitud"]
    existente = Emergencia.objects.filter(solicitud_guardia=solicitud).first()
    if existente:
        if existente.guardia_id != turno.pk or existente.recibido_por_usuario_id != usuario.pk:
            raise ValidationError("La solicitud no corresponde a esta guardia.")
        return existente, False
    cliente = Cliente.objects.select_for_update().filter(pk=datos["cliente"].pk, activo=True).first()
    if not cliente:
        raise ValidationError("La unidad ya no está activa. Revise la llamada.")
    servicio = Emergencia(
        cliente=cliente, sector=datos.get("sector"),
        tipo_servicio=datos["tipo_servicio"],
        persona_llama=datos.get("persona_llama", ""),
        telefono_llama=datos.get("telefono_llama", ""),
        descripcion_falla=datos["descripcion_falla"],
        tecnico_id=turno.atencion_id, guardia=turno,
        recibido_por_usuario=usuario,
        recibido_por=usuario.get_username(),
        solicitud_guardia=solicitud, fecha_llamada=timezone.now(),
        estado="EN_PROCESO",
    )
    servicio.full_clean()
    servicio.save()
    registrar_evento(
        servicio, "Llamada recibida en guardia",
        f"Teléfono: {turno.telefono.nombre}. Atención asignada: {turno.atencion.nombre}. "
        f"Guardia #{turno.pk}.", usuario.get_username(), "📞",
    )
    return servicio, True
