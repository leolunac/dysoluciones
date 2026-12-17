from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden, FileResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_GET
from .models import LavadoTanque, InformeLavado, FotoInformeLavado
from .informes_lavado import autoriza, consulta, gestor, tecnico_usuario, operar, puede_preparar, responsable


@login_required
@csrf_protect
@require_http_methods(['GET','POST'])
def informe_lavado(request,lavado_id):
    p=get_object_or_404(LavadoTanque.objects.select_related('cliente','servicio'),pk=lavado_id)
    if not autoriza(request.user,p):return HttpResponseForbidden('Este lavado no está asignado a su usuario.')
    if not p.servicio_id:return HttpResponseForbidden('Primero debe asignarse el equipo al lavado programado.')
    if not consulta(request.user) and p.fecha_vigente>timezone.localdate():
        return HttpResponseForbidden('El formulario se habilita a partir de la fecha programada.')
    if p.ejecutado and not InformeLavado.objects.filter(programacion=p).exists():
        return HttpResponseForbidden('Este es un lavado histórico. No se genera un informe nuevo automáticamente sobre él.')
    informe,_=InformeLavado.objects.get_or_create(programacion=p)
    if request.method=='POST':
        try:
            operar(informe.pk,request.user,request.POST.get('version'),request.POST.get('accion'),request.POST,request.FILES)
        except ValidationError as exc:
            messages.error(request,' '.join(exc.messages))
        else:messages.success(request,'El informe fue actualizado correctamente.')
        return redirect('informe_lavado',lavado_id=p.pk)
    editable=informe.estado in ['BORRADOR','DEVUELTO'] and puede_preparar(request.user,p)
    return render(request,'lavados/informe.html',{
        'programacion':p,'informe':informe,'es_responsable':responsable(request.user,p),'puede_editar':editable,'puede_revisar':gestor(request.user),
        'es_gestor':gestor(request.user),'puede_descargar':consulta(request.user),'tecnico_actual':tecnico_usuario(request.user),
        'tecnicos':p.tecnicos_asignados.all(),'tanques':informe.tanques.prefetch_related('fotos').all(),
        'jornadas':informe.jornadas.select_related('tecnico').all(),
        'historial':p.historial_lavado.select_related('usuario').all()[:100],
        'etapas':FotoInformeLavado.ETAPAS,'hoy':timezone.localdate(),
    })


@login_required
@require_GET
def foto_lavado(request,foto_id):
    foto=get_object_or_404(FotoInformeLavado.objects.select_related('tanque__informe__programacion'),pk=foto_id,activa=True)
    if not autoriza(request.user,foto.tanque.informe.programacion):return HttpResponseForbidden('No tiene acceso a esta fotografía.')
    respuesta=FileResponse(foto.archivo.open('rb'),content_type='image/jpeg')
    respuesta['Cache-Control']='private, no-store';respuesta['X-Content-Type-Options']='nosniff'
    return respuesta


@login_required
@require_GET
def pdf_lavado(request,lavado_id):
    p=get_object_or_404(LavadoTanque,pk=lavado_id)
    from gestion_comercial.lavados_facturacion import consulta_lavados
    if not consulta_lavados(request.user):return HttpResponseForbidden('El PDF solo está disponible para personal autorizado de revisión y Facturación.')
    informe=get_object_or_404(InformeLavado,programacion=p,estado='APROBADO')
    if not informe.pdf:return HttpResponseForbidden('El informe aún no tiene un PDF aprobado.')
    respuesta=FileResponse(informe.pdf.open('rb'),content_type='application/pdf',filename=f'Informe_lavado_{p.pk}.pdf')
    respuesta['Cache-Control']='private, no-store'
    return respuesta
