"""Foto del técnico autenticado, sin exponer archivos de Gestión Humana."""
from pathlib import PurePosixPath

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist
from django.http import FileResponse, Http404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Tecnico
from .permisos_bitacora import es_usuario_externo


@never_cache
@login_required
@require_GET
def mi_foto_tecnico(request):
    if not request.user.is_active or es_usuario_externo(request.user):
        raise Http404
    tecnico = Tecnico.objects.select_related('ficha_empleado').filter(
        user=request.user, activo=True,
    ).first()
    if tecnico is None:
        raise Http404
    try:
        empleado = tecnico.ficha_empleado
    except ObjectDoesNotExist:
        empleado = None
    candidatas = []
    if empleado is not None and empleado.estado == 'ACTIVO' and empleado.foto:
        candidatas.append(empleado.foto)
    if tecnico.foto:
        candidatas.append(tecnico.foto)
    tipos = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
             '.png': 'image/png', '.webp': 'image/webp'}
    for foto in candidatas:
        tipo = tipos.get(PurePosixPath(foto.name).suffix.lower())
        if tipo is None:
            continue
        try:
            archivo = foto.storage.open(foto.name, 'rb')
        except FileNotFoundError:
            continue
        respuesta = FileResponse(archivo, content_type=tipo)
        respuesta['Cache-Control'] = 'private, no-store, max-age=0, must-revalidate'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta
    raise Http404
