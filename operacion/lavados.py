from calendar import month_name
from datetime import date, datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import ActividadTecnico, Cliente, Emergencia, LavadoTanque, Tecnico, InformeLavado
from .informes_lavado import gestor, consulta, registrar
from .permisos_bitacora import es_usuario_externo
from .models import UsuarioCliente, UsuarioAdministracion


GRUPOS_CONSULTA = {
    "GESTION_COORDINADOR",
    "GESTION_SUPERVISOR",
    "GESTION_GERENCIA",
}
GRUPOS_GESTION = {"GESTION_COORDINADOR", "GESTION_SUPERVISOR"}


def _tiene_grupo(user, grupos):
    return user.is_superuser or user.groups.filter(name__in=grupos).exists()


def puede_ver_lavados(user):
    return consulta(user)


def puede_gestionar_lavados(user):
    return gestor(user)


def equipo_disponible():
    return Tecnico.objects.filter(activo=True,user__is_active=True).exclude(
        user_id__in=UsuarioCliente.objects.values('user_id')).exclude(
        user_id__in=UsuarioAdministracion.objects.values('user_id')).order_by('nombre')


class ProgramarLavadoForm(forms.Form):
    responsable = forms.ModelChoiceField(queryset=Tecnico.objects.none(),required=False,
        label='Responsable del informe',help_text='Debe pertenecer al equipo. Si no se elige, se asigna el primer técnico seleccionado.')
    tecnicos = forms.ModelMultipleChoiceField(
        queryset=Tecnico.objects.none(), required=False, label='Técnicos asignados',
        widget=forms.CheckboxSelectMultiple,
    )
    cliente = forms.ModelChoiceField(
        queryset=Cliente.objects.none(),
        label="Unidad / cliente",
    )
    fecha_programada = forms.DateField(
        label="Fecha programada",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    tecnico = forms.ModelChoiceField(
        queryset=Tecnico.objects.none(),
        required=False,
        label="Técnico (opcional)",
        help_text="Puede programarse primero y asignar el técnico después.",
    )
    observaciones = forms.CharField(
        required=False,
        label="Observaciones",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cliente"].queryset = Cliente.objects.filter(activo=True).order_by("nombre")
        self.fields["tecnico"].queryset = equipo_disponible()
        self.fields["tecnicos"].queryset = equipo_disponible()
        self.fields["responsable"].queryset = equipo_disponible()

    def clean(self):
        datos = super().clean()
        responsable=datos.get('responsable')
        equipo=list(datos.get('tecnicos') or [])
        if datos.get('tecnico'):equipo.append(datos['tecnico'])
        if responsable and responsable not in equipo:
            self.add_error('responsable','El responsable debe estar marcado entre los técnicos asignados.')
        cliente = datos.get("cliente")
        fecha = datos.get("fecha_programada")
        if cliente and fecha:
            pendientes = LavadoTanque.objects.filter(cliente=cliente, ejecutado=False)
            if pendientes.exists():
                self.add_error("cliente", "Esta unidad ya tiene un lavado pendiente o programado.")
            if LavadoTanque.objects.filter(cliente=cliente, fecha_programada=fecha).exists():
                self.add_error("fecha_programada", "Ya existe una programación para esta unidad y fecha.")
        return datos


def _fecha_atencion(fecha):
    valor = datetime.combine(fecha, time(hour=8))
    return timezone.make_aware(valor, timezone.get_current_timezone())


def _crear_servicio(programacion, tecnico):
    if not tecnico:
        return None
    servicio = Emergencia.objects.create(
        cliente=programacion.cliente,
        tecnico=tecnico,
        tipo_servicio="LAVADO",
        fecha_atencion=_fecha_atencion(programacion.fecha_vigente),
        descripcion_falla="Lavado de tanques programado desde el tablero de lavados.",
        estado="PENDIENTE",
        recibido_por="Tablero de lavados",
    )
    programacion.tecnicos_asignados.add(tecnico)
    programacion.servicio = servicio
    programacion.save(update_fields=["servicio", "actualizado_en"])
    return servicio


@login_required
def tablero_lavados(request):
    if not puede_ver_lavados(request.user):
        return HttpResponseForbidden("No está autorizado para consultar el tablero de lavados.")

    hoy = timezone.localdate()
    try:
        anio = int(request.GET.get("anio", hoy.year))
    except (TypeError, ValueError):
        anio = hoy.year
    buscar = request.GET.get("buscar", "").strip()
    estado = request.GET.get("estado", "").strip()

    qs = LavadoTanque.objects.select_related(
        "cliente", "servicio", "servicio__tecnico", "actividad", "informe_compartido"
    ).prefetch_related("tecnicos_asignados").all()
    if buscar:
        qs = qs.filter(
            Q(cliente__nombre__icontains=buscar)
            | Q(cliente__nit__icontains=buscar)
            | Q(servicio__tecnico__nombre__icontains=buscar)
            | Q(tecnicos_asignados__nombre__icontains=buscar)
        ).distinct()

    programaciones = []
    for lavado in qs:
        fecha_vigente = lavado.fecha_vigente
        if lavado.ejecutado:
            estado_calculado = "EJECUTADO"
        elif fecha_vigente < hoy:
            estado_calculado = "VENCIDO"
        elif lavado.reprogramado:
            estado_calculado = "REPROGRAMADO"
        elif fecha_vigente <= hoy + timedelta(days=30):
            estado_calculado = "PROXIMO"
        else:
            estado_calculado = "PROGRAMADO"
        lavado.estado_calculado = estado_calculado
        lavado.fecha_tablero = fecha_vigente
        if not estado or estado == estado_calculado:
            programaciones.append(lavado)
    programaciones.sort(key=lambda item: (item.fecha_tablero, item.cliente.nombre))

    historico = ActividadTecnico.objects.filter(
        tipo_actividad="LAVADO", fecha__year=anio, jornada_lavado__isnull=True
    ).select_related("cliente", "tecnico", "servicio").order_by("-fecha", "-id")
    if buscar:
        historico = historico.filter(
            Q(cliente__nombre__icontains=buscar)
            | Q(tecnico__nombre__icontains=buscar)
            | Q(numero_informe__icontains=buscar)
        )

    todos = list(qs)
    ejecutados_anio = LavadoTanque.objects.filter(ejecutado=True,fecha_ejecucion__year=anio).count()
    vencidos = sum(1 for item in todos if not item.ejecutado and item.fecha_vigente < hoy)
    proximos = sum(
        1 for item in todos
        if not item.ejecutado and hoy <= item.fecha_vigente <= hoy + timedelta(days=30)
    )
    pendientes = sum(1 for item in todos if not item.ejecutado)
    reprogramados = sum(1 for item in todos if item.reprogramado and not item.ejecutado)
    meses = []
    for mes in range(1, 13):
        total = LavadoTanque.objects.filter(ejecutado=True,fecha_ejecucion__year=anio,fecha_ejecucion__month=mes).count()
        meses.append({"numero": mes, "nombre": month_name[mes][:3], "total": total})

    return render(request, "lavados/tablero.html", {
        "programaciones": programaciones,
        "historico": historico[:100],
        "form": ProgramarLavadoForm(),
        "puede_gestionar": puede_gestionar_lavados(request.user),
        "buscar": buscar,
        "estado": estado,
        "anio": anio,
        "anios": range(hoy.year, hoy.year - 6, -1),
        "pendientes": pendientes,
        "proximos": proximos,
        "vencidos": vencidos,
        "reprogramados": reprogramados,
        "ejecutados_anio": ejecutados_anio,
        "meses": meses,
        "max_mensual": max([item["total"] for item in meses] + [1]),
        "tecnicos": equipo_disponible(),
    })


@login_required
@require_POST
@transaction.atomic
def programar_lavado(request):
    if not puede_gestionar_lavados(request.user):
        return HttpResponseForbidden("No está autorizado para programar lavados.")
    # Serializar programaciones de la misma unidad para evitar duplicados por doble clic.
    cliente_id=request.POST.get('cliente','')
    if str(cliente_id).isdigit():
        list(Cliente.objects.select_for_update().filter(pk=cliente_id))
    form = ProgramarLavadoForm(request.POST)
    if not form.is_valid():
        for errores in form.errors.values():
            for error in errores:
                messages.error(request, error)
        return redirect("tablero_lavados")
    lavado = LavadoTanque.objects.create(
        cliente=form.cleaned_data["cliente"],
        fecha_programada=form.cleaned_data["fecha_programada"],
        motivo_no_ejecucion=form.cleaned_data["observaciones"],
        creado_por=request.user,
    )
    equipo=list(form.cleaned_data['tecnicos'])
    if form.cleaned_data['tecnico'] and form.cleaned_data['tecnico'] not in equipo:
        equipo.append(form.cleaned_data['tecnico'])
    lavado.tecnicos_asignados.set(equipo)
    principal=form.cleaned_data['responsable'] or (equipo[0] if equipo else None)
    _crear_servicio(lavado, principal)
    InformeLavado.objects.get_or_create(programacion=lavado)
    registrar(lavado,request.user,'PROGRAMAR',fecha=str(lavado.fecha_programada),tecnicos=[t.pk for t in equipo],responsable=principal.pk if principal else None)
    messages.success(request, "El lavado fue programado correctamente.")
    return redirect("tablero_lavados")


@login_required
@require_POST
@transaction.atomic
def gestionar_lavado(request, lavado_id):
    if not puede_gestionar_lavados(request.user):
        return HttpResponseForbidden("No está autorizado para gestionar lavados.")
    lavado = get_object_or_404(LavadoTanque.objects.select_for_update(), pk=lavado_id)
    if lavado.ejecutado:
        messages.error(request, "Un lavado ejecutado no puede reprogramarse ni reasignarse.")
        return redirect("tablero_lavados")
    accion = request.POST.get("accion")
    if accion == "asignar":
        ids=request.POST.getlist('tecnicos') or request.POST.getlist('tecnico')
        if not ids or any(not str(x).isdigit() for x in ids):
            messages.error(request,'Seleccione al menos un técnico.');return redirect('tablero_lavados')
        equipo=list(equipo_disponible().filter(pk__in=ids))
        if len(equipo)!=len(set(ids)):
            messages.error(request,'El equipo contiene técnicos no disponibles.');return redirect('tablero_lavados')
        informe=InformeLavado.objects.filter(programacion=lavado).first()
        if informe and informe.jornadas.exclude(tecnico__in=equipo).exists():
            messages.error(request,'No puede retirar un técnico con participación registrada.');return redirect('tablero_lavados')
        responsable_id=request.POST.get('responsable','')
        if responsable_id:
            tecnico=next((t for t in equipo if str(t.pk)==responsable_id),None)
            if not tecnico:
                messages.error(request,'El responsable debe pertenecer al equipo seleccionado.');return redirect('tablero_lavados')
        else:
            tecnico=next((t for t in equipo if lavado.servicio_id and t.pk==lavado.servicio.tecnico_id),equipo[0])
        lavado.tecnicos_asignados.set(equipo)
        if lavado.servicio_id:
            lavado.servicio.tecnico=tecnico
            lavado.servicio.save(update_fields=['tecnico'])
        else:_crear_servicio(lavado,tecnico)
        InformeLavado.objects.get_or_create(programacion=lavado)
        registrar(lavado,request.user,'ASIGNAR',tecnicos=[t.pk for t in equipo],responsable=tecnico.pk)
        messages.success(request,'El equipo de técnicos fue asignado correctamente.')
    elif accion == "reprogramar":
        try:
            nueva_fecha = date.fromisoformat(request.POST.get("fecha_reprogramada", ""))
        except ValueError:
            messages.error(request, "Seleccione una fecha válida para reprogramar.")
            return redirect("tablero_lavados")
        motivo = request.POST.get("motivo_reprogramacion", "").strip()
        if not motivo:
            messages.error(request, "Debe indicar el motivo de la reprogramación.")
            return redirect("tablero_lavados")
        informe=InformeLavado.objects.filter(programacion=lavado).first()
        if informe and informe.jornadas.exists():
            messages.error(request,'Ya hay trabajo registrado. Revise la ejecución antes de reprogramar.');return redirect('tablero_lavados')
        registrar(lavado,request.user,'REPROGRAMAR',fecha_anterior=str(lavado.fecha_vigente),fecha_nueva=str(nueva_fecha),motivo=motivo)
        lavado.reprogramado = True
        lavado.fecha_reprogramada = nueva_fecha
        lavado.motivo_reprogramacion = motivo
        lavado.save(update_fields=[
            "reprogramado", "fecha_reprogramada", "motivo_reprogramacion", "actualizado_en"
        ])
        if lavado.servicio_id:
            lavado.servicio.fecha_atencion = _fecha_atencion(nueva_fecha)
            lavado.servicio.save(update_fields=["fecha_atencion"])
        messages.success(request, "El lavado fue reprogramado correctamente.")
    else:
        messages.error(request, "La acción solicitada no es válida.")
    return redirect("tablero_lavados")


def registrar_ejecucion_lavado(actividad):
    if actividad.tipo_actividad != "LAVADO":
        return None
    programacion = None
    if actividad.servicio_id:
        programacion = LavadoTanque.objects.filter(servicio_id=actividad.servicio_id).first()
    if programacion is None:
        return None
    if programacion:
        programacion.ejecutado = True
        programacion.fecha_ejecucion = actividad.fecha
        programacion.actividad = actividad
        programacion.save(update_fields=[
            "ejecutado", "fecha_ejecucion", "actividad", "actualizado_en"
        ])
    cliente = actividad.cliente
    if not cliente.fecha_ultimo_lavado or actividad.fecha > cliente.fecha_ultimo_lavado:
        cliente.fecha_ultimo_lavado = actividad.fecha
        cliente.save(update_fields=["fecha_ultimo_lavado"])
    if actividad.servicio_id and actividad.servicio.estado != "ATENDIDA":
        actividad.servicio.estado = "ATENDIDA"
        actividad.servicio.fecha_atencion = timezone.now()
        actividad.servicio.save(update_fields=["estado", "fecha_atencion"])
    return programacion
