from decimal import Decimal
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render,redirect,get_object_or_404
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_protect
from operacion.models import InformeLavado
from operacion.informes_lavado import gestor
from .lavados_facturacion import consulta_lavados,prepara,edita,pertenece,guardar_liquidacion


class ValorLavadoForm(forms.Form):
    concepto=forms.CharField(max_length=250,label='Concepto que se cobrará al cliente')
    valor=forms.DecimalField(max_digits=14,decimal_places=2,min_value=Decimal('.01'),label='Valor del lavado antes de IVA',widget=forms.NumberInput(attrs={'step':'.01'}))
    iva=forms.DecimalField(max_digits=5,decimal_places=2,min_value=0,max_value=100,label='IVA (%)',widget=forms.NumberInput(attrs={'step':'.01'}))


@login_required
@require_http_methods(['GET'])
def lavados_para_liquidar(request):
    if not consulta_lavados(request.user):raise PermissionDenied
    qs=InformeLavado.objects.filter(estado='APROBADO',programacion__aprobado=True,programacion__ejecutado=True,programacion__servicio__es_prueba=False).exclude(liquidacion__es_prueba=True).select_related('programacion__cliente','liquidacion').order_by('-aprobado_en','-pk')
    buscar=request.GET.get('buscar','').strip()[:200]
    if buscar:qs=qs.filter(Q(programacion__cliente__nombre__icontains=buscar)|Q(programacion__servicio__numero_caso__icontains=buscar))
    return render(request,'gestion_comercial/lavados_liquidar.html',{'pagina':Paginator(qs,30).get_page(request.GET.get('page')),'buscar':buscar,'puede_preparar':prepara(request.user)})


@login_required
@csrf_protect
@require_http_methods(['GET','POST'])
def liquidar_lavado(request,informe_id):
    if not consulta_lavados(request.user):raise PermissionDenied
    informe=get_object_or_404(InformeLavado.objects.select_related('programacion__cliente','programacion__servicio','liquidacion'),pk=informe_id,estado='APROBADO',programacion__aprobado=True,programacion__ejecutado=True)
    liq=informe.liquidacion
    puede_editar=prepara(request.user) and (not liq or edita(request.user,liq) and liq.estado in ['BORRADOR','DEVUELTA'])
    inicial={'concepto':liq.descripcion if liq else f'Lavado y desinfección de tanques · servicio #{informe.programacion_id}', 'valor':liq.valor_sin_iva if liq else None,'iva':informe.iva_liquidacion}
    accion=request.POST.get('accion')
    form=ValorLavadoForm(request.POST if request.method=='POST' and accion in ['crear','guardar'] else None,initial=inicial)
    if request.method=='POST':
        if accion not in ['crear','guardar'] or form.is_valid():
            try:
                guardar_liquidacion(informe.pk,request.user,request.POST.get('version'),accion,form.cleaned_data if accion in ['crear','guardar'] else request.POST)
            except ValidationError as exc:messages.error(request,' '.join(exc.messages))
            else:
                messages.success(request,'La liquidación fue actualizada.');return redirect('gestion_comercial:liquidar_lavado',informe_id=informe.pk)
    return render(request,'gestion_comercial/liquidar_lavado.html',{'informe':informe,'liquidacion':liq,'form':form,'puede_editar':puede_editar,'puede_revisar':gestor(request.user),'puede_facturar':pertenece(request.user,'GESTION_FACTURACION'),'historial':informe.programacion.historial_lavado.filter(accion__startswith='LIQUIDACION_').select_related('usuario')[:50]})
