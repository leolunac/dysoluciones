"""Reporte de entrega al contador; no integra ni modifica la nómina."""
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse,QueryDict
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from operacion.models import Tecnico
from .models import Empleado
from .views_horas import exigir_permiso
from .tablero_horas import preparar
from .auxilio_transporte import calcular_auxilio_diario


def corte_mensual(mes):
    primero=mes.replace(day=1)
    try:
        anterior=primero-timedelta(days=1)
    except OverflowError as exc:
        raise ValueError('Seleccione un mes que permita calcular el período anterior.') from exc
    return anterior.replace(day=28),primero.replace(day=27)


def mes_en_curso(hoy):
    if hoy.day>=28:
        return (hoy.replace(day=28)+timedelta(days=4)).replace(day=1)
    return hoy.replace(day=1)


class FiltroConsolidado(forms.Form):
    mes=forms.DateField(label='Mes de referencia para Nómina',input_formats=['%Y-%m'],widget=forms.DateInput(format='%Y-%m',attrs={'type':'month'}))
    tecnico=forms.ModelChoiceField(Tecnico.objects.order_by('nombre'),label='Técnico',required=False,empty_label='Todos')

    def clean(self):
        datos=super().clean()
        if datos.get('mes'):
            try:
                datos['desde'],datos['hasta']=corte_mensual(datos['mes'])
            except ValueError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return datos


def datos_consolidado(request):
    hoy=timezone.localdate()
    datos=request.GET if request.GET else {'mes':mes_en_curso(hoy).strftime('%Y-%m')}
    form=FiltroConsolidado(datos)
    contexto={'form_consolidado':form,'grupos':[],'total_minutos':0,'total_valor':Decimal('0'),
              'total_atenciones':0,'total_unidades':0,'consultado':False,'pendientes_aprobacion':0,
              'sin_importe':0,'pagados_excluidos':0,'consultado_en':timezone.localtime(),
              'total_emergencias':0,'total_auxilios':0,'total_gasolina':Decimal('0'),'auxilio_pendiente':False}
    if not form.is_bound or not form.is_valid():return contexto
    d=form.cleaned_data
    q=QueryDict('',mutable=True)
    q.update(base_fecha='ATENCION',desde=d['desde'].isoformat(),hasta=d['hasta'].isoformat())
    if d.get('tecnico'):q['tecnico']=str(d['tecnico'].pk)
    _,filas=preparar(SimpleNamespace(GET=q))
    elegibles=[];emergencias=[]
    contexto.update(total_emergencia_valor=Decimal('0'),emergencias_pendientes=0)
    for f in filas:
        if f['estado']=='PAGADO':contexto['pagados_excluidos']+=1;continue
        r=f['revision']
        if r.actividad.archivada_prueba_en:continue
        nueva='pago_liquidacion' in r.clasificacion
        if r.contexto=='LLAMADO' and f['minutos'].get('EMERGENCIA',0)>0:
            if nueva:
                if f['estado']=='PENDIENTE':contexto['pendientes_aprobacion']+=1;continue
                if f['estado']!='APROBADO':contexto['sin_importe']+=1;continue
            else:contexto['emergencias_pendientes']+=1
            emergencias.append(f)
        elif f['estado']=='PENDIENTE':contexto['pendientes_aprobacion']+=1;continue
        elif f['estado']!='APROBADO':
            if f['minutos'].get('EXTENDIDO',0):contexto['sin_importe']+=1
            continue
        else:elegibles.append(f)
        if f['estado']=='APROBADO':
            c=f['control']
            if not c or c.revision_id!=r.pk or f['valor'] is None or c.valor!=f['valor']:
                form.add_error(None,'Hay una aprobación que no coincide con la última revisión. Revise la matriz antes de generar el consolidado.')
                return contexto
    fichas={e.tecnico_id:e for e in Empleado.objects.filter(tecnico_id__in={f['revision'].actividad.tecnico_id for f in elegibles+emergencias})}
    from django.contrib.auth import get_user_model
    aprobadores=get_user_model().objects.in_bulk({f['control'].aprobado_por_id for f in elegibles+emergencias if f['control']})
    grupos=OrderedDict();unidades=set()
    def grupo(f):
        a=f['revision'].actividad;t=a.tecnico;e=fichas.get(t.pk)
        return grupos.setdefault(t.pk,{'tecnico':t,'documento':e.numero_documento if e else '',
            'empleado':e.nombre_completo if e else t.nombre,'filas':[],'minutos':0,'valor':Decimal('0'),
            'valor_emergencia':Decimal('0'),'emergencias_filas':[],'unidades_ids':set(),'gasolina_dias':[]})
    for f in sorted(elegibles,key=lambda f:(f['revision'].actividad.tecnico.nombre,f['revision'].actividad.tecnico_id,f['entrada'],f['revision'].pk)):
        r=f['revision'];a=r.actividad;g=grupo(f)
        minutos=int(f['minutos']['EXTENDIDO'])
        f.update(horas_decimales=Decimal(minutos)/Decimal('60'),duracion=f'{minutos//60}:{minutos%60:02d}',
                 aprobador_nombre=aprobadores[f['control'].aprobado_por_id].get_username())
        g['filas'].append(f);g['minutos']+=minutos;g['valor']+=f['control'].valor;g['unidades_ids'].add(a.cliente_id)
        contexto['total_minutos']+=minutos;contexto['total_valor']+=f['control'].valor
        unidades.add(a.cliente_id)
    diarios={}
    for f in emergencias:
        r=f['revision'];a=r.actividad;t=a.tecnico;g=grupo(f)
        if f['estado']=='APROBADO' and 'pago_liquidacion' in r.clasificacion:
            g['emergencias_filas'].append(f);g['valor_emergencia']+=f['control'].valor
            contexto['total_emergencia_valor']+=f['control'].valor
        dia=diarios.setdefault((t.pk,f['entrada'].date()),{'fecha':f['entrada'].date(),'filas':[],'tecnico_id':t.pk})
        dia['filas'].append(f);g['unidades_ids'].add(a.cliente_id);unidades.add(a.cliente_id)
    for clave,dia in sorted(diarios.items()):
        tarifas=[f['revision'].clasificacion.get('parametros_auxilio',{}) for f in dia['filas']]
        valores=set();cantidades=set();validas=True
        for p in tarifas:
            try:
                v=Decimal(p['valor']);n=p.get('cantidad',2)
                if p.get('estado')!='CONFIGURADO' or not v.is_finite() or v<=0 or type(n) is not int or n<1:validas=False
                else:valores.add(v);cantidades.add(n)
            except (KeyError,InvalidOperation,ValueError,TypeError):validas=False
        completo=validas and len(valores)==1 and len(cantidades)==1
        valor=next(iter(valores)) if completo else None
        por_auxilio=next(iter(cantidades)) if completo else 2
        dia.update(calcular_auxilio_diario(len(dia['filas']),valor,por_auxilio))
        dia['versiones']=', '.join(str(v) for v in sorted({p.get('version') for p in tarifas if p.get('version')}))
        if not completo and dia['auxilios']:contexto['auxilio_pendiente']=True
        grupos[dia['tecnico_id']]['gasolina_dias'].append(dia)
        contexto['total_emergencias']+=dia['emergencias'];contexto['total_auxilios']+=dia['auxilios']
        if dia['total'] is not None:contexto['total_gasolina']+=dia['total']
    for g in grupos.values():
        g['horas_decimales']=Decimal(g['minutos'])/Decimal('60');g['duracion']=f"{g['minutos']//60}:{g['minutos']%60:02d}"
        g['unidades']=len(g.pop('unidades_ids'));g['atenciones']=len(g['filas'])
        g['emergencias']=sum(d['emergencias'] for d in g['gasolina_dias'])
        g['auxilios']=sum(d['auxilios'] for d in g['gasolina_dias'])
        g['gasolina']=sum((d['total'] for d in g['gasolina_dias']),Decimal('0')) if all(d['total'] is not None for d in g['gasolina_dias']) else None
        g['subtotal']=g['valor']+g['valor_emergencia']+g['gasolina'] if g['gasolina'] is not None else None
    contexto['subtotal']=contexto['total_valor']+contexto['total_emergencia_valor']+contexto['total_gasolina'] if not contexto['auxilio_pendiente'] else None
    contexto.update(consultado=True,grupos=list(grupos.values()),total_atenciones=len(elegibles),
        total_unidades=len(unidades),total_horas=Decimal(contexto['total_minutos'])/Decimal('60'),
        total_duracion=f"{contexto['total_minutos']//60}:{contexto['total_minutos']%60:02d}",
        parametros=form.data.urlencode() if hasattr(form.data,'urlencode') else 'mes='+d['mes'].strftime('%Y-%m'),
        mes_referencia=d['mes'],desde=d['desde'],hasta=d['hasta'],periodo_abierto=hoy<=d['hasta'])
    return contexto


@login_required
@never_cache
@require_GET
def consolidado(request):
    exigir_permiso(request.user)
    return render(request,'gestion_humana/horas/consolidado_mensual.html',datos_consolidado(request))


@login_required
@never_cache
@require_GET
def excel_consolidado(request):
    exigir_permiso(request.user)
    contexto=datos_consolidado(request)
    if not contexto['consultado'] or contexto['form_consolidado'].errors:
        return HttpResponse('Seleccione mes de referencia y fechas de corte válidas en el consolidado.',status=400)
    from .exportar_consolidado import crear_consolidado
    respuesta=HttpResponse(crear_consolidado(contexto),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition']=f'attachment; filename="consolidado_horario_extendido_{contexto["mes_referencia"]:%Y-%m}.xlsx"'
    return respuesta
