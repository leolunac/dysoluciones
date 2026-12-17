"""Planeación mensual conjunta; cada fila es una visita, no un técnico."""
import calendar
from datetime import date, timedelta
from urllib.parse import urlencode
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from .informes_lavado import consulta, gestor
from .lavados import equipo_disponible
from .models import LavadoTanque, ProgramacionMantenimientoPreventivo, EventoProgramacionPreventivo

MESES = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre')
REPORTADOS = {'PENDIENTE_REVISION', 'DEVUELTO', 'PUBLICADO', 'EJECUTADO'}


class FiltrosMensuales(forms.Form):
    mes = forms.DateField(input_formats=['%Y-%m'], widget=forms.DateInput(format='%Y-%m', attrs={'type': 'month'}), label='Mes')
    buscar = forms.CharField(required=False, max_length=180, label='Cliente / unidad')
    tipo = forms.ChoiceField(required=False, choices=[('', 'Lavados y preventivos'), ('LAVADO', 'Lavados'), ('PREVENTIVO', 'Preventivos')])
    estado = forms.ChoiceField(required=False, choices=[('', 'Todos los estados'), ('PENDIENTE', 'Pendientes de ejecución'), ('EJECUTADO', 'Ejecutados (incluye revisión)'), ('REVISION', 'Pendientes de revisión'), ('DEVUELTO', 'Devueltos'), ('APROBADO', 'Aprobados'), ('CANCELADO', 'Cancelados')])
    asignacion = forms.ChoiceField(required=False, choices=[('', 'Todas las asignaciones'), ('SIN', 'Sin técnico'), ('CON', 'Con técnico')])
    tecnico = forms.ModelChoiceField(queryset=equipo_disponible().none(), required=False, label='Técnico')
    fecha = forms.ChoiceField(required=False, choices=[('programacion', 'Fecha programada vigente'), ('ejecucion', 'Fecha real de ejecución')], label='Ubicar visitas por')
    vista = forms.ChoiceField(required=False, choices=[('calendario', 'Calendario'), ('lista', 'Lista para gestionar')])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Incluye técnicos históricos para consultar meses anteriores.
        from .models import Tecnico
        self.fields['tecnico'].queryset = Tecnico.objects.order_by('nombre')

    def clean_mes(self):
        valor = self.cleaned_data['mes']
        if not 1900 <= valor.year <= 2100:
            raise forms.ValidationError('Seleccione un mes entre 1900 y 2100.')
        return valor


def _consulta_fecha(campo, inicio, fin):
    return {campo + '__gte': inicio, campo + '__lt': fin}


def visitas_del_mes(datos):
    inicio = datos['mes'].replace(day=1)
    fin = (inicio.replace(day=28) + timedelta(days=4)).replace(day=1)
    ejecucion = datos.get('fecha') == 'ejecucion'
    hoy = timezone.localdate()
    filas = []
    lavados = LavadoTanque.objects.select_related('cliente', 'servicio__tecnico', 'informe_compartido').prefetch_related('tecnicos_asignados')
    preventivos = ProgramacionMantenimientoPreventivo.objects.select_related('cliente', 'sector', 'tecnico', 'actividad')
    if ejecucion:
        lavados = lavados.filter(ejecutado=True, **_consulta_fecha('fecha_ejecucion', inicio, fin))
        preventivos = preventivos.filter(estado__in=REPORTADOS, **_consulta_fecha('actividad__fecha', inicio, fin))
    else:
        lavados = lavados.filter(
            Q(reprogramado=True, **_consulta_fecha('fecha_reprogramada', inicio, fin)) |
            (Q(reprogramado=False) | Q(fecha_reprogramada__isnull=True)) & Q(**_consulta_fecha('fecha_programada', inicio, fin)))
        preventivos = preventivos.filter(
            Q(**_consulta_fecha('fecha_reprogramada', inicio, fin)) |
            Q(fecha_reprogramada__isnull=True, **_consulta_fecha('fecha_programada', inicio, fin)))
    buscar = datos.get('buscar', '').strip()
    if buscar:
        lavados = lavados.filter(cliente__nombre__icontains=buscar)
        preventivos = preventivos.filter(cliente__nombre__icontains=buscar)
    tecnico = datos.get('tecnico')
    if tecnico:
        lavados = lavados.filter(Q(tecnicos_asignados=tecnico) | Q(servicio__tecnico=tecnico)).distinct()
        preventivos = preventivos.filter(tecnico=tecnico)
    if datos.get('tipo') != 'PREVENTIVO':
        for p in lavados:
            equipo = list(p.tecnicos_asignados.all())
            responsable = p.servicio.tecnico if p.servicio_id and p.servicio.tecnico_id else None
            if responsable and not any(t.pk == responsable.pk for t in equipo):
                equipo.append(responsable)
            informe = getattr(p, 'informe_compartido', None)
            revision = informe.estado if informe else ''
            clave = 'APROBADO' if p.ejecutado and (p.aprobado or revision == 'APROBADO') else 'DEVUELTO' if revision == 'DEVUELTO' else 'REVISION' if p.ejecutado and revision == 'REVISION' else 'EJECUTADO' if p.ejecutado else 'PENDIENTE'
            etiqueta = {'APROBADO': 'Ejecutado · aprobado', 'DEVUELTO': 'Ejecutado · devuelto', 'REVISION': 'Ejecutado · pendiente de revisión', 'EJECUTADO': 'Ejecutado', 'PENDIENTE': 'Reprogramado' if p.reprogramado else 'Programado'}[clave]
            filas.append(dict(tipo='LAVADO', tipo_nombre='Lavado', pk=p.pk, unidad=p.cliente.nombre, sector='', fecha=p.fecha_ejecucion if ejecucion else p.fecha_vigente, programada=p.fecha_vigente, original=p.fecha_programada, ejecutada=p.fecha_ejecucion, hora=None, equipo=', '.join(t.nombre for t in equipo), asignado=bool(equipo), responsable=responsable.nombre if responsable else '', estado=clave, etiqueta=etiqueta, realizado=p.ejecutado, vencido=not p.ejecutado and p.fecha_vigente < hoy, notas=p.motivo_no_ejecucion or '', url=reverse('tablero_lavados') + '?' + urlencode({'buscar': p.cliente.nombre}), informe_url=reverse('informe_lavado', args=[p.pk]) if informe else ''))
    if datos.get('tipo') != 'LAVADO':
        for p in preventivos:
            realizado = p.estado in REPORTADOS
            clave = {'PENDIENTE_REVISION': 'REVISION', 'DEVUELTO': 'DEVUELTO', 'PUBLICADO': 'APROBADO', 'EJECUTADO': 'EJECUTADO', 'CANCELADO': 'CANCELADO'}.get(p.estado, 'PENDIENTE')
            etiqueta = {'REVISION': 'Ejecutado · pendiente de revisión', 'DEVUELTO': 'Ejecutado · devuelto', 'APROBADO': 'Ejecutado · aprobado', 'EJECUTADO': 'Ejecutado (histórico)'}.get(clave, p.get_estado_display())
            ejecutada = p.actividad.fecha if realizado and p.actividad_id else None
            filas.append(dict(tipo='PREVENTIVO', tipo_nombre='Preventivo', pk=p.pk, unidad=p.cliente.nombre, sector=str(p.sector) if p.sector_id else '', fecha=ejecutada if ejecucion else p.fecha_vigente, programada=p.fecha_vigente, original=p.fecha_programada, ejecutada=ejecutada, hora=p.hora_programada, equipo=p.tecnico.nombre if p.tecnico_id else '', asignado=bool(p.tecnico_id), responsable='', estado=clave, etiqueta=etiqueta, realizado=realizado, vencido=not realizado and clave != 'CANCELADO' and p.fecha_vigente < hoy, notas=p.observaciones, url=reverse('gestionar_preventivo_programado', args=[p.pk]), informe_url=reverse('detalle_preventivo', args=[p.pk]) if realizado and p.actividad_id else ''))
    def acepta(f):
        estado = datos.get('estado')
        if estado and not (f['realizado'] if estado == 'EJECUTADO' else f['estado'] == estado):
            return False
        asignacion = datos.get('asignacion')
        if asignacion == 'SIN' and f['asignado'] or asignacion == 'CON' and not f['asignado']:
            return False
        return True
    return sorted((f for f in filas if acepta(f)), key=lambda f: (f['fecha'], f['hora'].isoformat() if f['hora'] else '', f['unidad'], f['tipo'], f['pk']))


@login_required
@require_http_methods(['GET'])
def programacion_mensual(request):
    if not consulta(request.user):
        return HttpResponseForbidden('Solo Coordinación, Supervisión y Gerencia pueden consultar la programación mensual.')
    valores = request.GET.copy()
    valores.setdefault('mes', timezone.localdate().strftime('%Y-%m'))
    valores.setdefault('fecha', 'programacion')
    valores.setdefault('vista', 'calendario')
    form = FiltrosMensuales(valores)
    filas = visitas_del_mes(form.cleaned_data) if form.is_valid() else []
    if not gestor(request.user) and not request.user.is_staff:
        for f in filas:
            if f['tipo'] == 'PREVENTIVO':f['informe_url'] = ''
    mes = form.cleaned_data.get('mes', timezone.localdate().replace(day=1))
    dias = {}
    for fila in filas:
        dias.setdefault(fila['fecha'], []).append(fila)
    semanas = [[{'fecha': d, 'del_mes': d.month == mes.month, 'visitas': dias.get(d, [])} for d in semana] for semana in calendar.Calendar(firstweekday=6).monthdatescalendar(mes.year, mes.month)]
    previo = (mes.replace(day=1) - timedelta(days=1)).replace(day=1)
    siguiente = (mes.replace(day=28) + timedelta(days=4)).replace(day=1)
    def enlace(fecha):
        q = valores.copy();q['mes'] = fecha.strftime('%Y-%m');return '?' + q.urlencode()
    tipo_actual = form.cleaned_data.get('tipo', '')
    titulos = {
        'LAVADO': ('Calendario de lavados', 'Programación de lavados de tanques'),
        'PREVENTIVO': ('Calendario de preventivos', 'Programación de mantenimientos preventivos'),
    }
    titulo_calendario, subtitulo_calendario = titulos.get(tipo_actual, ('Programación mensual', 'Lavados y mantenimientos preventivos'))
    def enlace_tipo(tipo):
        q = valores.copy()
        q['tipo'] = tipo
        return '?' + q.urlencode()

    return render(request, 'programacion/mensual.html', {
        'titulo_calendario': titulo_calendario, 'subtitulo_calendario': subtitulo_calendario, 'tipo_actual': tipo_actual,
        'url_lavados': enlace_tipo('LAVADO'), 'url_preventivos': enlace_tipo('PREVENTIVO'), 'url_todos': enlace_tipo(''),
        'url_limpiar': reverse('programacion_mensual') + '?' + urlencode({'mes': mes.strftime('%Y-%m'), 'tipo': tipo_actual}),
        'form': form, 'filas': filas, 'semanas': semanas, 'titulo_mes': f'{MESES[mes.month-1]} {mes.year}',
        'mes': mes.strftime('%Y-%m'), 'anterior': enlace(previo), 'siguiente': enlace(siguiente),
        'vista': form.cleaned_data.get('vista', 'calendario'), 'por_ejecucion': form.cleaned_data.get('fecha') == 'ejecucion',
        'gestor': gestor(request.user), 'total': len(filas), 'ejecutados': sum(f['realizado'] for f in filas),
        'pendientes': sum(not f['realizado'] and f['estado'] != 'CANCELADO' for f in filas),
        'sin_asignar': sum(not f['asignado'] and not f['realizado'] and f['estado'] != 'CANCELADO' for f in filas),
        'cancelados': sum(f['estado'] == 'CANCELADO' for f in filas), 'impreso_en': timezone.localtime(),
        'resumen_filtros': ' · '.join([str(form.cleaned_data.get('buscar') or 'Todas las unidades')] + [dict(form.fields[k].choices).get(form.cleaned_data.get(k), '') for k in ['tipo', 'estado', 'asignacion']] + ([form.cleaned_data['tecnico'].nombre] if form.cleaned_data.get('tecnico') else [])),
    })


class AsignarPreventivoForm(forms.Form):
    tecnico = forms.ModelChoiceField(queryset=equipo_disponible().none(), required=False, empty_label='Sin asignar')
    motivo = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={'rows': 2}), help_text='Obligatorio si cambia o retira un técnico ya asignado.')
    actualizado = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs);self.fields['tecnico'].queryset = equipo_disponible()


class ReprogramarPreventivoForm(forms.Form):
    fecha = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    hora = forms.TimeField(required=False, widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'))
    motivo = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={'rows': 2}))
    actualizado = forms.CharField(widget=forms.HiddenInput)


@transaction.atomic
def modificar_preventivo(pk, usuario, accion, datos):
    if not gestor(usuario):
        raise PermissionDenied('Solo Coordinación y Supervisión pueden modificar la programación.')
    # Bloquear solo la tabla principal: PostgreSQL no permite FOR UPDATE sobre joins anulables.
    p = get_object_or_404(ProgramacionMantenimientoPreventivo.objects.select_for_update(), pk=pk)
    if p.estado not in {'PROGRAMADO', 'REPROGRAMADO'} or p.actividad_id:
        raise ValidationError('La visita ya tiene trabajo registrado o está cerrada. No puede reasignarse ni reprogramarse.')
    if datos.get('actualizado') != p.actualizado.isoformat():
        raise ValidationError('La programación cambió mientras la consultaba. Actualice la página antes de continuar.')
    if accion == 'asignar':
        tecnico = datos.get('tecnico')
        if tecnico and not equipo_disponible().filter(pk=tecnico.pk).exists():
            raise ValidationError('El técnico ya no está disponible.')
        nuevo_id = tecnico.pk if tecnico else None
        if p.tecnico_id == nuevo_id:
            raise ValidationError('La asignación no cambió.')
        motivo = datos.get('motivo', '').strip()
        if p.tecnico_id and not motivo:
            raise ValidationError('Indique el motivo para cambiar o retirar el técnico asignado.')
        detalles = {'anterior': p.tecnico_id, 'nuevo': nuevo_id, 'nombre_anterior': p.tecnico.nombre if p.tecnico_id else 'Sin asignar', 'nombre_nuevo': tecnico.nombre if tecnico else 'Sin asignar', 'motivo': motivo}
        p.tecnico = tecnico;p.save(update_fields=['tecnico', 'actualizado'])
        evento = 'ASIGNAR'
    elif accion == 'reprogramar':
        nueva = datos['fecha'];hora = datos.get('hora')
        if nueva == p.fecha_vigente and hora == p.hora_programada:
            raise ValidationError('La fecha y la hora no cambiaron.')
        motivo = datos['motivo'].strip()
        if not motivo:
            raise ValidationError('Indique el motivo de la reprogramación.')
        detalles = {'fecha_anterior': str(p.fecha_vigente), 'fecha_nueva': str(nueva), 'hora_anterior': str(p.hora_programada or ''), 'hora_nueva': str(hora or ''), 'motivo': motivo}
        p.fecha_reprogramada = nueva;p.hora_programada = hora;p.motivo_reprogramacion = motivo;p.estado = 'REPROGRAMADO'
        p.save(update_fields=['fecha_reprogramada', 'hora_programada', 'motivo_reprogramacion', 'estado', 'actualizado'])
        evento = 'REPROGRAMAR'
    else:
        raise ValidationError('Acción no válida.')
    EventoProgramacionPreventivo.objects.create(programacion=p, usuario=usuario, accion=evento, detalles=detalles)
    return p


@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def gestionar_preventivo_programado(request, programacion_id):
    if not consulta(request.user):
        return HttpResponseForbidden('No está autorizado para consultar esta programación.')
    p = get_object_or_404(ProgramacionMantenimientoPreventivo.objects.select_related('cliente', 'sector', 'tecnico', 'actividad'), pk=programacion_id)
    puede = gestor(request.user) and p.estado in {'PROGRAMADO', 'REPROGRAMADO'} and not p.actividad_id
    asignar = AsignarPreventivoForm(initial={'tecnico': p.tecnico_id, 'actualizado': p.actualizado.isoformat()})
    reprogramar = ReprogramarPreventivoForm(initial={'fecha': p.fecha_vigente, 'hora': p.hora_programada, 'actualizado': p.actualizado.isoformat()})
    if request.method == 'POST':
        if not gestor(request.user):
            return HttpResponseForbidden('Solo Coordinación y Supervisión pueden gestionar la programación.')
        accion = request.POST.get('accion')
        if accion not in {'asignar', 'reprogramar'}:
            return HttpResponseForbidden('Acción no válida.')
        form = AsignarPreventivoForm(request.POST) if accion == 'asignar' else ReprogramarPreventivoForm(request.POST)
        if accion == 'asignar':asignar = form
        else:reprogramar = form
        if form.is_valid():
            try:
                p = modificar_preventivo(p.pk, request.user, accion, form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(request, 'La programación fue actualizada.')
                return redirect(reverse('programacion_mensual') + '?' + urlencode({'mes': p.fecha_vigente.strftime('%Y-%m'), 'vista': 'lista', 'tipo': 'PREVENTIVO'}))
    eventos = []
    for e in p.eventos_programacion.select_related('usuario'):
        d = e.detalles
        if e.accion == 'REPROGRAMAR':resumen = f"{d.get('fecha_anterior', '')} → {d.get('fecha_nueva', '')}. {d.get('motivo', '')}"
        elif e.accion == 'ASIGNAR':resumen = f"Técnico anterior: {d.get('nombre_anterior', 'Sin asignar')}; nuevo: {d.get('nombre_nuevo', 'Sin asignar')}. {d.get('motivo', '')}"
        else:resumen = f"Fecha: {d.get('fecha', '')}. Técnico: {d.get('nombre_tecnico') or 'Sin asignar'}."
        eventos.append({'fecha': e.creado, 'usuario': e.usuario.get_username() if e.usuario else 'Usuario no disponible', 'accion': e.get_accion_display() if hasattr(e, 'get_accion_display') else e.accion.capitalize(), 'resumen': resumen})
    return render(request, 'programacion/gestionar_preventivo.html', {'p': p, 'asignar': asignar, 'reprogramar': reprogramar, 'puede': puede, 'eventos': eventos})
