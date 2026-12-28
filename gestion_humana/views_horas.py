from datetime import datetime, timedelta
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from operacion.models import ActividadTecnico
from .forms_horas import RevisionHorasForm
from .models import RevisionHorasTecnico, ContratoLaboral, ControlPagoHoras
from .permisos import puede_gestionar_empleados
from .auxilio_transporte import TarifaAuxilioTransporte


def exigir_permiso(user):
    if not user.is_active or not user.has_perm('gestion_humana.revisar_horas_tecnicos'):
        raise PermissionDenied('Necesita el permiso específico para verificar horas de técnicos.')


def informes():
    return ActividadTecnico.objects.filter(tipo_actividad='CORRECTIVO', enviado_en__isnull=False,
        archivada_prueba_en__isnull=True).select_related('tecnico', 'cliente', 'servicio')


def fuente(actividad):
    return {'fecha': actividad.fecha.isoformat(),
            'hora_llegada': actividad.hora_llegada.isoformat() if actividad.hora_llegada else None,
            'hora_salida': actividad.hora_salida.isoformat() if actividad.hora_salida else None,
            'modalidad': actividad.modalidad_correctivo,
            'informe': actividad.numero_informe, 'tecnico_id': actividad.tecnico_id,
            'cliente_id': actividad.cliente_id, 'servicio_id': actividad.servicio_id}


def marca_fuente(a):
    import json
    return json.dumps(fuente(a), sort_keys=True, ensure_ascii=False)


class Filtros(forms.Form):
    q = forms.CharField(required=False, label='Informe, unidad o técnico')
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    estado = forms.ChoiceField(required=False, choices=[('', 'Todos'), ('pendiente', 'Sin verificación'), ('revisado', 'Con verificación')])


@login_required
@never_cache
@require_http_methods(['GET'])
def listado(request):
    exigir_permiso(request.user)
    filtro = Filtros(request.GET)
    qs = informes().annotate(revisado=Exists(RevisionHorasTecnico.objects.filter(actividad_id=OuterRef('pk'))))
    if filtro.is_valid():
        d = filtro.cleaned_data
        if d['q']:
            qs = qs.filter(Q(numero_informe__icontains=d['q']) | Q(cliente__nombre__icontains=d['q']) | Q(tecnico__nombre__icontains=d['q']))
        if d['desde']:
            qs = qs.filter(fecha__gte=d['desde'])
        if d['hasta']:
            qs = qs.filter(fecha__lte=d['hasta'])
        if d['estado']:
            qs = qs.filter(revisado=d['estado'] == 'revisado')
    else:
        qs = qs.none()
    pagina = Paginator(qs.order_by('-fecha', '-pk'), 30).get_page(request.GET.get('page'))
    parametros = request.GET.copy()
    parametros.pop('page', None)
    volver_nombre, volver_texto = None, 'Inicio'
    if request.user.groups.filter(name__in=['GESTION_FACTURACION', 'GESTION_AUXILIAR']).exists():
        volver_nombre, volver_texto = 'gestion_comercial:panel', 'Volver a Gestión Comercial'
    elif puede_gestionar_empleados(request.user):
        volver_nombre, volver_texto = 'gestion_humana:panel', 'Gestión Humana'
    return render(request, 'gestion_humana/horas/listado.html', {'filtro': filtro, 'pagina': pagina,
        'parametros': parametros.urlencode(), 'volver_nombre': volver_nombre, 'volver_texto': volver_texto})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def revisar(request, pk):
    from .parametros_liquidacion import ParametrosLiquidacion
    if ParametrosLiquidacion.objects.exists():
        from .views_liquidacion import atencion
        return atencion(request, pk)
    exigir_permiso(request.user)
    qs = informes()
    if request.method == 'POST':
        qs = qs.select_for_update(of=('self',))
    actividad = get_object_or_404(qs, pk=pk)
    historial = actividad.revisiones_horas_pago.select_related('revisado_por').all()
    ultima = historial.first()
    inicial = {'version': ultima.version if ultima else 0, 'fuente': marca_fuente(actividad)}
    if ultima:
        entrada, salida = timezone.localtime(ultima.entrada_verificada), timezone.localtime(ultima.salida_verificada)
        inicial.update(fecha_entrada=entrada.date(), hora_entrada=entrada.time().replace(tzinfo=None),
            fecha_salida=salida.date(), hora_salida=salida.time().replace(tzinfo=None), contexto=ultima.contexto,
            festivos=', '.join(ultima.clasificacion.get('festivos_verificados', [])))
    else:
        fin = actividad.fecha
        if actividad.hora_llegada and actividad.hora_salida and actividad.hora_salida < actividad.hora_llegada:
            fin += timedelta(days=1)
        inicial.update(fecha_entrada=actividad.fecha, hora_entrada=actividad.hora_llegada,
            fecha_salida=fin, hora_salida=actividad.hora_salida,
            contexto={'NORMAL': 'NORMAL', 'EXTENDIDO': 'CONTINUA',
                      'EMERGENCIA': 'LLAMADO'}.get(actividad.modalidad_correctivo, ''))
    pago_anterior = ultima.clasificacion.get('pago_extendido', {}) if ultima else {}
    if pago_anterior.get('estado') == 'CALCULADO':
        inicial.update(salario_mensual=pago_anterior.get('salario_mensual'),
            soporte_salario=pago_anterior.get('soporte', ''))
    else:
        # Solo sugiere el contrato activo que cubre la fecha de la atención.
        # El POST utiliza siempre el sueldo explícitamente enviado y confirmado.
        contrato = ContratoLaboral.objects.filter(empleado__tecnico_id=actividad.tecnico_id,
            activo=True, fecha_inicio__lte=inicial['fecha_entrada']).filter(
            Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=inicial['fecha_salida'])).first()
        if contrato and contrato.salario and contrato.salario > 0:
            inicial.update(salario_mensual=contrato.salario,
                soporte_salario=f'Contrato laboral #{contrato.pk}; confirmar sueldo aplicable a esta atención.')
    tarifa=TarifaAuxilioTransporte.objects.select_related('creado_por').first()
    inicial['tarifa_auxilio']=tarifa.pk if tarifa else 0
    form = RevisionHorasForm(request.POST if request.method == 'POST' else None, initial=inicial,tarifa=tarifa)
    resultado = None
    if request.method == 'POST' and form.is_valid():
        if form.cleaned_data['version'] != inicial['version'] or form.cleaned_data['fuente'] != inicial['fuente']:
            form.add_error(None, 'Cambió el informe o existe otra revisión. Recargue antes de guardar; sus datos no se aplicaron.')
        elif ControlPagoHoras.objects.filter(
                actividad=actividad, estado__in=['APROBADO','PAGADO']).exists():
            form.add_error(None, 'Esta atención tiene un importe aprobado o pagado. No se cambió la revisión. Anule primero la aprobación sin pagar, si corresponde.')
        elif request.POST.get('accion') not in ('calcular', 'guardar'):
            form.add_error(None, 'Acción no válida.')
        else:
            resultado = form.resultado
            if request.POST['accion'] == 'guardar':
                RevisionHorasTecnico.objects.create(actividad=actividad, version=inicial['version'] + 1,
                    entrada_verificada=timezone.make_aware(form.cleaned_data['entrada_local']),
                    salida_verificada=timezone.make_aware(form.cleaned_data['salida_local']),
                    contexto=form.cleaned_data['contexto'], motivo=form.cleaned_data['motivo'],
                    verificacion=form.cleaned_data['verificacion'], reporte_original=fuente(actividad),
                    clasificacion=resultado, revisado_por=request.user)
                messages.success(request, 'Verificación guardada. Se conservaron el informe técnico y las revisiones anteriores.')
                return redirect('gestion_humana:revisar_horas_tecnico', pk=actividad.pk)
    return render(request, 'gestion_humana/horas/revision.html', {'actividad': actividad, 'form': form,
        'historial': historial, 'ultima': ultima, 'resultado': resultado,
        'tarifa_auxilio':tarifa,'fuente_cambiada': ultima and ultima.reporte_original != fuente(actividad)})
