"""Identificación informativa de la sesión; no modifica permisos ni navegación."""
from django import template

register = template.Library()

ROLES = (
    ('GESTION_COORDINADOR', 'Coordinación'),
    ('GESTION_SUPERVISOR', 'Supervisión'),
    ('GESTION_GERENCIA', 'Gerencia'),
    ('GESTION_FACTURACION', 'Facturación'),
    ('GESTION_AUXILIAR', 'Auxiliar comercial'),
    ('GESTION_INVENTARIO', 'Inventario'),
    ('GESTION_HUMANA', 'Gestión Humana'),
    ('GESTION_ADMINISTRATIVA', 'Administración'),
)


def datos_identidad(usuario):
    if not usuario or not usuario.is_authenticated or not usuario.is_active:
        return {'visible': False}
    nombre = usuario.get_full_name().strip()
    cuenta = usuario.get_username()
    if usuario.is_superuser:
        roles = ['Administrador']
    else:
        # Un perfil externo sigue identificado como externo aunque tenga un grupo interno.
        from operacion.models import UsuarioCliente, UsuarioAdministracion, Tecnico
        if UsuarioCliente.objects.filter(user_id=usuario.pk).exists():
            roles = ['Cliente']
        elif UsuarioAdministracion.objects.filter(user_id=usuario.pk).exists():
            roles = ['Administración cliente']
        else:
            grupos = set(usuario.groups.values_list('name', flat=True))
            roles = [etiqueta for grupo, etiqueta in ROLES if grupo in grupos]
            if not roles:
                tecnico = Tecnico.objects.filter(user_id=usuario.pk, activo=True).only('nombre').first()
                if tecnico:
                    roles = ['Técnico']
                    nombre = nombre or tecnico.nombre.strip()
                else:
                    roles = ['Personal interno' if usuario.is_staff else 'Usuario SIGOB']
    nombre = nombre or cuenta
    partes = nombre.split()
    iniciales = (partes[0][0] + partes[-1][0]) if len(partes)>1 else nombre[:2]
    return dict(visible=True, nombre=nombre, cuenta=cuenta, rol=' / '.join(roles), iniciales=iniciales.upper())


@register.inclusion_tag('componentes/identidad_sigob.html', takes_context=True)
def identidad_sesion_sigob(context, compacto=False):
    request = context.get('request')
    usuario = getattr(request, 'user', None) if request is not None else context.get('user')
    datos = datos_identidad(usuario)
    datos['compacto'] = bool(compacto)
    return datos
