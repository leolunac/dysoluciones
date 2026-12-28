from datetime import date,datetime,time,timedelta
from urllib.parse import urlencode
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods,require_GET
from .parametros_liquidacion import ParametrosLiquidacion,INICIALES,guardar_parametros,vigentes
from .auxilio_transporte import es_gerencia
from .calculo_liquidacion import calcular_liquidacion
from .consolidado_mensual import FiltroConsolidado,mes_en_curso
from .views_horas import exigir_permiso,informes,fuente,marca_fuente
from .models import RevisionHorasTecnico,ContratoLaboral,ControlPagoHoras
from .control_pagos_horas import importe_revision,registrar_accion


class ParametrosForm(forms.Form):
    anterior=forms.IntegerField(widget=forms.HiddenInput,min_value=0)
    vigencia=forms.DateField(label='Aplicar a las atenciones desde',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    hora_semana=forms.DecimalField(label='Emergencia entre semana: valor por hora',min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    hora_sabado_dia=forms.DecimalField(label='Emergencia sábado antes del corte: valor por hora',min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    hora_especial=forms.DecimalField(label='Emergencia sábado desde el corte, domingo y festivo: valor por hora',min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    cambio_sabado=forms.TimeField(label='Cambio de tarifa de emergencia el sábado',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    minimo_emergencia=forms.IntegerField(label='Mínimo por emergencia (minutos: 120 = 2 horas)',min_value=1,max_value=1440)
    auxilio=forms.DecimalField(label='Valor de un auxilio de transporte',min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    emergencias_por_auxilio=forms.IntegerField(label='Emergencias completas del mismo técnico y día por auxilio',min_value=1,max_value=100)
    divisor=forms.DecimalField(label='Horas mensuales para dividir el sueldo',min_value=Decimal('.01'),max_digits=7,decimal_places=2)
    factor_diurno=forms.DecimalField(label='Factor de horario extendido diurno',min_value=Decimal('.01'),max_digits=5,decimal_places=2)
    factor_nocturno=forms.DecimalField(label='Factor de horario extendido nocturno',min_value=Decimal('.01'),max_digits=5,decimal_places=2)
    factor_sabado=forms.DecimalField(label='Factor de horario extendido: sábado completo',min_value=Decimal('.01'),max_digits=5,decimal_places=2)
    factor_domingo_festivo=forms.DecimalField(label='Factor extendido domingo/festivo (opcional, pendiente si está vacío)',required=False,min_value=Decimal('.01'),max_digits=5,decimal_places=2)
    inicio_nocturno=forms.TimeField(label='Inicio del horario extendido nocturno',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    inicio_normal=forms.TimeField(label='Inicio de jornada normal (lunes a viernes)',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    fin_lunes_jueves=forms.TimeField(label='Fin de jornada normal: lunes a jueves',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    fin_viernes=forms.TimeField(label='Fin de jornada normal: viernes',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    motivo=forms.CharField(label='Motivo de esta versión',max_length=1000,widget=forms.Textarea(attrs={'rows':2}))
    confirmar=forms.BooleanField(label='Confirmo los valores y la fecha de vigencia. Los cálculos anteriores se conservan.')

    def clean(self):
        d=super().clean()
        if self.errors:return d
        try:
            r={k:(None if d[k] is None else str(d[k]) if isinstance(d[k],Decimal) else d[k].strftime('%H:%M') if isinstance(d[k],time) else d[k]) for k in INICIALES if k!='festivos'}
            # Las nuevas versiones toman el calendario nacional automáticamente.
            r['festivos']=[]
            from .parametros_liquidacion import validar_reglas
            validar_reglas(r);d['reglas']=r
        except (ValueError,ValidationError) as exc:raise forms.ValidationError(str(exc)) from exc
        return d


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def configurar(request):
    if not es_gerencia(request.user):raise PermissionDenied('Solo Gerencia configura la liquidación.')
    ultima=ParametrosLiquidacion.objects.order_by('-pk').first()
    r=ultima.reglas if ultima else INICIALES
    inicial=dict(r,anterior=ultima.pk if ultima else 0,festivos=', '.join(r['festivos']),vigencia=ultima.vigencia if ultima else None)
    form=ParametrosForm(request.POST if request.method=='POST' else None,initial=inicial)
    if request.method=='POST' and form.is_valid():
        try:guardar_parametros(request.user,form.cleaned_data['vigencia'],form.cleaned_data['reglas'],form.cleaned_data['motivo'],form.cleaned_data['anterior'])
        except ValidationError as exc:form.add_error(None,exc)
        else:
            messages.success(request,'Parámetros guardados. Las revisiones anteriores conservan sus valores; no se registró ningún pago.')
            return redirect('gestion_humana:parametros_liquidacion')
    return render(request,'gestion_humana/horas/parametros_liquidacion.html',dict(form=form,historial=ParametrosLiquidacion.objects.select_related('creado_por')[:30]))


class AtencionForm(forms.Form):
    fecha_entrada=forms.DateField(label='Fecha de entrada',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    hora_entrada=forms.TimeField(label='Hora de entrada',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    fecha_salida=forms.DateField(label='Fecha de salida',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    hora_salida=forms.TimeField(label='Hora de salida',widget=forms.TimeInput(format='%H:%M',attrs={'type':'time'}))
    contexto=forms.ChoiceField(label='Tipo de atención',choices=[('','Seleccione'),('NORMAL','Normal'),('CONTINUA','Horario extendido'),('LLAMADO','Emergencia')])
    observacion=forms.CharField(label='Observación o soporte (opcional)',required=False,max_length=2000,widget=forms.Textarea(attrs={'rows':2}))
    confirmado=forms.BooleanField(required=False,label='Revisé las fechas, horarios, tipo de atención y el cálculo mostrado.')
    token=forms.CharField(widget=forms.HiddenInput)


def sueldo(actividad,entrada,salida):
    contratos=list(ContratoLaboral.objects.select_for_update().filter(empleado__tecnico_id=actividad.tecnico_id,activo=True,fecha_inicio__lte=entrada.date()).filter(Q(fecha_fin__isnull=True)|Q(fecha_fin__gte=salida.date())).order_by('-fecha_inicio','-pk')[:2])
    if len(contratos)!=1 or not contratos[0].salario or contratos[0].salario<=0:return None,'',None
    c=contratos[0]
    return c.salario,f'Contrato laboral #{c.pk}; sueldo confirmado al revisar la atención.',c.pk


def sello(a,ultima,datos=None):
    from .festivos_colombia import VERSION_CALENDARIO
    base=dict(fuente=fuente(a),version=ultima.version if ultima else 0,calendario=VERSION_CALENDARIO)
    if datos:
        e=datetime.combine(datos['fecha_entrada'],datos['hora_entrada']);s=datetime.combine(datos['fecha_salida'],datos['hora_salida'])
        p=vigentes(e.date());salario,_,cpk=sueldo(a,e,s)
        base.update(entrada=e.isoformat(),salida=s.isoformat(),contexto=datos['contexto'],parametro=p.pk if p else 0,contrato=cpk,salario=str(salario) if salario is not None else None)
    return base


def regreso_atencion(actividad,fecha):
    # El mes se obtiene de la entrada verificada y el corte 28–27.
    # Así también funciona si se abrió desde la matriz, sin filtros en la URL.
    parametros=urlencode({'mes':mes_en_curso(fecha).strftime('%Y-%m'),'tecnico':actividad.tecnico_id})
    return reverse('gestion_humana:liquidacion_mensual')+'?'+parametros


@login_required
@never_cache
@require_http_methods(['GET','POST'])
@transaction.atomic
def atencion(request,pk):
    exigir_permiso(request.user)
    qs=informes()
    if request.method=='POST':
        # Mismo orden de bloqueo que la aprobación: grupo de Gerencia, luego atención.
        from django.contrib.auth.models import Group
        grupo,_=Group.objects.get_or_create(name='GESTION_GERENCIA')
        Group.objects.select_for_update().get(pk=grupo.pk)
        qs=qs.select_for_update(of=('self',))
    a=get_object_or_404(qs,pk=pk)
    ultima=a.revisiones_horas_pago.select_related('revisado_por').first()
    control=ControlPagoHoras.objects.filter(actividad=a,estado__in=['APROBADO','PAGADO']).first()
    if ultima:
        e=timezone.localtime(ultima.entrada_verificada);s=timezone.localtime(ultima.salida_verificada)
        inicial=dict(fecha_entrada=e.date(),hora_entrada=e.time(),fecha_salida=s.date(),hora_salida=s.time(),contexto=ultima.contexto)
    else:
        inicial=dict(fecha_entrada=a.fecha,hora_entrada=a.hora_llegada,fecha_salida=a.fecha+timedelta(days=int(bool(a.hora_llegada and a.hora_salida and a.hora_salida<a.hora_llegada))),hora_salida=a.hora_salida,contexto={'NORMAL':'NORMAL','EXTENDIDO':'CONTINUA','EMERGENCIA':'LLAMADO'}.get(a.modalidad_correctivo,''))
    token=signing.dumps(sello(a,ultima),salt='liquidacion')
    inicial['token']=token
    form=AtencionForm(request.POST if request.method=='POST' else None,initial=inicial)
    resultado=None
    if request.method=='POST' and form.is_valid():
        d=form.cleaned_data
        try:
            if control:raise ValueError('Esta atención ya está aprobada o pagada. Consulte su detalle; no se modificó.')
            previo=signing.loads(d['token'],salt='liquidacion',max_age=7200)
            if any(previo.get(k)!=v for k,v in sello(a,ultima).items()):raise ValueError('La atención cambió. Recargue antes de continuar.')
            e=datetime.combine(d['fecha_entrada'],d['hora_entrada']);s=datetime.combine(d['fecha_salida'],d['hora_salida'])
            p=vigentes(e.date());salario,soporte,_=sueldo(a,e,s)
            resultado=calcular_liquidacion(e,s,d['contexto'],p,salario,soporte)
            actual=sello(a,ultima,d)
            token=signing.dumps(actual,salt='liquidacion')
            if request.POST.get('accion')=='guardar':
                if not d['confirmado']:raise ValueError('Confirme los horarios y el resultado antes de enviar.')
                if previo!=actual:raise ValueError('Pulse Calcular para revisar los valores actuales antes de guardar.')
                nueva_revision=RevisionHorasTecnico.objects.create(actividad=a,version=(ultima.version if ultima else 0)+1,
                    entrada_verificada=timezone.make_aware(e),salida_verificada=timezone.make_aware(s),contexto=d['contexto'],
                    motivo=d['observacion'] or 'Verificación para liquidación mensual.',verificacion='Fechas, horarios y tipo confirmados por la persona que revisó.'+((' Soporte: '+d['observacion']) if d['observacion'] else ''),
                    reporte_original=fuente(a),clasificacion=resultado,revisado_por=request.user)
                if resultado['pago_liquidacion']['estado']=='NO_APLICA':
                    messages.success(request,'Atención revisada y guardada, sin pago adicional.')
                else:
                    messages.success(request,'Revisión guardada. Los importes requieren aprobación; no se registró ningún pago.')
                from .flujo_liquidacion import siguiente_paso,avisar_paso
                mes=mes_en_curso(e.date())
                if importe_revision(nueva_revision) is not None and request.user.has_perm('gestion_humana.gestionar_pagos_horas'):
                    return redirect(reverse('gestion_humana:gestionar_pago_horas',args=[nueva_revision.pk])+'?'+urlencode({'mes':mes.strftime('%Y-%m'),'tecnico':a.tecnico_id}))
                if resultado['pago_liquidacion']['estado'] not in ('CALCULADO','NO_APLICA'):
                    messages.warning(request,'La revisión quedó pendiente de datos. Complete el sueldo o los parámetros antes de aprobarla.')
                    return redirect(regreso_atencion(a,e.date()))
                plan=siguiente_paso(request.user,mes,a.tecnico_id)
                avisar_paso(request,plan)
                return redirect(plan['url'])
            elif request.POST.get('accion')!='calcular':raise ValueError('Acción no válida.')
        except (ValueError,signing.BadSignature) as exc:form.add_error(None,str(exc))
    return render(request,'gestion_humana/horas/liquidar_atencion.html',dict(actividad=a,form=form,token=token,resultado=resultado,control=control,ultima=ultima,parametro=vigentes(inicial['fecha_entrada']),regreso=regreso_atencion(a,getattr(form,'cleaned_data',{}).get('fecha_entrada') or inicial['fecha_entrada'])))


@login_required
@never_cache
@require_GET
def mensual(request):
    exigir_permiso(request.user)
    form=FiltroConsolidado(request.GET if request.GET else None,initial={'mes':mes_en_curso(timezone.localdate()).strftime('%Y-%m')})
    form.fields['tecnico'].required=True;form.fields['tecnico'].empty_label='Seleccione un técnico'
    filas=[];pendientes=0;total=Decimal(0);aprobado=Decimal(0);q='';plan=None
    if form.is_bound and form.is_valid():
        d=form.cleaned_data
        from .tablero_horas import preparar
        from types import SimpleNamespace
        from django.http import QueryDict
        consulta=QueryDict('',mutable=True);consulta.update(desde=d['desde'].isoformat(),hasta=d['hasta'].isoformat(),tecnico=str(d['tecnico'].pk),base_fecha='ATENCION')
        _,revisadas=preparar(SimpleNamespace(GET=consulta))
        originales=informes().filter(tecnico=d['tecnico'],fecha__range=(d['desde'],d['hasta'])).exclude(revisiones_horas_pago__isnull=False)
        for a in originales:filas.append(dict(actividad=a,fecha=a.fecha,estado='Por revisar',valor=None,revision=None));pendientes+=1
        for f in revisadas:
            r=f['revision'];v=f['valor'];estado={'PENDIENTE':'Por aprobar','APROBADO':'Aprobado','PAGADO':'Pago registrado','SIN_IMPORTE':'Revisar datos'}[f['estado']]
            if f['estado']=='SIN_IMPORTE' and (r.contexto=='NORMAL' or (f['minutos'].get('NORMAL',0)>0 and not f['minutos'].get('EXTENDIDO',0) and not f['minutos'].get('EMERGENCIA',0))):estado='Normal: sin pago adicional'
            elif f['estado']=='SIN_IMPORTE':pendientes+=1
            filas.append(dict(actividad=r.actividad,fecha=f['entrada'].date(),estado=estado,valor=v,revision=r,control=f['control']))
            if v is not None and f['estado']=='PENDIENTE':total+=v
            if f['estado']=='APROBADO':aprobado+=f['control'].valor
        filas.sort(key=lambda f:(f['fecha'],f['actividad'].pk))
        q='mes='+d['mes'].strftime('%Y-%m')+'&tecnico='+str(d['tecnico'].pk)
        from .flujo_liquidacion import siguiente_paso
        plan=siguiente_paso(request.user,d['mes'],d['tecnico'].pk)
    return render(request,'gestion_humana/horas/liquidacion_mensual.html',dict(form=form,filas=filas,pendientes=pendientes,total=total,aprobado=aprobado,consulta=q,plan=plan,gerencia=es_gerencia(request.user),puede_pagos=request.user.has_perm('gestion_humana.gestionar_pagos_horas'),desde=getattr(form,'cleaned_data',{}).get('desde'),hasta=getattr(form,'cleaned_data',{}).get('hasta')))
