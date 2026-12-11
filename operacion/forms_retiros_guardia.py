import uuid
from decimal import Decimal
from django import forms
from django.forms import formset_factory
from django.core.exceptions import ValidationError
from inventario.models import ProductoInventario
from .models import Emergencia


class RetiroGuardiaForm(forms.Form):
    solicitud = forms.UUIDField(initial=uuid.uuid4, widget=forms.HiddenInput)
    servicio = forms.ModelChoiceField(queryset=Emergencia.objects.none(), label='Caso al que se destinan los accesorios')
    observaciones = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 2}), label='Observaciones del retiro')
    confirmar = forms.BooleanField(label='Confirmo que retiro físicamente estos accesorios y quedan bajo mi responsabilidad.')

    def __init__(self, *args, turno, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['servicio'].queryset = Emergencia.objects.filter(guardia=turno,
            tecnico_id=turno.atencion_id, estado__in=['PENDIENTE', 'EN_PROCESO']).select_related('cliente').order_by('-pk')


class ProductoChoice(forms.ModelChoiceField):
    def label_from_instance(self, producto):
        return f'{producto.accesorio.codigo} · {producto.accesorio.descripcion}'


class LineaRetiroForm(forms.Form):
    producto = ProductoChoice(queryset=ProductoInventario.objects.filter(activo=True, accesorio__activo=True).select_related('accesorio'), label='Accesorio')
    cantidad = forms.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'), label='Cantidad que retira', widget=forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}))


LineasRetiroFormSet = formset_factory(LineaRetiroForm, extra=3, min_num=1, validate_min=True, max_num=20, validate_max=True, absolute_max=20)
