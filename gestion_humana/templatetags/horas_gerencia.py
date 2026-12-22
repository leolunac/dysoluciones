from django import template
from gestion_humana.indicadores_gerencia import contexto_gerencia
register=template.Library()


@register.inclusion_tag('gestion_humana/horas/indicadores_gerencia.html')
def indicadores_horas_gerencia(request):
    return contexto_gerencia(request)
