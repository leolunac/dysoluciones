"""Archivo administrativo de pruebas; nunca altera cantidades ni inventario."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from .models import RemisionTecnico
from .permisos_bitacora import es_usuario_externo


def puede_archivar_remisiones(usuario):
    return bool(
        usuario.is_authenticated and usuario.is_active
        and not es_usuario_externo(usuario)
        and (usuario.is_superuser or usuario.groups.filter(name="GESTION_GERENCIA").exists())
    )


@transaction.atomic
def archivar_remision_prueba(remision_id, usuario, motivo, confirmar=False):
    if not puede_archivar_remisiones(usuario):
        raise PermissionDenied("Solo Gerencia o el administrador puede archivar pruebas.")
    motivo = str(motivo or "").strip()
    if not confirmar or not 10 <= len(motivo) <= 1000:
        raise ValidationError("Confirme que es una prueba y escriba un motivo de 10 a 1000 caracteres.")
    remision = RemisionTecnico.objects.select_for_update().get(pk=remision_id)
    if remision.archivada_prueba_en:
        return remision  # No sobrescribir la identificación original del archivo.
    detalles = list(remision.detalles.select_for_update().order_by('pk'))
    for detalle in detalles:
        cantidades = (detalle.cantidad_entregada, detalle.cantidad_utilizada, detalle.cantidad_devuelta)
        if any(c < 0 for c in cantidades) or cantidades[0] != cantidades[1] + cantidades[2]:
            raise ValidationError("La remisión tiene saldos pendientes o inconsistentes. Debe conciliarlos antes de archivarla.")
    if hasattr(remision, 'retiro_guardia') and remision.retiro_guardia.estado == 'PENDIENTE':
        raise ValidationError("Primero debe revisarse el retiro de guardia asociado.")
    remision.archivada_prueba_en = timezone.now()
    remision.archivada_prueba_por = usuario
    remision.motivo_archivo_prueba = motivo
    remision.save(update_fields=['archivada_prueba_en', 'archivada_prueba_por', 'motivo_archivo_prueba', 'actualizado'])
    return remision
