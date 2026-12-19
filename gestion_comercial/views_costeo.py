from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Liquidacion
from .modelos_costeo import ConfiguracionCosteo, CosteoServicio
from .forms_costeo import PublicarConfiguracionForm, CrearCosteoForm, AjustesCosteoForm, LineaCosteoForm, AgregarConceptoForm
from .costeo_servicios import consulta, elabora, edita, pertenece, informes_validos, crear_costeo, guardar_costeo, agregar_concepto, cambiar_estado, origen_vigente, actualizar_origen
from .conceptos_liquidacion import contexto_concepto
from .calculos_costeo import TARIFAS


def exigir_consulta(user):
    if not consulta(user): raise PermissionDenied


@login_required
def configuracion_costeo(request):
    if not pertenece(request.user, 'GESTION_GERENCIA'): raise PermissionDenied
    ultima = ConfiguracionCosteo.objects.first()
    form = PublicarConfiguracionForm(request.POST or None, reglas=ultima.reglas if ultima else None)
    # El formulario propone los valores de la última vigencia; solo una publicación los activa.
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                ConfiguracionCosteo.objects.create(nombre=form.cleaned_data['nombre'], vigente_desde=form.cleaned_data['vigente_desde'],
                    reglas=form.reglas(), creado_por=request.user)
            messages.success(request, 'Nueva vigencia publicada. Las liquidaciones existentes conservan sus valores.')
            return redirect('gestion_comercial:configuracion_costeo')
        except IntegrityError:
            form.add_error('vigente_desde', 'Otra sesión publicó esta fecha. Actualice la página.')
    return render(request, 'gestion_comercial/costeo_configuracion.html', dict(form=form,
        configuraciones=ConfiguracionCosteo.objects.select_related('creado_por')[:50],
        campos_base=[form[k] for k in ('nombre','vigente_desde','administracion','utilidad','iva','bloque_minutos','redondeo')],
        campos_horarios=[form[k] for k in form.fields if k.startswith(('dia_','entrada_','salida_')) or k in ('inicio_dia','inicio_noche','corte_aux_semana','corte_aux_sabado','festivos')],
        campos_tarifas=[form[k] for k in form.fields if k.startswith('tarifa_')]))


@login_required
def servicios_liquidar(request):
    exigir_consulta(request.user)
    qs = informes_validos().select_related('cliente','tecnico','servicio').order_by('-fecha','-pk')
    buscar=request.GET.get('buscar','').strip()[:200]
    if buscar:
        qs=qs.filter(Q(cliente__nombre__icontains=buscar)|Q(numero_informe__icontains=buscar)|Q(servicio__numero_caso__icontains=buscar)|Q(tecnico__nombre__icontains=buscar))
    pagina=Paginator(qs,30).get_page(request.GET.get('page'))
    filas=[]
    for i in pagina:
        c = CosteoServicio.objects.filter(Q(servicio_id=i.servicio_id) if i.servicio_id else Q(informe_origen=i)).select_related('liquidacion').first()
        filas.append((i,c))
    return render(request,'gestion_comercial/costeo_servicios.html',dict(pagina=pagina,filas=filas,buscar=buscar,puede_elaborar=elabora(request.user)))


@login_required
def preparar_costeo(request, informe_id):
    if not elabora(request.user): raise PermissionDenied
    informe=get_object_or_404(informes_validos().select_related('cliente','tecnico'),pk=informe_id)
    form=CrearCosteoForm(request.POST or None,informe=informe)
    if request.method=='POST' and form.is_valid():
        try:
            c, nuevo=crear_costeo(informe.pk,request.user,form.cleaned_data['configuracion'].pk)
            messages.success(request,'Liquidación preparada con el informe y los consumos.' if nuevo else 'Este servicio ya tiene una liquidación. Se abre la existente.')
            return redirect('gestion_comercial:detalle_costeo',liquidacion_id=c.liquidacion_id)
        except (ValidationError, ValueError) as exc:
            form.add_error(None, ' '.join(exc.messages) if isinstance(exc,ValidationError) else str(exc))
        except IntegrityError:
            form.add_error(None,'Otra sesión ya preparó este servicio. Vuelva al listado para abrir la liquidación existente.')
    return render(request,'gestion_comercial/costeo_preparar.html',dict(form=form,informe=informe))


def render_costeo(request, liq, ajustes=None, formularios=None, adicional=None, concepto=None, status=200, error_revision=None):
    c=CosteoServicio.objects.select_related('configuracion','informe_origen','cotizacion').get(liquidacion=liq)
    lineas=list(c.lineas.select_related('detalle').order_by('pk'))
    if formularios is None:
        formularios=[LineaCosteoForm(linea=l,prefix=f'linea_{l.pk}') for l in lineas]
    context=dict(liquidacion=liq,costeo=c,filas=list(zip(lineas,formularios)),
        error_revision=error_revision, usuario_accion=request.user.username,
        ajustes=ajustes or AjustesCosteoForm(costeo=c),
        adicional=adicional or AgregarConceptoForm(initial={'version':c.version}),
        puede_editar=edita(request.user,liq), origen_vigente=origen_vigente(c),
        puede_aprobar=pertenece(request.user,'GESTION_COORDINADOR') and (request.user.is_superuser or request.user.pk!=liq.creado_por_id),
        puede_facturar=pertenece(request.user,'GESTION_FACTURACION'),
        puede_enviar_facturacion=pertenece(request.user,'GESTION_COORDINADOR'),
        eventos=c.eventos.select_related('usuario')[:40],
        tarifas=[(TARIFAS[k][0],v) for k,v in c.reglas_snapshot['tarifas'].items()])
    context.update(contexto_concepto(liq,request.user,concepto))
    return render(request,'gestion_comercial/costeo_detalle.html',context,status=status)


@login_required
def detalle_costeo(request,liquidacion_id):
    exigir_consulta(request.user)
    liq=get_object_or_404(Liquidacion,pk=liquidacion_id,costeo_servicio__isnull=False)
    if request.method=='POST':
        if not edita(request.user,liq): raise PermissionDenied
        c=liq.costeo_servicio
        if request.POST.get('accion')=='actualizar_origen':
            try:
                actualizar_origen(liq.pk,request.user,request.POST.get('version'))
                messages.success(request,'Origen actualizado. Revise de nuevo tiempos, costos y concepto antes de enviar.')
                return redirect('gestion_comercial:detalle_costeo',liquidacion_id=liq.pk)
            except (ValidationError,ValueError) as exc:
                messages.error(request,' '.join(exc.messages) if isinstance(exc,ValidationError) else str(exc))
                return render_costeo(request,liq,status=400)
        if request.POST.get('accion')=='agregar':
            form=AgregarConceptoForm(request.POST)
            if form.is_valid():
                try:
                    agregar_concepto(liq.pk,request.user,form.cleaned_data['version'],form.cleaned_data)
                    return redirect('gestion_comercial:detalle_costeo',liquidacion_id=liq.pk)
                except ValidationError as exc: form.add_error(None,' '.join(exc.messages))
            return render_costeo(request,liq,adicional=form,status=409 if form.is_valid() else 400)
        ajustes=AjustesCosteoForm(request.POST,costeo=c)
        formularios=[LineaCosteoForm(request.POST,linea=l,prefix=f'linea_{l.pk}') for l in c.lineas.select_related('detalle').order_by('pk')]
        validos=[f.is_valid() for f in formularios]
        if ajustes.is_valid() and all(validos):
            try:
                guardar_costeo(liq.pk,request.user,ajustes.cleaned_data['version'],ajustes,formularios)
                messages.success(request,'Costeo guardado. Los tiempos e informes originales se conservaron.')
                return redirect('gestion_comercial:detalle_costeo',liquidacion_id=liq.pk)
            except ValidationError as exc: ajustes.add_error(None,' '.join(exc.messages))
        return render_costeo(request,liq,ajustes=ajustes,formularios=formularios,status=400)
    return render_costeo(request,liq)


@login_required
@require_POST
def estado_costeo(request,liquidacion_id):
    exigir_consulta(request.user)
    accion = request.POST.get('accion', '').strip()
    if accion not in {'enviar', 'aprobar', 'devolver', 'facturacion', 'facturada'}:
        liq = get_object_or_404(Liquidacion, pk=liquidacion_id)
        aviso = 'No se recibio una accion valida. Recargue el detalle y utilice el boton correspondiente.'
        messages.error(request, aviso)
        return render_costeo(request, liq, status=400, error_revision=aviso)
    try:
        cambiar_estado(liquidacion_id, request.user, request.POST.get('version'), accion,
            request.POST.get('observacion', ''), request.POST.get('numero_factura', ''))
        confirmaciones = {
            'enviar': 'Liquidacion enviada a revision correctamente.',
            'aprobar': 'Liquidacion aprobada correctamente.',
            'devolver': 'Liquidacion devuelta para correccion.',
            'facturacion': 'Liquidacion enviada a facturacion correctamente.',
            'facturada': 'Numero de factura registrado correctamente.',
        }
        messages.success(request, confirmaciones[accion])
    except ValidationError as exc:
        liq = get_object_or_404(Liquidacion, pk=liquidacion_id)
        aviso = ' '.join(exc.messages)
        if 'Confirme la revisión de cotización, contrato y alcance' in aviso:
            aviso = 'Falta confirmar el alcance. Marque la casilla de verificacion y pulse Guardar costos y calculo antes de enviar.'
        messages.error(request, aviso)
        return render_costeo(request, liq, status=409, error_revision=aviso)
    except PermissionDenied:
        liq = get_object_or_404(Liquidacion, pk=liquidacion_id)
        aviso = (
            f'La accion no fue autorizada para la sesion actual: {request.user.username}. '
            f'Estado actual: {liq.get_estado_display()}. '
            'Para enviar un borrador debe usar la cuenta de Facturacion o Auxiliar que lo preparo. '
            'Si cambio de usuario en otra pestana, vuelva a iniciar sesion con la cuenta correspondiente y recargue el detalle.'
        )
        messages.error(request, aviso)
        return render_costeo(request, liq, status=403, error_revision=aviso)
    return redirect('gestion_comercial:detalle_costeo', liquidacion_id=liquidacion_id)



@login_required
def listado_liquidaciones(request):
    exigir_consulta(request.user)
    qs=Liquidacion.objects.filter(es_prueba=False).select_related('cliente','creado_por','costeo_servicio__servicio').order_by('-fecha_creacion','-pk')
    buscar=request.GET.get('buscar','').strip()[:200]
    estado=request.GET.get('estado','')
    if buscar:
        qs=qs.filter(Q(cliente__nombre__icontains=buscar)|Q(descripcion__icontains=buscar)|Q(trabajo_revisado__icontains=buscar)|Q(numero_factura__icontains=buscar)|Q(costeo_servicio__servicio__numero_caso__icontains=buscar))
    if estado in dict(Liquidacion.ESTADOS): qs=qs.filter(estado=estado)
    for nombre,campo in [('desde','fecha_creacion__date__gte'),('hasta','fecha_creacion__date__lte')]:
        valor=request.GET.get(nombre,'')
        if valor:
            from datetime import date
            try: qs=qs.filter(**{campo:date.fromisoformat(valor)})
            except ValueError: messages.error(request,'Use fechas válidas en los filtros.')
    total=qs.exclude(estado='ANULADA').aggregate(suma=Sum('valor_total'))['suma'] or 0
    pagina=Paginator(qs,30).get_page(request.GET.get('page'))
    params=request.GET.copy();params.pop('page',None)
    return render(request,'gestion_comercial/costeo_listado.html',dict(pagina=pagina,total=total,
        estados=Liquidacion.ESTADOS,buscar=buscar,estado=estado,parametros=params.urlencode(),
        puede_elaborar=elabora(request.user),puede_configurar=pertenece(request.user,'GESTION_GERENCIA')))
