from django import template
from inventario.bienes_permisos import puede_ver_bienes
register = template.Library()


@register.simple_tag
def acceso_bienes_sigob(user):
    return puede_ver_bienes(user)
