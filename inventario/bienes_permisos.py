from django.core.exceptions import PermissionDenied
from operacion.permisos_bitacora import es_usuario_externo

GESTORES = {"GESTION_INVENTARIO", "GESTION_HUMANA", "GESTION_ADMINISTRATIVA"}


def _grupos(user):
    if not user.is_authenticated or not user.is_active or es_usuario_externo(user):
        return None
    return set(user.groups.values_list("name", flat=True))


def puede_ver_bienes(user):
    grupos = _grupos(user)
    return grupos is not None and (user.is_superuser or bool(grupos & (GESTORES | {"GESTION_GERENCIA"})))


def puede_gestionar_bienes(user):
    grupos = _grupos(user)
    return grupos is not None and (user.is_superuser or ("GESTION_GERENCIA" not in grupos and bool(grupos & GESTORES)))


def exigir_bienes(user, escritura=False):
    permitido = puede_gestionar_bienes(user) if escritura else puede_ver_bienes(user)
    if not permitido:
        raise PermissionDenied("No tiene permiso para esta acción en Equipos y herramientas.")
