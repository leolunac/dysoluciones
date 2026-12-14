"""Concepto de coordinación separado del informe original del técnico."""
from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from operacion.models import ActividadTecnico
from operacion.permisos_bitacora import es_usuario_externo
from .models import Liquidacion, RevisionConceptoLiquidacion


def puede_revisar_concepto(usuario, liquidacion):
    return bool(usuario.is_authenticated and usuario.is_active
        and not es_usuario_externo(usuario)
        and (usuario.is_superuser or usuario.groups.filter(name="GESTION_COORDINADOR").exists())
        and (usuario.is_superuser or usuario.pk != liquidacion.creado_por_id)
        and liquidacion.estado == "REVISION")


def informes_de_materiales(liquidacion):
    return ActividadTecnico.objects.filter(
        accesorios_utilizados__revision_facturacion__detalle_liquidacion__liquidacion=liquidacion,
        cliente_id=liquidacion.cliente_id, enviado_en__isnull=False,
    ).distinct()


def informes_de_liquidacion(liquidacion):
    ids = informes_de_materiales(liquidacion).values_list("pk", flat=True)
    return ActividadTecnico.objects.filter(
        Q(pk__in=ids) | Q(liquidaciones_referencia=liquidacion),
        cliente_id=liquidacion.cliente_id, enviado_en__isnull=False,
    ).select_related("tecnico", "servicio", "remision").distinct().order_by("fecha", "pk")


class InformesChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.numero_informe or obj.pk} · {obj.fecha:%d/%m/%Y} · {obj.tecnico.nombre}"


class ConceptoCoordinadorForm(forms.Form):
    costeo_version = forms.IntegerField(required=False, widget=forms.HiddenInput)
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    informes = InformesChoice(queryset=ActividadTecnico.objects.none(), required=False,
        label="Informes de referencia de esta unidad", widget=forms.SelectMultiple(attrs={"size": 5, "class": "campo"}))
    diagnostico = forms.CharField(label="Diagnóstico / condición encontrada, revisado", widget=forms.Textarea(attrs={"rows": 4, "class": "campo"}))
    trabajo = forms.CharField(label="Detalle del trabajo realizado, revisado", widget=forms.Textarea(attrs={"rows": 5, "class": "campo"}))
    motivo = forms.CharField(label="Motivo de la revisión", widget=forms.Textarea(attrs={"rows": 2, "class": "campo"}))

    def __init__(self, *args, liquidacion, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["informes"].queryset = ActividadTecnico.objects.filter(
            cliente_id=liquidacion.cliente_id, enviado_en__isnull=False,
        ).select_related("tecnico").order_by("-fecha", "-pk")
        from .modelos_costeo import CosteoServicio
        c = CosteoServicio.objects.filter(liquidacion=liquidacion).first()
        if c:
            self.fields['informes'].queryset = self.fields['informes'].queryset.filter(pk__in=[i['id'] for i in c.origen_snapshot])
            self.fields['informes'].disabled = True
            self.initial['informes'] = [i['id'] for i in c.origen_snapshot]
            self.initial['costeo_version'] = c.version



def inicial_concepto(liquidacion):
    informes = list(informes_de_liquidacion(liquidacion))
    return {
        "version": liquidacion.historial_concepto.order_by("-pk").values_list("pk", flat=True).first() or 0,
        "informes": [i.pk for i in informes],
        "diagnostico": liquidacion.diagnostico_revisado or "\n\n".join(i.diagnostico for i in informes if i.diagnostico),
        "trabajo": liquidacion.trabajo_revisado or "\n\n".join(i.labor_realizada for i in informes if i.labor_realizada),
    }


def contexto_concepto(liquidacion, usuario, formulario=None):
    permitido = puede_revisar_concepto(usuario, liquidacion)
    return {
        "informes_concepto": informes_de_liquidacion(liquidacion),
        "puede_revisar_concepto": permitido,
        "form_concepto": formulario if formulario is not None else (
            ConceptoCoordinadorForm(liquidacion=liquidacion, initial=inicial_concepto(liquidacion)) if permitido else None),
        "historial_concepto": liquidacion.historial_concepto.select_related("registrado_por"),
    }


@transaction.atomic
def guardar_concepto(liquidacion_id, usuario, datos):
    liquidacion = Liquidacion.objects.select_for_update().get(pk=liquidacion_id)
    if not puede_revisar_concepto(usuario, liquidacion):
        raise PermissionDenied("Solo coordinación puede revisar el concepto durante la revisión y sin revisar su propia liquidación.")
    form = ConceptoCoordinadorForm(datos, liquidacion=liquidacion)
    if not form.is_valid():
        return liquidacion, form, False
    version = liquidacion.historial_concepto.order_by("-pk").values_list("pk", flat=True).first() or 0
    if form.cleaned_data["version"] != version:
        form.add_error(None, "El concepto cambió en otra sesión. Recargue la liquidación antes de editar.")
        return liquidacion, form, False
    from .modelos_costeo import CosteoServicio
    c = CosteoServicio.objects.select_for_update().filter(liquidacion=liquidacion).first()
    if c and form.cleaned_data['costeo_version'] != c.version:
        form.add_error(None, 'La liquidación cambió en otra sesión. Actualice antes de revisar el concepto.')
        return liquidacion, form, False
    # Los informes asociados a consumos incorporados siempre se conservan como origen.
    ids = set(form.cleaned_data["informes"].values_list("pk", flat=True))
    ids.update(informes_de_materiales(liquidacion).values_list("pk", flat=True))
    informes = list(ActividadTecnico.objects.filter(pk__in=ids).select_for_update().select_related("tecnico").order_by("pk"))
    if any(i.cliente_id != liquidacion.cliente_id or not i.enviado_en for i in informes):
        form.add_error("informes", "Los informes deben estar enviados y pertenecer a esta unidad.")
        return liquidacion, form, False
    originales = [{"id": i.pk, "numero": i.numero_informe or str(i.pk), "fecha": i.fecha.isoformat(),
        "tecnico": i.tecnico.nombre, "diagnostico": i.diagnostico, "trabajo": i.labor_realizada,
        "servicio_id": i.servicio_id, "remision_id": i.remision_id} for i in informes]
    RevisionConceptoLiquidacion.objects.create(
        liquidacion=liquidacion, diagnostico_anterior=liquidacion.diagnostico_revisado,
        trabajo_anterior=liquidacion.trabajo_revisado,
        diagnostico_nuevo=form.cleaned_data["diagnostico"], trabajo_nuevo=form.cleaned_data["trabajo"],
        motivo=form.cleaned_data["motivo"], informes_originales=originales, registrado_por=usuario,
    )
    liquidacion.diagnostico_revisado = form.cleaned_data["diagnostico"]
    liquidacion.trabajo_revisado = form.cleaned_data["trabajo"]
    liquidacion.concepto_revisado_por = usuario
    liquidacion.concepto_revisado_en = timezone.now()
    liquidacion.save(update_fields=["diagnostico_revisado", "trabajo_revisado", "concepto_revisado_por", "concepto_revisado_en", "fecha_actualizacion"])
    liquidacion.informes_referencia.set(informes)
    if c:
        from .costeo_servicios import avanzar_version, evento
        avanzar_version(c)
        evento(c, usuario, 'Concepto revisado por coordinación', {'revision': liquidacion.historial_concepto.order_by('-pk').values_list('pk', flat=True).first()})
    return liquidacion, form, True
