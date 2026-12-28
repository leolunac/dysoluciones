from django import forms
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.shortcuts import render,redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .auxilio_transporte import TarifaAuxilioTransporte,es_gerencia,guardar_tarifa


class TarifaForm(forms.Form):
    anterior=forms.IntegerField(min_value=0,widget=forms.HiddenInput)
    valor=forms.DecimalField(label='Valor de un auxilio de gasolina (COP)',max_digits=12,decimal_places=2,min_value=Decimal('0.01'),widget=forms.NumberInput(attrs={'step':'0.01','placeholder':'Ejemplo: 10000'}))
    motivo=forms.CharField(label='Motivo de la configuración',max_length=1000,widget=forms.Textarea(attrs={'rows':2}))
    confirmado=forms.BooleanField(label='Confirmo el valor por cada pareja completa de emergencias del mismo técnico y día.')


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def configurar(request):
    if not es_gerencia(request.user):raise PermissionDenied('Solo Gerencia configura el auxilio.')
    from .parametros_liquidacion import ParametrosLiquidacion
    if ParametrosLiquidacion.objects.exists():return redirect('gestion_humana:parametros_liquidacion')
    ultima=TarifaAuxilioTransporte.objects.first()
    form=TarifaForm(request.POST if request.method=='POST' else None,
        initial={'anterior':ultima.pk if ultima else 0,'valor':ultima.valor if ultima else None})
    if request.method=='POST' and form.is_valid():
        try:guardar_tarifa(request.user,form.cleaned_data['valor'],form.cleaned_data['motivo'],form.cleaned_data['anterior'])
        except ValidationError as exc:form.add_error(None,exc)
        else:
            messages.success(request,'Valor guardado con usuario y fecha. No se registró ningún pago.')
            return redirect('gestion_humana:configurar_auxilio')
    return render(request,'gestion_humana/horas/configurar_auxilio.html',{
        'form':form,'ultima':ultima,'historial':TarifaAuxilioTransporte.objects.select_related('creado_por')[:20]})
