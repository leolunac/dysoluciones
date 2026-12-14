from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from .models import Liquidacion
from .conceptos_liquidacion import guardar_concepto


@login_required
@require_POST
def guardar_concepto_coordinador(request, liquidacion_id):
    get_object_or_404(Liquidacion, pk=liquidacion_id)
    liquidacion, form, guardado = guardar_concepto(liquidacion_id, request.user, request.POST)
    from .modelos_costeo import CosteoServicio
    if CosteoServicio.objects.filter(liquidacion=liquidacion).exists():
        if not guardado:
            from .views_costeo import render_costeo
            return render_costeo(request, liquidacion, concepto=form, status=400)
        messages.success(request, 'Concepto revisado guardado. El informe original se conserva.')
        return redirect('gestion_comercial:detalle_costeo', liquidacion_id=liquidacion.pk)
    if not guardado:
        # La vista de edición conserva permisos, formulario y contexto originales.
        from django.shortcuts import render
        from .conceptos_liquidacion import contexto_concepto
        from .views import _materiales_disponibles_liquidacion, _puede_elaborar, _puede_revisar, _puede_facturar, _puede_consultar
        from .forms import DetalleLiquidacionForm, CatalogoPrecioForm
        from .models import CatalogoPrecio
        contexto = {
            "liquidacion": liquidacion, "form_detalle": DetalleLiquidacionForm(),
            "detalles": liquidacion.detalles.select_related("catalogo").order_by("id"),
            "catalogos": CatalogoPrecio.objects.filter(activo=True).order_by("descripcion"),
            "form_catalogo": CatalogoPrecioForm(), "puede_elaborar": _puede_elaborar(request.user),
            "puede_revisar": _puede_revisar(request.user), "puede_facturar": _puede_facturar(request.user),
            "puede_consultar": _puede_consultar(request.user),
            "materiales_disponibles": _materiales_disponibles_liquidacion(liquidacion),
        }
        contexto.update(contexto_concepto(liquidacion, request.user, form))
        return render(request, "gestion_comercial/editar_liquidacion.html", contexto, status=400)
    messages.success(request, "Concepto revisado guardado. El informe original del técnico se conserva sin cambios.")
    return redirect("gestion_comercial:editar_liquidacion", liquidacion_id=liquidacion.pk)
