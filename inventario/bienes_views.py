from pathlib import Path
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_GET
from gestion_humana.models import Empleado
from .models import BienInventariable, ActaBien
from .bienes_forms import BienForm,CustodiaForm,EstadoBienForm
from .bienes_permisos import exigir_bienes,puede_gestionar_bienes
from .bienes_servicios import guardar_bien,mover_bienes
from .bienes_reportes import datos_valorizacion,crear_excel_valorizacion


def _error(form,exc):
    for mensaje in exc.messages:form.add_error(None,mensaje)


@login_required
@require_GET
def lista_bienes(request):
    exigir_bienes(request.user)
    bienes=BienInventariable.objects.select_related("responsable")
    buscar=request.GET.get("buscar","").strip();categoria=request.GET.get("categoria","");estado=request.GET.get("estado","")
    empleado=request.GET.get("empleado","")
    if buscar:
        q=Q(nombre__icontains=buscar)|Q(marca__icontains=buscar)|Q(serial__icontains=buscar)|Q(modelo__icontains=buscar)
        numero=buscar.upper().removeprefix("BIEN-")
        if numero.isdecimal() and len(numero)<18:q|=Q(pk=int(numero))
        bienes=bienes.filter(q)
    if categoria:bienes=bienes.filter(categoria=categoria)
    if estado:bienes=bienes.filter(estado=estado)
    else:bienes=bienes.exclude(estado="BAJA")
    if empleado:
        bienes=bienes.filter(responsable_id=int(empleado)) if empleado.isdecimal() and len(empleado)<18 else bienes.none()
    parametros=request.GET.copy();parametros.pop("page",None)
    pagina=Paginator(bienes,40).get_page(request.GET.get("page"))
    resumen=BienInventariable.objects.exclude(estado="BAJA")
    return render(request,"bienes/lista.html",dict(pagina=pagina,buscar=buscar,categoria=categoria,estado=estado,empleado=empleado,
        categorias=BienInventariable.CATEGORIAS,estados=BienInventariable.ESTADOS,
        empleados=Empleado.objects.all(),puede_gestionar=puede_gestionar_bienes(request.user),
        total_bienes=resumen.count(),asignados=resumen.filter(estado="ASIGNADO").count(),
        pendientes=resumen.filter(valor_adquisicion__isnull=True).count(),
        valor=resumen.aggregate(total=Sum("valor_adquisicion"))["total"] or 0,
        parametros=parametros.urlencode()))


@login_required
@require_http_methods(["GET","POST"])
def formulario_bien(request,bien_id=None):
    exigir_bienes(request.user,escritura=True)
    bien=get_object_or_404(BienInventariable,pk=bien_id) if bien_id else None
    form=BienForm(request.POST or None,request.FILES or None,instance=bien)
    if request.method=="POST" and form.is_valid():
        try:acta=guardar_bien(request.user,form.cleaned_data,form.cleaned_data["solicitud"],bien_id,form.cleaned_data.get("motivo") or "Registro inicial")
        except ValidationError as exc:_error(form,exc)
        except IntegrityError:form.add_error(None,"No fue posible guardar. Revise el serial y vuelva a intentar.")
        else:
            messages.success(request,"Bien registrado y movimiento guardado.")
            return redirect("bienes:detalle_bien",bien_id=acta.movimientos.get().bien_id)
    return render(request,"bienes/formulario.html",dict(form=form,titulo="Actualizar bien" if bien_id else "Registrar equipo o herramienta",multipart=True))


@login_required
@require_GET
def detalle_bien(request,bien_id):
    exigir_bienes(request.user)
    bien=get_object_or_404(BienInventariable.objects.select_related("responsable"),pk=bien_id)
    return render(request,"bienes/detalle.html",dict(bien=bien,puede_gestionar=puede_gestionar_bienes(request.user),
        historial=bien.historial.select_related("acta__registrado_por").all()))


@login_required
@require_http_methods(["GET","POST"])
def custodia_bienes(request,tipo):
    exigir_bienes(request.user,escritura=True)
    if tipo not in {"ENTREGA","DEVOLUCION"}:raise Http404
    form=CustodiaForm(request.POST or None,tipo=tipo)
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:acta=mover_bienes(request.user,tipo,list(d["bienes"].values_list("pk",flat=True)),d["solicitud"],
            empleado_id=d["empleado"].pk,ubicacion=d.get("ubicacion","Bodega"),observaciones=d.get("observaciones",""),confirmado=d.get("confirmado",False))
        except ValidationError as exc:_error(form,exc)
        except IntegrityError:form.add_error(None,"La operación cambió durante el guardado. Revise los bienes y vuelva a intentar.")
        else:return redirect("bienes:acta_bienes",acta_id=acta.pk)
    return render(request,"bienes/formulario.html",dict(form=form,titulo="Entregar bienes al trabajador" if tipo=="ENTREGA" else "Recibir devolución de bienes",custodia=True))


@login_required
@require_http_methods(["GET","POST"])
def estado_bien(request,bien_id):
    exigir_bienes(request.user,escritura=True);bien=get_object_or_404(BienInventariable,pk=bien_id)
    form=EstadoBienForm(request.POST or None,initial={"estado":bien.estado,"ubicacion":bien.ubicacion})
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:acta=mover_bienes(request.user,"ESTADO",[bien.pk],d["solicitud"],ubicacion=d["ubicacion"],observaciones=d["observaciones"],estado=d["estado"])
        except ValidationError as exc:_error(form,exc)
        else:return redirect("bienes:acta_bienes",acta_id=acta.pk)
    return render(request,"bienes/formulario.html",dict(form=form,titulo=f"Estado y ubicación · {bien.codigo}"))


@login_required
@require_GET
def acta_bienes(request,acta_id):
    exigir_bienes(request.user)
    acta=get_object_or_404(ActaBien.objects.select_related("registrado_por"),pk=acta_id)
    return render(request,"bienes/acta.html",dict(acta=acta,movimientos=acta.movimientos.select_related("bien")))


@login_required
@require_GET
def factura_bien(request,bien_id):
    exigir_bienes(request.user);bien=get_object_or_404(BienInventariable,pk=bien_id)
    if not bien.factura:raise Http404
    try:archivo=bien.factura.storage.open(bien.factura.name,"rb")
    except (FileNotFoundError,OSError):raise Http404
    extension=Path(bien.factura.name).suffix.lower()
    respuesta=FileResponse(archivo,as_attachment=True,filename=f"soporte_{bien.codigo}{extension}")
    respuesta["Cache-Control"]="private, no-store";respuesta["X-Content-Type-Options"]="nosniff"
    return respuesta


@login_required
@require_GET
def reporte_bienes(request):
    exigir_bienes(request.user)
    return render(request,"bienes/reporte.html",datos_valorizacion())


@login_required
@require_GET
def excel_bienes(request):
    exigir_bienes(request.user);datos=datos_valorizacion()
    respuesta=HttpResponse(crear_excel_valorizacion(datos),content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    respuesta["Content-Disposition"]=f'attachment; filename="equipos_herramientas_{datos["corte"].date().isoformat()}.xlsx"'
    respuesta["Cache-Control"]="private, no-store";return respuesta
