from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden,FileResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods,require_GET
from .informes_lavado import gestor
from .firmas_lavados import firma_validada,cargo_revisor
from .modelos_informe_lavado import FirmaRevisor


class MiFirmaForm(forms.Form):
    nombre=forms.CharField(max_length=180,label='Nombre completo que aparecerá en el informe')
    cargo=forms.CharField(max_length=120,label='Cargo')
    imagen=forms.FileField(required=False,label='Imagen de su firma (opcional)',widget=forms.FileInput(attrs={'accept':'image/png,image/jpeg,image/webp'}))
    retirar=forms.BooleanField(required=False,label='Retirar mi imagen de firma para aprobaciones futuras')
    confirmar=forms.BooleanField(label='Confirmo que estos datos y esta firma son míos y autorizo su uso al aprobar informes de lavado.')
    def clean(self):
        datos=super().clean()
        if datos.get('imagen') and datos.get('retirar'):raise ValidationError('Seleccione una imagen o retire la actual; no ambas acciones.')
        if datos.get('imagen'):datos['imagen']=firma_validada(datos['imagen'])
        return datos


@login_required
@csrf_protect
@require_http_methods(['GET','POST'])
def mi_firma_lavados(request):
    if not gestor(request.user):return HttpResponseForbidden('Solo los revisores pueden registrar su firma.')
    perfil=FirmaRevisor.objects.filter(usuario=request.user).first()
    inicial={'nombre':perfil.nombre if perfil else request.user.get_full_name(), 'cargo':perfil.cargo if perfil else cargo_revisor(request.user)}
    form=MiFirmaForm(request.POST or None,request.FILES or None,initial=inicial)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            perfil,_=FirmaRevisor.objects.get_or_create(usuario=request.user,defaults={'nombre':form.cleaned_data['nombre'],'cargo':form.cleaned_data['cargo']})
            perfil.nombre=form.cleaned_data['nombre'];perfil.cargo=form.cleaned_data['cargo']
            if form.cleaned_data['retirar']:perfil.imagen=''
            elif form.cleaned_data['imagen']:perfil.imagen=form.cleaned_data['imagen']
            perfil.save()
        messages.success(request,'Su firma fue guardada. Los informes aprobados anteriormente conservan su firma original.')
        return redirect('mi_firma_lavados')
    return render(request,'lavados/mi_firma.html',{'form':form,'perfil':perfil})


@login_required
@require_GET
def imagen_mi_firma_lavados(request):
    if not gestor(request.user):return HttpResponseForbidden('No autorizado.')
    perfil=get_object_or_404(FirmaRevisor,usuario=request.user)
    if not perfil.imagen:return HttpResponseForbidden('No tiene una imagen registrada.')
    respuesta=FileResponse(perfil.imagen.open('rb'),content_type='image/png')
    respuesta['Cache-Control']='private, no-store';respuesta['X-Content-Type-Options']='nosniff'
    return respuesta
