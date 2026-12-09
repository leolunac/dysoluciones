import uuid
from django import forms
from .forms import NuevaLlamadaForm
from .guardias import tecnicos_guardia_disponibles
from .models import Cliente, SectorCliente, TurnoGuardia


class TurnoGuardiaForm(forms.ModelForm):
    class Meta:
        model = TurnoGuardia
        fields = ["telefono", "atencion", "inicio", "fin"]
        widgets = {
            "inicio": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "fin": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in ["telefono", "atencion"]:
            self.fields[campo].queryset = tecnicos_guardia_disponibles().order_by("nombre")
        for campo in ["inicio", "fin"]:
            self.fields[campo].input_formats = ["%Y-%m-%dT%H:%M"]


class LlamadaGuardiaForm(NuevaLlamadaForm):
    solicitud = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    class Meta(NuevaLlamadaForm.Meta):
        fields = ["cliente", "sector", "tipo_servicio", "persona_llama",
                  "telefono_llama", "descripcion_falla"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cliente"].queryset = Cliente.objects.filter(activo=True).order_by("nombre")
        self.fields["sector"].queryset = self.fields["sector"].queryset.filter(cliente__activo=True)
        self.sectores_disponibles = list(SectorCliente.objects.filter(
            cliente__activo=True).values("id", "cliente_id", "nombre"))
        self.fields["descripcion_falla"].widget.attrs.update({"rows": 4})
