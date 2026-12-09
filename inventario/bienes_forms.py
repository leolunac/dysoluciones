import uuid
from django import forms
from django.db.models import Q
from gestion_humana.models import Empleado
from .models import BienInventariable


class EmpleadoOpcion(forms.ModelChoiceField):
    def label_from_instance(self,obj):return f"{obj.nombre_completo} · {obj.cargo}"


class BienOpcion(forms.ModelMultipleChoiceField):
    def label_from_instance(self,obj):
        lugar=obj.responsable.nombre_completo if obj.responsable_id else obj.ubicacion
        return f"{obj.codigo} · {obj.nombre} · {lugar}"


class BienForm(forms.ModelForm):
    solicitud=forms.UUIDField(initial=uuid.uuid4,widget=forms.HiddenInput)
    motivo=forms.CharField(required=False,label="Motivo de actualización",widget=forms.Textarea(attrs={"rows":2}))
    class Meta:
        model=BienInventariable
        fields=["categoria","nombre","marca","modelo","serial","fecha_adquisicion",
            "valor_adquisicion","referencia_factura","factura","ubicacion","observaciones"]
        widgets={"factura":forms.FileInput(attrs={"accept":".pdf,.jpg,.jpeg,.png"}),"fecha_adquisicion":forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d"),
            "observaciones":forms.Textarea(attrs={"rows":3})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["motivo"].required=bool(self.instance.pk)


class CustodiaForm(forms.Form):
    solicitud=forms.UUIDField(initial=uuid.uuid4,widget=forms.HiddenInput)
    empleado=EmpleadoOpcion(queryset=Empleado.objects.none(),label="Trabajador")
    bienes=BienOpcion(queryset=BienInventariable.objects.none(),label="Bienes",widget=forms.SelectMultiple(attrs={"size":9}))
    ubicacion=forms.CharField(max_length=200,initial="Bodega",label="Ubicación de recepción",required=False)
    observaciones=forms.CharField(required=False,widget=forms.Textarea(attrs={"rows":3}))
    confirmado=forms.BooleanField(required=False,label="Confirmo que recibí físicamente los bienes seleccionados")
    def __init__(self,*args,tipo,**kwargs):
        super().__init__(*args,**kwargs);self.tipo=tipo
        self.fields["empleado"].queryset=Empleado.objects.all()
        if tipo=="ENTREGA":self.fields["empleado"].queryset=self.fields["empleado"].queryset.filter(estado="ACTIVO")
        estado="DISPONIBLE" if tipo=="ENTREGA" else "ASIGNADO"
        consulta=Q(estado=estado)
        if self.is_bound:
            valores=self.data.getlist("bienes") if hasattr(self.data,"getlist") else self.data.get("bienes",[])
            consulta|=Q(pk__in=[v for v in valores if str(v).isdecimal()])
        self.fields["bienes"].queryset=BienInventariable.objects.filter(consulta).select_related("responsable").order_by("nombre","pk")
        if tipo=="ENTREGA":
            del self.fields["confirmado"];del self.fields["ubicacion"]
        else:self.fields["confirmado"].required=True;self.fields["ubicacion"].required=True


class EstadoBienForm(forms.Form):
    solicitud=forms.UUIDField(initial=uuid.uuid4,widget=forms.HiddenInput)
    estado=forms.ChoiceField(choices=[("DISPONIBLE","Disponible"),("REPARACION","En reparación"),("BAJA","Dar de baja")])
    ubicacion=forms.CharField(max_length=200,label="Ubicación de destino")
    observaciones=forms.CharField(label="Motivo",widget=forms.Textarea(attrs={"rows":3}))
