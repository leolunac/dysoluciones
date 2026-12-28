"""Siguiente paso por período y permisos. Solo decide navegación, nunca aprueba."""
from types import SimpleNamespace
from urllib.parse import urlencode
from django.http import QueryDict
from django.urls import reverse


def url_mes(mes,tecnico=None,consolidado=False):
    q={'mes':mes.strftime('%Y-%m')}
    if tecnico is not None:q['tecnico']=tecnico
    return reverse('gestion_humana:consolidado_mensual' if consolidado else 'gestion_humana:liquidacion_mensual')+'?'+urlencode(q)


def tareas_periodo(usuario,mes):
    from .consolidado_mensual import corte_mensual
    from .views_horas import informes
    from .tablero_horas import preparar
    desde,hasta=corte_mensual(mes)
    q=QueryDict('',mutable=True);q.update(base_fecha='ATENCION',desde=desde.isoformat(),hasta=hasta.isoformat())
    _,revisadas=preparar(SimpleNamespace(GET=q))
    puede_aprobar=usuario.has_perm('gestion_humana.gestionar_pagos_horas')
    tareas=[];aprobaciones=0
    for a in informes().filter(fecha__range=(desde,hasta)).exclude(revisiones_horas_pago__isnull=False):
        tareas.append(dict(actividad=a,revision=None,fecha=a.fecha,paso='REVISAR'))
    for f in revisadas:
        r=f['revision']
        if r.actividad.archivada_prueba_en:continue
        if f['estado']=='PENDIENTE':
            aprobaciones+=1
            if puede_aprobar:tareas.append(dict(actividad=r.actividad,revision=r,fecha=f['entrada'].date(),paso='APROBAR'))
        elif f['estado']=='SIN_IMPORTE' and r.contexto!='NORMAL' and not (f['minutos'].get('NORMAL',0)>0 and not f['minutos'].get('EXTENDIDO',0) and not f['minutos'].get('EMERGENCIA',0)):
            tareas.append(dict(actividad=r.actividad,revision=r,fecha=f['entrada'].date(),paso='REVISAR'))
    tareas.sort(key=lambda t:(t['actividad'].tecnico.nombre.casefold(),t['actividad'].tecnico_id,t['fecha'],t['actividad'].pk))
    return tareas,aprobaciones


def siguiente_paso(usuario,mes,tecnico_id):
    tareas,aprobaciones=tareas_periodo(usuario,mes)
    propias=[t for t in tareas if t['actividad'].tecnico_id==tecnico_id]
    siguiente=propias[0] if propias else tareas[0] if tareas else None
    if siguiente:
        a=siguiente['actividad'];cambio=a.tecnico_id!=tecnico_id
        if siguiente['paso']=='APROBAR':url=reverse('gestion_humana:gestionar_pago_horas',args=[siguiente['revision'].pk])
        else:url=reverse('gestion_humana:liquidar_atencion',args=[a.pk])
        url+='?'+urlencode({'mes':mes.strftime('%Y-%m'),'tecnico':a.tecnico_id})
        texto=('Continuar con '+a.tecnico.nombre) if cambio else 'Continuar con la siguiente atención'
        return dict(url=url,texto=texto,cambio_tecnico=cambio,tecnico=a.tecnico.nombre,paso=siguiente['paso'],
            fin=False,pendientes_tecnico=len(propias),pendientes_total=len(tareas),aprobaciones_pendientes=aprobaciones)
    puede_aprobar=usuario.has_perm('gestion_humana.gestionar_pagos_horas')
    return dict(url=url_mes(mes,None,consolidado=True) if puede_aprobar else url_mes(mes,tecnico_id),
        texto='Ver consolidado del período' if puede_aprobar else 'Revisión terminada',fin=True,cambio_tecnico=False,
        pendientes_tecnico=0,pendientes_total=0,aprobaciones_pendientes=aprobaciones)


def avisar_paso(request,plan):
    from django.contrib import messages
    if plan['cambio_tecnico']:
        messages.info(request,'Terminó las tareas disponibles de este técnico. Continuamos con '+plan['tecnico']+'.')
    elif plan['fin']:
        if plan['aprobaciones_pendientes']:
            messages.info(request,f"Revisión terminada para este período. Quedan {plan['aprobaciones_pendientes']} importes pendientes de aprobación por una persona autorizada.")
        else:messages.success(request,'Terminó las tareas del período. El consolidado reúne los valores disponibles para entregar al contador.')
