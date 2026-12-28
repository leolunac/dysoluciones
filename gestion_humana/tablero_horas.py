from collections import defaultdict
from datetime import date
from urllib.parse import urlencode
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery, Q
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from operacion.models import Tecnico
from .models import RevisionHorasTecnico, ControlPagoHoras
from .views_horas import exigir_permiso
from .control_pagos_horas import registrar_accion, importe_revision


class FiltroTablero(forms.Form):
    base_fecha=forms.ChoiceField(label='Filtrar período por',required=False,initial='ATENCION',choices=[('ATENCION','Fecha de atención verificada'),('PAGO','Fecha de pago registrado')])
    desde=forms.DateField(label='Desde',required=False,widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    hasta=forms.DateField(label='Hasta',required=False,widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    tecnico=forms.ModelChoiceField(Tecnico.objects.order_by('nombre'),label='Técnico',required=False,empty_label='Todos')
    modalidad=forms.ChoiceField(required=False,choices=[('','Todas las modalidades'),('NORMAL','Normal'),('CONTINUA','Horario extendido'),('LLAMADO','Emergencia')])
    estado=forms.ChoiceField(required=False,choices=[('','Todos los estados'),('PENDIENTE','Calculado pendiente de aprobación'),('APROBADO','Aprobado sin pagar'),('PAGADO','Pagado'),('SIN_IMPORTE','Sin importe calculado')])

    def clean(self):
        d=super().clean()
        d['base_fecha']=d.get('base_fecha') or 'ATENCION'
        if d.get('desde') and d.get('hasta') and d['desde']>d['hasta']:
            raise forms.ValidationError('La fecha inicial no puede ser posterior a la final.')
        return d


def preparar(request):
    hoy=timezone.localdate()
    datos=request.GET if request.GET else {'desde':hoy.replace(day=1).isoformat(),'hasta':hoy.isoformat(),'base_fecha':'ATENCION'}
    filtro=FiltroTablero(datos)
    if not filtro.is_valid():
        return filtro,[]
    d=filtro.cleaned_data
    ultima=RevisionHorasTecnico.objects.filter(actividad_id=OuterRef('actividad_id')).order_by('-version').values('pk')[:1]
    qs=RevisionHorasTecnico.objects.annotate(ultima_id=Subquery(ultima)).filter(pk=Subquery(ultima),
        actividad__tipo_actividad='CORRECTIVO',actividad__enviado_en__isnull=False).filter(
        Q(actividad__archivada_prueba_en__isnull=True)|Q(actividad__control_pago_horas__estado__in=['APROBADO','PAGADO']))
    if d['base_fecha']=='PAGO':
        qs=qs.filter(actividad__control_pago_horas__estado='PAGADO')
        if d.get('desde'):qs=qs.filter(actividad__control_pago_horas__fecha_pago__gte=d['desde'])
        if d.get('hasta'):qs=qs.filter(actividad__control_pago_horas__fecha_pago__lte=d['hasta'])
    else:
        if d.get('desde'):qs=qs.filter(entrada_verificada__date__gte=d['desde'])
        if d.get('hasta'):qs=qs.filter(entrada_verificada__date__lte=d['hasta'])
    if d.get('tecnico'):qs=qs.filter(actividad__tecnico=d['tecnico'])
    if d.get('modalidad'):qs=qs.filter(contexto=d['modalidad'])
    revisiones=list(qs.select_related('actividad__tecnico','actividad__cliente','revisado_por').order_by('-entrada_verificada','-pk'))
    controles={c.actividad_id:c for c in ControlPagoHoras.objects.filter(actividad_id__in=[r.actividad_id for r in revisiones])}
    filas=[]
    for r in revisiones:
        c=controles.get(r.actividad_id)
        activo=c if c and c.estado in ('APROBADO','PAGADO') else None
        valor=importe_revision(r)
        estado=activo.estado if activo else ('PENDIENTE' if valor is not None else 'SIN_IMPORTE')
        if d.get('estado') and estado != d['estado']:continue
        pago=r.clasificacion.get('pago_liquidacion',r.clasificacion.get('pago_extendido',{}))
        filas.append({'revision':r,'control':activo,'estado':estado,'valor':valor,'pago':pago,
            'etiqueta':{'PENDIENTE':'Calculado pendiente','APROBADO':'Aprobado sin pagar','PAGADO':'Pagado','SIN_IMPORTE':'Sin importe calculado'}[estado],
            'entrada':timezone.localtime(r.entrada_verificada),'salida':timezone.localtime(r.salida_verificada),
            'minutos':r.clasificacion.get('minutos',{}),'salario':pago.get('salario_mensual','')})
    return filtro,filas


def resumen(filas):
    cero=Decimal('0')
    k=dict(informes=len(filas),minutos_extendido=0,calculado=cero,pendiente=cero,aprobado=cero,pagado=cero,sin_importe=0)
    tecnicos={};mensual=defaultdict(lambda:Decimal('0'));pagos=defaultdict(lambda:Decimal('0'))
    for f in filas:
        r=f['revision'];m=int(f['minutos'].get('EXTENDIDO',0));k['minutos_extendido']+=m
        t=tecnicos.setdefault(r.actividad.tecnico_id,dict(nombre=r.actividad.tecnico.nombre,minutos=0,calculado=cero,pendiente=cero,aprobado=cero,pagado=cero))
        t['minutos']+=m
        if f['valor'] is not None:
            k['calculado']+=f['valor'];t['calculado']+=f['valor']
            mensual[f['entrada'].strftime('%Y-%m')]+=f['valor']
        else:k['sin_importe']+=1
        if f['estado'] in ('APROBADO','PAGADO'):
            clave=f['estado'].lower();v=f['control'].valor;k[clave]+=v;t[clave]+=v
            if clave=='pagado':pagos[f['control'].fecha_pago.strftime('%Y-%m')]+=v
        elif f['valor'] is not None:
            k['pendiente']+=f['valor'];t['pendiente']+=f['valor']
    def barras(datos):
        mayor=max(datos.values(),default=cero)
        return [dict(mes=mes,valor=valor,porcentaje=int(valor/mayor*100) if mayor else 0) for mes,valor in sorted(datos.items())]
    return k,sorted(tecnicos.values(),key=lambda x:x['nombre']),barras(mensual),barras(pagos)


@login_required
@never_cache
@require_GET
def tablero(request):
    exigir_permiso(request.user)
    filtro,filas=preparar(request)
    k,tecnicos,mensual,pagos=resumen(filas)
    parametros=request.GET.copy();parametros.pop('page',None)
    if not request.GET:
        parametros.update({k:v for k,v in filtro.data.items()})
    pagina=Paginator(filas,30).get_page(request.GET.get('page'))
    return render(request,'gestion_humana/horas/tablero.html',{'filtro':filtro,'pagina':pagina,'kpis':k,
        'tecnicos':tecnicos,'mensual':mensual,'pagos':pagos,'parametros':parametros.urlencode(),
        'puede_pagos':request.user.has_perm('gestion_humana.gestionar_pagos_horas')})


class AccionPagoForm(forms.Form):
    accion=forms.ChoiceField(choices=[('APROBAR','Aprobar importe'),('PAGAR','Registrar pago realizado'),('ANULAR','Anular aprobación sin pagar')])
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    fecha_pago=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}))
    referencia=forms.CharField(required=False,max_length=200,label='Referencia del pago realizado')
    motivo=forms.CharField(required=False,max_length=1000,widget=forms.Textarea(attrs={'rows':2}))
    confirmar=forms.BooleanField(label='Confirmo esta acción y los datos registrados.')


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def gestionar(request,pk):
    exigir_permiso(request.user)
    revision=get_object_or_404(RevisionHorasTecnico.objects.select_related('actividad__tecnico','actividad__cliente'),pk=pk)
    control=ControlPagoHoras.objects.filter(actividad_id=revision.actividad_id).first()
    form=AccionPagoForm(request.POST if request.method=='POST' else None,initial={'revision':revision.pk})
    if request.method=='POST' and form.is_valid():
        try:
            if form.cleaned_data['revision']!=revision.pk:raise ValidationError('La revisión indicada no coincide.')
            registrar_accion(request.user,revision.actividad_id,revision.pk,form.cleaned_data['accion'],
                fecha_pago=form.cleaned_data.get('fecha_pago'),referencia=form.cleaned_data.get('referencia',''),motivo=form.cleaned_data.get('motivo',''))
        except ValidationError as exc:form.add_error(None,exc)
        else:
            messages.success(request,'Acción registrada con usuario y fecha. No se efectuó ninguna transferencia desde SIGOB.')
            from .consolidado_mensual import mes_en_curso
            from .flujo_liquidacion import siguiente_paso,avisar_paso
            mes=mes_en_curso(timezone.localtime(revision.entrada_verificada).date())
            if form.cleaned_data['accion']=='APROBAR':
                plan=siguiente_paso(request.user,mes,revision.actividad.tecnico_id)
                avisar_paso(request,plan)
                return redirect(plan['url'])
            if form.cleaned_data['accion']=='ANULAR':
                return redirect(reverse('gestion_humana:liquidar_atencion',args=[revision.actividad_id])+'?'+urlencode({'mes':mes.strftime('%Y-%m'),'tecnico':revision.actividad.tecnico_id}))
            return redirect('gestion_humana:gestionar_pago_horas',pk=pk)
    from .views_liquidacion import regreso_atencion
    regreso=regreso_atencion(revision.actividad,timezone.localtime(revision.entrada_verificada).date())
    return render(request,'gestion_humana/horas/gestionar_pago.html',{'revision':revision,'control':control,
        'eventos':control.eventos.select_related('usuario','revision').all() if control else [],'form':form,
        'puede_pagos':request.user.has_perm('gestion_humana.gestionar_pagos_horas'),'valor':importe_revision(revision),'regreso_liquidacion':regreso})


@login_required
@never_cache
@require_GET
def exportar(request):
    exigir_permiso(request.user)
    filtro,filas=preparar(request)
    if not filtro.is_valid():return HttpResponse('Filtros inválidos. Corríjalos en el tablero.',status=400)
    from .exportar_horas import crear_excel
    k,tecnicos,mensual,pagos=resumen(filas)
    respuesta=HttpResponse(crear_excel(filas,k,tecnicos,mensual,pagos,filtro.cleaned_data),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition']='attachment; filename="horario_extendido.xlsx"'
    return respuesta


@login_required
@never_cache
@require_GET
def detalle(request,pk):
    exigir_permiso(request.user)
    revision=get_object_or_404(RevisionHorasTecnico.objects.select_related(
        'actividad__tecnico','actividad__cliente','actividad__servicio','revisado_por'),
        pk=pk,actividad__tipo_actividad='CORRECTIVO',actividad__enviado_en__isnull=False)
    historial=RevisionHorasTecnico.objects.filter(actividad_id=revision.actividad_id).select_related('revisado_por').order_by('-version')
    ultima=historial.first()
    control=ControlPagoHoras.objects.filter(actividad_id=revision.actividad_id).select_related(
        'revision','aprobado_por','pagado_por').first()
    regreso=reverse('gestion_humana:tablero_horas')
    if request.GET:regreso+='?'+request.GET.urlencode()
    return render(request,'gestion_humana/horas/detalle.html',{
        'revision':revision,'ultima':ultima,'otras_revisiones':historial.exclude(pk=revision.pk),
        'control':control,'eventos':control.eventos.select_related('revision','usuario').all() if control else [],
        'regreso':regreso,'entrada':timezone.localtime(revision.entrada_verificada),
        'salida':timezone.localtime(revision.salida_verificada),
        'modalidad_reportada':{'NORMAL':'Normal','EXTENDIDO':'Horario extendido','EMERGENCIA':'Emergencia'}.get(revision.reporte_original.get('modalidad'),'Sin clasificación histórica'),
    })
