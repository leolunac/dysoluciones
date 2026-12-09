from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.http import HttpResponseForbidden
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST
from .forms_guardias import LlamadaGuardiaForm, TurnoGuardiaForm
from .guardias import (finalizar_turno_guardia, guardia_recepcion_vigente,
                      puede_programar_guardias, registrar_llamada_guardia)
from .models import TurnoGuardia


def _errores(formulario, error):
    for mensaje in error.messages:
        formulario.add_error(None, mensaje)


@login_required
@require_http_methods(["GET", "POST"])
def gestionar_guardias(request):
    if not puede_programar_guardias(request.user):
        return HttpResponseForbidden("No tiene permiso para programar guardias.")
    formulario = TurnoGuardiaForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and formulario.is_valid():
        turno = formulario.save(commit=False)
        turno.creado_por = request.user
        try:
            turno.save()
        except ValidationError as exc:
            _errores(formulario, exc)
        else:
            messages.success(request, "Guardia programada correctamente.")
            return redirect("gestionar_guardias")
    return render(request, "guardias/programacion.html", {
        "form": formulario, "ahora": timezone.now(),
        "turnos": TurnoGuardia.objects.select_related(
            "telefono", "atencion", "creado_por", "cancelada_por").all()[:60],
    })


@login_required
@require_POST
def finalizar_guardia(request, guardia_id):
    if not puede_programar_guardias(request.user):
        return HttpResponseForbidden("No tiene permiso para programar guardias.")
    get_object_or_404(TurnoGuardia, pk=guardia_id)
    finalizar_turno_guardia(guardia_id, request.user)
    messages.success(request, "Guardia finalizada. Los casos ya asignados conservan su técnico.")
    return redirect("gestionar_guardias")


@login_required
@require_http_methods(["GET", "POST"])
def recepcion_guardia(request):
    turno = guardia_recepcion_vigente(request.user)
    if not turno:
        return HttpResponseForbidden("No tiene una guardia de recepción vigente.")
    formulario = LlamadaGuardiaForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and formulario.is_valid():
        try:
            servicio, creado = registrar_llamada_guardia(request.user, formulario)
        except PermissionDenied as exc:
            return HttpResponseForbidden(str(exc))
        except ValidationError as exc:
            _errores(formulario, exc)
        except IntegrityError:
            formulario.add_error(None, "No fue posible guardar la llamada. Intente nuevamente.")
        else:
            messages.success(request,
                f"Caso {servicio.numero_caso} {'registrado' if creado else 'ya registrado'} "
                f"y asignado a {turno.atencion.nombre}.")
            return redirect("recepcion_guardia")
    return render(request, "guardias/recepcion.html", {
        "form": formulario, "turno": turno,
        "llamadas": turno.servicios.select_related("cliente", "tecnico").order_by("-fecha_llamada")[:40],
    })
