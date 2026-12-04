"""Archivo explícito de pruebas; no modifica cantidades ni movimientos de inventario."""
import hashlib
import json
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from .models import ActividadTecnico
from .permisos_bitacora import es_usuario_externo


def _validar(ids, usuario):
    if (not usuario.is_active or not usuario.is_superuser
            or es_usuario_externo(usuario)):
        raise PermissionDenied("El archivo de pruebas requiere un administrador interno activo.")
    ids = sorted(set(int(pk) for pk in ids))
    if not ids or any(pk <= 0 for pk in ids):
        raise ValidationError("Indique IDs positivos y explícitos de las actividades revisadas.")
    return ids


def preparar_archivo_actividades(ids, usuario):
    ids = _validar(ids, usuario)
    registros = list(ActividadTecnico.objects.filter(pk__in=ids).order_by("pk").values())
    if [r["id"] for r in registros] != ids:
        raise ValidationError("Alguna actividad ya no existe. Revise la lista de IDs.")
    datos = {"usuario": usuario.pk, "actividades": registros}
    huella = hashlib.sha256(json.dumps(
        datos, sort_keys=True, default=str, ensure_ascii=False,
    ).encode("utf-8")).hexdigest()
    return registros, huella


@transaction.atomic
def aplicar_archivo_actividades(ids, usuario, confirmar):
    ids = _validar(ids, usuario)
    # Bloquea solo actividades: sin JOIN con las relaciones opcionales.
    list(ActividadTecnico.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    registros, huella = preparar_archivo_actividades(ids, usuario)
    if confirmar != huella:
        raise ValidationError("La revisión no coincide. Ejecute nuevamente la vista previa.")
    return ActividadTecnico.objects.filter(
        pk__in=ids, archivada_prueba_en__isnull=True,
    ).update(archivada_prueba_en=timezone.now(), archivada_prueba_por=usuario)
