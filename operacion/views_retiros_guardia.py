from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from .forms_retiros_guardia import RetiroGuardiaForm, LineasRetiroFormSet
from .retiros_guardia import turno_retiro, consulta_retiros, registrar_retiro, revisar_retiro
from .informes_tecnicos import puede_gestionar_remisiones


@login_required
@require_GET
def lista_retiros_guardia(request):
    retiros = consulta_retiros(request.user)
    responsable = puede_gestionar_remisiones(request.user)
    pendientes = retiros.filter(estado='PENDIENTE').count()
    estado = request.GET.get('estado', 'PENDIENTE' if responsable else '')
    if estado in ['PENDIENTE', 'REVISADO']:
        retiros = retiros.filter(estado=estado)
    else:
        estado = ''
    return render(request, 'guardias/retiros_lista.html', {
        'pagina': Paginator(retiros, 40).get_page(request.GET.get('pagina')),
        'pendientes': pendientes, 'estado': estado, 'responsable': responsable,
        'turno_retiro': turno_retiro(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def nuevo_retiro_guardia(request):
    turno = turno_retiro(request.user)
    if not turno:
        raise PermissionDenied('Esta opción está disponible solo al ejecutor de una guardia vigente.')
    form = RetiroGuardiaForm(request.POST if request.method == 'POST' else None, turno=turno)
    lineas = LineasRetiroFormSet(request.POST if request.method == 'POST' else None, prefix='accesorios')
    if request.method == 'POST':
        valido = form.is_valid()
        lineas_validas = lineas.is_valid()
        if valido and lineas_validas:
            try:
                retiro, creado = registrar_retiro(request.user, form.cleaned_data['servicio'].pk,
                    [f.cleaned_data for f in lineas if f.cleaned_data], form.cleaned_data['solicitud'],
                    form.cleaned_data['observaciones'], confirmado=form.cleaned_data['confirmar'])
            except ValidationError as exc:
                form.add_error(None, exc)
            except IntegrityError:
                form.add_error(None, 'No fue posible registrar el retiro. Revise el listado antes de reenviar.')
            else:
                messages.success(request, f'Retiro {"registrado" if creado else "ya registrado"}. Remisión {retiro.remision.numero_remision}. Pendiente de revisión de coordinación.')
                return redirect('detalle_retiro_guardia', retiro_id=retiro.pk)
    return render(request, 'guardias/retiro_formulario.html', {'form': form, 'lineas': lineas, 'turno': turno})


@login_required
@require_GET
def detalle_retiro_guardia(request, retiro_id):
    retiro = get_object_or_404(consulta_retiros(request.user), pk=retiro_id)
    puede_revisar = (puede_gestionar_remisiones(request.user)
        and retiro.estado == 'PENDIENTE' and retiro.retirado_por_id != request.user.pk)
    return render(request, 'guardias/retiro_detalle.html', {'retiro': retiro,
        'puede_revisar': puede_revisar, 'responsable': puede_gestionar_remisiones(request.user)})


@login_required
@require_POST
def aprobar_retiro_guardia(request, retiro_id):
    get_object_or_404(consulta_retiros(request.user), pk=retiro_id)
    try:
        retiro, nuevo = revisar_retiro(request.user, retiro_id,
            request.POST.get('observaciones', ''), confirmado=request.POST.get('confirmar') == 'on')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Salida revisada. Usted queda como responsable de recibir físicamente los sobrantes; no se registró otra salida de inventario.' if nuevo else 'Esta salida ya fue revisada; no se modificó el registro.')
    return redirect('detalle_retiro_guardia', retiro_id=retiro_id)
