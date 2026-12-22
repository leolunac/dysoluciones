from decimal import Decimal
from django import forms
from .permisos_bitacora import responsables_permitidos
from .sectores import FormularioSectorMixin

from .models import (
    Emergencia,
    EquipoUnidad,
    TanqueUnidad,
    BitacoraOperativa,
    Accesorio,
    RemisionTecnico,
    DetalleRemision,
    ActividadTecnico,
    MantenimientoPreventivo,
    MedicionEquipoPreventivo,
    RevisionComponentePreventivo,
    RevisionTanquePreventivo,
    ProgramacionMantenimientoPreventivo,
)

class NuevaLlamadaForm(FormularioSectorMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["tipo_servicio"]
        campo.choices = [opcion for opcion in campo.choices if opcion[0] != "LAVADO"]

    def clean_tipo_servicio(self):
        tipo = self.cleaned_data["tipo_servicio"]
        if tipo == "LAVADO":
            raise forms.ValidationError("Los lavados se registran desde Programación de lavados.")
        return tipo

    class Meta:
        model = Emergencia
        fields = [
            "cliente",
            "sector",
            "tipo_servicio",
            "persona_llama",
            "telefono_llama",
            "recibido_por",
            "prioridad",
            "descripcion_falla",
            "tecnico",
        ]
        widgets = {
            "descripcion_falla": forms.Textarea(attrs={"rows": 4}),
        }

    def save(self, commit=True):
        servicio = super().save(commit=False)
        servicio.estado = "EN_PROCESO"

        if commit:
            servicio.save()

        return servicio


class GestionServicioForm(FormularioSectorMixin, forms.ModelForm):
    class Meta:
        model = Emergencia
        fields = [
            "sector",
            "estado",
            "fecha_atencion",
            "diagnostico",
            "solucion_aplicada",
            "materiales_usados",
            "horas_trabajadas",
            "resultado_servicio",
            "requiere_regreso",
            "requiere_cotizacion",
            "cliente_conforme",
            "observacion_cierre",
            "observaciones_internas",
            "aprobada_por_gerencia",
        ]
        widgets = {
            "fecha_atencion": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "diagnostico": forms.Textarea(attrs={"rows": 4}),
            "solucion_aplicada": forms.Textarea(attrs={"rows": 4}),
            "materiales_usados": forms.Textarea(attrs={"rows": 3}),
            "observacion_cierre": forms.Textarea(attrs={"rows": 3}),
            "observaciones_internas": forms.Textarea(attrs={"rows": 3}),
        }


class LevantamientoEquipoForm(forms.ModelForm):
    class Meta:
        model = EquipoUnidad
        fields = [
            "cliente",
            "tipo",
            "cantidad",
            "torre",
            "ubicacion",
            "marca",
            "modelo",
            "serie",
            "potencia",
            "voltaje",
            "control",
            "valor_comercial",
            "estado",
            "causa_fuera_servicio",
            "ultima_revision",
            "observaciones",
        ]

        widgets = {
            "cliente": forms.Select(attrs={"class": "form-control"}),
            "tipo": forms.Select(attrs={"class": "form-control"}),
            "cantidad": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "1",
                "value": "1",
            }),
            "torre": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ejemplo: Torre 1",
            }),
            "ubicacion": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ejemplo: Cuarto de bombas, sótano",
            }),
            "marca": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Marca del equipo",
            }),
            "modelo": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Modelo",
            }),
            "serie": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Número de serie",
            }),
            "potencia": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ejemplo: 5 HP",
            }),
            "voltaje": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ejemplo: 220 V",
            }),
            "control": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ejemplo: Arranque directo, variador",
            }),
            "valor_comercial": forms.NumberInput(attrs={
                "class": "form-control",
                "step": "0.01",
                "min": "0",
                "placeholder": "Valor estimado, si se conoce",
            }),
            "estado": forms.Select(attrs={"class": "form-control"}),
            "causa_fuera_servicio": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Explique la causa si está en reparación o fuera de servicio",
            }),
            "ultima_revision": forms.DateInput(attrs={
                "class": "form-control",
                "type": "date",
            }),
            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Observaciones generales del levantamiento",
            }),
        }

        labels = {
            "cliente": "Unidad o cliente",
            "tipo": "Tipo de activo",
            "cantidad": "Cantidad",
            "torre": "Torre o bloque",
            "ubicacion": "Ubicación exacta",
            "marca": "Marca",
            "modelo": "Modelo",
            "serie": "Número de serie",
            "potencia": "Potencia",
            "voltaje": "Voltaje",
            "control": "Tipo de control",
            "valor_comercial": "Valor comercial estimado",
            "estado": "Estado actual",
            "causa_fuera_servicio": "Causa o novedad",
            "ultima_revision": "Fecha de levantamiento o última revisión",
            "observaciones": "Observaciones",
        }

    def clean(self):
        cleaned_data = super().clean()
        estado = cleaned_data.get("estado")
        causa = cleaned_data.get("causa_fuera_servicio")

        if estado in ["EN_REPARACION", "FUERA_SERVICIO"]:
            if not causa or not causa.strip():
                self.add_error(
                    "causa_fuera_servicio",
                    "Debe indicar la causa o novedad del equipo.",
                )

        return cleaned_data
class BitacoraOperativaForm(FormularioSectorMixin, forms.ModelForm):

    class Meta:
        model = BitacoraOperativa

        fields = (
            "titulo",
            "tipo",
            "prioridad",
            "descripcion",
            "accion_pendiente",
            "cliente",
            "sector",
            "tecnico",
            "servicio",
            "actividad",
            "responsable",
            "estado",
            "fecha_compromiso",
        )

        widgets = {
            "titulo": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Ejemplo: Llamar al administrador",
                }
            ),

            "tipo": forms.Select(
                attrs={"class": "form-control"}
            ),

            "prioridad": forms.Select(
                attrs={"class": "form-control"}
            ),

            "descripcion": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Describa la novedad o seguimiento realizado.",
                }
            ),

            "accion_pendiente": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "Indique qué acción queda pendiente.",
                }
            ),

            "cliente": forms.Select(
                attrs={"class": "form-control"}
            ),

            "tecnico": forms.Select(
                attrs={"class": "form-control"}
            ),

            "servicio": forms.Select(
                attrs={"class": "form-control"}
            ),

            "actividad": forms.Select(
                attrs={"class": "form-control"}
            ),

            "responsable": forms.Select(
                attrs={"class": "form-control"}
            ),

            "estado": forms.Select(
                attrs={"class": "form-control"}
            ),

            "fecha_compromiso": forms.DateTimeInput(
                attrs={
                    "class": "form-control",
                    "type": "datetime-local",
                }
            ),

        }

        labels = {
            "cliente": "Unidad / Cliente",
            "tecnico": "Técnico relacionado",
            "servicio": "Caso 7x24 relacionado",
            "actividad": "Actividad técnica relacionada",
            "responsable": "Responsable del seguimiento",
            "fecha_compromiso": "Fecha y hora del compromiso",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.estado != "IMPORTADO":
            self.fields["estado"].choices = [(valor, etiqueta) for valor, etiqueta in BitacoraOperativa.ESTADO if valor != "IMPORTADO"]
        self.fields["responsable"].queryset = responsables_permitidos(
            self.fields["responsable"].queryset
        )

        # Inicialmente no mostramos todos los casos y actividades
        # de todas las unidades.
        self.fields["servicio"].queryset = Emergencia.objects.none()
        self.fields["actividad"].queryset = ActividadTecnico.objects.none()

        cliente_id = None
        servicio_id = None

        # Cuando el formulario viene por POST.
        if self.is_bound:
            cliente_id = self.data.get("cliente")
            servicio_id = self.data.get("servicio")

        # Cuando estamos editando una bitácora existente.
        elif self.instance and self.instance.pk:
            cliente_id = self.instance.cliente_id
            servicio_id = self.instance.servicio_id

        if cliente_id and str(cliente_id).isdecimal():
            self.fields["servicio"].queryset = (
                Emergencia.objects
                .filter(cliente_id=cliente_id)
                .order_by("-fecha_llamada")
            )

            actividades = (
                ActividadTecnico.objects
                .filter(cliente_id=cliente_id)
                .select_related(
                    "tecnico",
                    "cliente",
                    "servicio",
                )
                .order_by(
                    "-fecha",
                    "-hora_llegada",
                    "-id",
                )
            )

            # Si ya existe un caso seleccionado,
            # mostramos actividades de ese caso.
            if servicio_id and str(servicio_id).isdecimal():
                actividades = actividades.filter(
                    servicio_id=servicio_id
                )

            self.fields["actividad"].queryset = actividades
    def save(self, commit=True):
        self.instance.visible_cliente = False
        return super().save(commit=commit)

 # =========================================================
# REMISIONES DE ACCESORIOS A TÉCNICOS
# =========================================================

class RemisionTecnicoForm(forms.ModelForm):

    class Meta:
        model = RemisionTecnico

        fields = (
            "numero_remision",
            "fecha",
            "tecnico",
            "cliente",
            "servicio",
            "observaciones",
        )

        widgets = {
            "numero_remision": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Se asignará al guardar",
            }),

            "fecha": forms.DateTimeInput(
                attrs={
                    "class": "form-control",
                    "type": "datetime-local",
                },
                format="%Y-%m-%dT%H:%M",
            ),

            "tecnico": forms.Select(attrs={
                "class": "form-control",
            }),

            "cliente": forms.Select(attrs={
                "class": "form-control",
            }),

            "servicio": forms.Select(attrs={
                "class": "form-control",
            }),

            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Observaciones de la entrega",
            }),
        }

        labels = {
            "numero_remision": "Número automático de remisión",
            "fecha": "Fecha y hora de entrega",
            "tecnico": "Técnico",
            "cliente": "Unidad / cliente",
            "servicio": "Caso 7x24 relacionado",
            "observaciones": "Observaciones",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["fecha"].input_formats = [
            "%Y-%m-%dT%H:%M",
        ]

        self.fields["numero_remision"].required = False
        self.fields["numero_remision"].disabled = True
        self.fields["numero_remision"].initial = self.instance.numero_remision or ""
        self.fields["servicio"].required = True
        self.fields["servicio"].error_messages["required"] = (
            "Seleccione el caso al que corresponde esta entrega. "
            "Si todavía no existe, créelo y asigne el técnico antes de registrar la remisión."
        )
        self.fields["servicio"].queryset = (
            Emergencia.objects.select_related("cliente", "tecnico").order_by("-id")
        )
        self.fields["tecnico"].required = False
        self.fields["cliente"].required = False

    def clean(self):
        cleaned_data = super().clean()
        tecnico = cleaned_data.get("tecnico")
        cliente = cleaned_data.get("cliente")
        servicio = cleaned_data.get("servicio")

        if servicio:
            cliente = servicio.cliente
            cleaned_data["cliente"] = cliente
            self.instance.cliente = cliente

            if servicio.tecnico_id:
                tecnico = servicio.tecnico
                cleaned_data["tecnico"] = tecnico
                self.instance.tecnico = tecnico
            else:
                self.add_error(
                    "servicio",
                    "El caso 7x24 todavía no tiene un técnico asignado.",
                )
        else:
            if not tecnico:
                self.add_error(
                    "tecnico",
                    "Seleccione el técnico que recibe la remisión.",
                )
            if not cliente:
                self.add_error(
                    "cliente",
                    "Seleccione la unidad que recibe la remisión.",
                )

        return cleaned_data


class DetalleRemisionForm(forms.ModelForm):

    class Meta:
        model = DetalleRemision

        fields = (
            "accesorio",
            "codigo_accesorio",
            "descripcion_accesorio",
            "cantidad_entregada",
            "cantidad_utilizada",
            "cantidad_devuelta",
            "observaciones",
        )

        widgets = {
            "accesorio": forms.HiddenInput(),

            "codigo_accesorio": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Código",
            }),

            "descripcion_accesorio": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Descripción del accesorio",
            }),

            "cantidad_entregada": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "step": "0.01",
            }),

            "cantidad_utilizada": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "step": "0.01",
            }),

            "cantidad_devuelta": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "step": "0.01",
            }),

            "observaciones": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Observaciones",
            }),
        }

        labels = {
            "accesorio": "Accesorio del catálogo",
            "codigo_accesorio": "Código",
            "descripcion_accesorio": "Accesorio",
            "cantidad_entregada": "Entregado",
            "cantidad_utilizada": "Utilizado",
            "cantidad_devuelta": "Devuelto",
            "observaciones": "Observaciones",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["accesorio"].queryset = Accesorio.objects.filter(
            activo=True,
        ).order_by("descripcion")
        self.fields["codigo_accesorio"].required = False
        self.fields["descripcion_accesorio"].required = False

    def clean(self):
        cleaned_data = super().clean()

        entregada = cleaned_data.get("cantidad_entregada") or Decimal("0")
        utilizada = cleaned_data.get("cantidad_utilizada") or Decimal("0")
        devuelta = cleaned_data.get("cantidad_devuelta") or Decimal("0")

        if cleaned_data.get("DELETE"):
            return cleaned_data

        accesorio = cleaned_data.get("accesorio")
        descripcion = (cleaned_data.get("descripcion_accesorio") or "").strip()

        if accesorio:
            cleaned_data["codigo_accesorio"] = accesorio.codigo
            cleaned_data["descripcion_accesorio"] = accesorio.descripcion
            self.instance.codigo_accesorio = accesorio.codigo
            self.instance.descripcion_accesorio = accesorio.descripcion
        elif not descripcion:
            raise forms.ValidationError(
                "Seleccione un accesorio del catálogo o use Otro / No encontrado."
            )

        if entregada <= 0:
            raise forms.ValidationError(
                "La cantidad entregada debe ser mayor que cero."
            )

        if entregada < 0 or utilizada < 0 or devuelta < 0:
            raise forms.ValidationError(
                "Las cantidades no pueden ser negativas."
            )

        if not self.instance.pk and devuelta != 0:
            self.add_error("cantidad_devuelta", "La devolución se registra cuando quien entregó confirme la recepción física.")

        if utilizada + devuelta > entregada:
            raise forms.ValidationError(
                "La cantidad utilizada más la devuelta "
                "no puede superar la cantidad entregada."
            )

        return cleaned_data


DetalleRemisionFormSet = forms.inlineformset_factory(
    RemisionTecnico,
    DetalleRemision,
    form=DetalleRemisionForm,
    extra=0,
    min_num=1,
    validate_min=True,
    max_num=50,
    validate_max=True,
    can_delete=True,
)
class DetalleConciliacionForm(forms.ModelForm):

    cantidad_utilizada = forms.DecimalField(
        required=False,
        initial=0,
        min_value=0,
        decimal_places=2,
        max_digits=10,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "min": "0",
            "step": "0.01",
        }),
    )

    cantidad_devuelta = forms.DecimalField(
        required=False,
        initial=0,
        min_value=0,
        decimal_places=2,
        max_digits=10,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "min": "0",
            "step": "0.01",
        }),
    )

    class Meta:
        model = DetalleRemision
        fields = (
            "cantidad_utilizada",
            "cantidad_devuelta",
            "observaciones",
        )
        widgets = {
            "observaciones": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Observaciones",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # En remisiones nuevas, el consumo proviene del informe del técnico
        # y coordinación solo registra la devolución. Las remisiones antiguas
        # sin relación al catálogo conservan la captura manual para no perder
        # compatibilidad con la información histórica.
        if self.instance and self.instance.pk and self.instance.accesorio_id:
            self.fields["cantidad_utilizada"].widget = forms.HiddenInput()

    def clean(self):
        cleaned_data = super().clean()

        if self.instance and self.instance.pk and self.instance.accesorio_id:
            utilizada = self.instance.cantidad_utilizada
        else:
            utilizada = cleaned_data.get("cantidad_utilizada") or Decimal("0")
        devuelta = cleaned_data.get("cantidad_devuelta") or Decimal("0")
        cleaned_data["cantidad_utilizada"] = utilizada
        cleaned_data["cantidad_devuelta"] = devuelta
        entregada = (
            self.instance.cantidad_entregada
            if self.instance and self.instance.pk
            else Decimal("0")
        )

        if utilizada < 0 or devuelta < 0:
            raise forms.ValidationError(
                "Las cantidades no pueden ser negativas."
            )

        if utilizada + devuelta > entregada:
            raise forms.ValidationError(
                "La cantidad utilizada más la devuelta "
                "no puede superar la cantidad entregada."
            )

        return cleaned_data


DetalleConciliacionFormSet = forms.inlineformset_factory(
    RemisionTecnico,
    DetalleRemision,
    form=DetalleConciliacionForm,
    extra=0,
    can_delete=False,
)
class ActividadTecnicoForm(forms.ModelForm):

    class Meta:
        model = ActividadTecnico

        fields = (
            "tecnico",
            "cliente",
            "servicio",
            "remision",
            "tipo_actividad",
            "modalidad_correctivo",
            "fecha",
            "hora_llegada",
            "hora_salida",
            "diagnostico",
            "labor_realizada",
            "resultado",
            "requiere_regreso",
            "requiere_cotizacion",
            "observaciones",
            
        )

        widgets = {
            "modalidad_correctivo": forms.Select(attrs={"class": "form-control"}),
            "tecnico": forms.Select(attrs={
                "class": "form-control",
            }),

            "cliente": forms.Select(attrs={
                "class": "form-control",
            }),

            "servicio": forms.Select(attrs={
                "class": "form-control",
            }),

            "tipo_actividad": forms.Select(attrs={
                "class": "form-control",
            }),

            "fecha": forms.DateInput(attrs={
                "class": "form-control",
                "type": "date",
            }),
            "hora_llegada": forms.TimeInput(attrs={
    "class": "form-control",
    "type": "time",
}),

"hora_salida": forms.TimeInput(attrs={
    "class": "form-control",
    "type": "time",
}),


            

            "diagnostico": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Diagnóstico encontrado en la unidad",
            }),

            "labor_realizada": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Describa la labor realizada por el técnico",
            }),

            "resultado": forms.Select(attrs={
                "class": "form-control",
            }),

            "requiere_regreso": forms.CheckboxInput(attrs={
                "class": "form-check-input",
            }),

            "requiere_cotizacion": forms.CheckboxInput(attrs={
                "class": "form-check-input",
            }),

            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Observaciones adicionales",
            }),
            "remision": forms.Select(attrs={
                "class": "form-control",
            }),
        }

        labels = {
            "tecnico": "Técnico",
            "cliente": "Unidad / Cliente",
            "servicio": "Caso 7x24 relacionado",
            "tipo_actividad": "Tipo de actividad",
            "fecha": "Fecha",
            "hora_llegada": "Hora de llegada a la unidad",
            "hora_salida": "Hora de salida de la unidad",
            "diagnostico": "Diagnóstico",
            "labor_realizada": "Labor realizada",
            "resultado": "Resultado",
            "requiere_regreso": "Requiere regresar",
            "requiere_cotizacion": "Requiere cotización",
            "observaciones": "Observaciones",
            "remision": "Remisión relacionada",
        }

    def __init__(self, *args, **kwargs):
        exigir_envio = kwargs.pop("exigir_envio", False)
        super().__init__(*args, **kwargs)
        self.exigir_modalidad = exigir_envio

        # Los preventivos tienen su propio formulario de inspección y nunca
        # deben pasar por el formulario que registra accesorios utilizados.
        self.fields["tipo_actividad"].choices = [
            opcion
            for opcion in self.fields["tipo_actividad"].choices
            if opcion[0] not in {"PREVENTIVO", "LAVADO"}
        ]

        self.fields["servicio"].required = False
        self.fields["diagnostico"].required = False
        self.fields["resultado"].required = False
        self.fields["observaciones"].required = False
        self.fields["remision"].required = False

        if exigir_envio:
            self.fields["hora_llegada"].required = True
            self.fields["hora_salida"].required = True
            self.fields["resultado"].required = True

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("tipo_actividad") == "CORRECTIVO":
            if self.exigir_modalidad and not cleaned_data.get("modalidad_correctivo"):
                self.add_error("modalidad_correctivo", "Seleccione Normal, Emergencia u Horario extendido.")
        else:
            cleaned_data["modalidad_correctivo"] = ""

        fecha = cleaned_data.get("fecha")
        hora_llegada = cleaned_data.get("hora_llegada")
        hora_salida = cleaned_data.get("hora_salida")

        if fecha and hora_llegada and hora_salida:
            from datetime import datetime, timedelta

            llegada = datetime.combine(
                fecha,
                hora_llegada,
            )

            salida = datetime.combine(
                fecha,
                hora_salida,
            )

            # Permite servicios que terminan después de medianoche.
            if salida < llegada:
                salida += timedelta(days=1)

            duracion = salida - llegada

            # Evita registros probablemente equivocados.
            if duracion > timedelta(hours=12):
                raise forms.ValidationError(
                    "La permanencia calculada supera las 12 horas. "
                    "Revise la hora de llegada y la hora de salida."
                )

        return cleaned_data
 # =========================================================
# MANTENIMIENTO PREVENTIVO
# =========================================================

class MantenimientoPreventivoForm(forms.ModelForm):

    class Meta:
        model = MantenimientoPreventivo

        fields = [
            "control_nivel",
            "tablero_electrico",
            "novedades",
            "resultado_preventivo",
            "persona_recibe",
            "cargo_recibe",
            "firma_recibido",
        ]

        widgets = {
            "control_nivel": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Describa la revisión del control de nivel",
            }),

            "tablero_electrico": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Describa la revisión del tablero eléctrico",
            }),

            "novedades": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Novedades encontradas durante el mantenimiento",
            }),

            "resultado_preventivo": forms.Select(attrs={
                "class": "form-control",
            }),

            "persona_recibe": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Nombre de quien recibe el servicio",
            }),

            "cargo_recibe": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Cargo de quien recibe",
            }),

            "firma_recibido": forms.ClearableFileInput(attrs={
                "class": "form-control",
            }),
        }

        labels = {
            "control_nivel": "Control de nivel",
            "tablero_electrico": "Tablero eléctrico",
            "novedades": "Novedades",
            "resultado_preventivo": "Resultado del mantenimiento",
            "persona_recibe": "Persona que recibe",
            "cargo_recibe": "Cargo",
            "firma_recibido": "Firma / soporte de recibido",
        }

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("resultado_preventivo") == "CON_NOVEDAD"
            and not (cleaned_data.get("novedades") or "").strip()
        ):
            self.add_error(
                "novedades",
                "Describa la anomalía encontrada antes de enviar el mantenimiento.",
            )
        return cleaned_data


class RevisionPreventivoForm(forms.Form):
    DECISION = [
        ("APROBAR", "Aprobar y publicar para el cliente"),
        ("DEVOLVER", "Devolver al técnico para corregir"),
    ]

    decision = forms.ChoiceField(
        label="Decisión de revisión",
        choices=DECISION,
        widget=forms.RadioSelect,
    )
    observaciones_revision = forms.CharField(
        label="Observaciones de la revisión",
        required=False,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 4,
            "placeholder": "Explique la corrección solicitada o deje una constancia de la revisión.",
        }),
    )
    cliente_informado = forms.BooleanField(
        label="Confirmo que el cliente o la administración fue informado",
        required=False,
    )
    medio_notificacion = forms.CharField(
        label="Medio utilizado para informar",
        required=False,
        max_length=120,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Ejemplo: llamada, correo o reunión",
        }),
    )
    estado_anomalia = forms.ChoiceField(
        label="Estado de la corrección",
        choices=MantenimientoPreventivo.ESTADO_ANOMALIA,
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    def __init__(self, *args, preventivo=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.preventivo = preventivo
        if preventivo and not self.is_bound:
            self.initial.update({
                "observaciones_revision": preventivo.observaciones_revision,
                "cliente_informado": preventivo.cliente_informado,
                "medio_notificacion": preventivo.medio_notificacion,
                "estado_anomalia": preventivo.estado_anomalia,
            })

    def clean(self):
        cleaned_data = super().clean()
        decision = cleaned_data.get("decision")
        observaciones = (cleaned_data.get("observaciones_revision") or "").strip()
        informado = cleaned_data.get("cliente_informado")
        medio = (cleaned_data.get("medio_notificacion") or "").strip()
        estado_anomalia = cleaned_data.get("estado_anomalia")

        if decision == "DEVOLVER" and not observaciones:
            self.add_error(
                "observaciones_revision",
                "Explique al técnico qué debe corregir.",
            )

        tiene_anomalia = (
            self.preventivo
            and self.preventivo.resultado_preventivo == "CON_NOVEDAD"
        )
        if decision == "APROBAR" and tiene_anomalia:
            if not informado:
                self.add_error(
                    "cliente_informado",
                    "Confirme cómo se informó la anomalía al cliente o la administración.",
                )
            if not medio:
                self.add_error(
                    "medio_notificacion",
                    "Indique el medio utilizado para informar la anomalía.",
                )
            if estado_anomalia == "NO_APLICA":
                self.add_error(
                    "estado_anomalia",
                    "Seleccione el estado actual de la corrección.",
                )
        elif not tiene_anomalia:
            cleaned_data["estado_anomalia"] = "NO_APLICA"

        return cleaned_data


class SeguimientoAnomaliaPreventivoForm(forms.Form):
    estado_anomalia = forms.ChoiceField(
        label="Estado actual de la corrección",
        choices=MantenimientoPreventivo.ESTADO_ANOMALIA,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    observacion = forms.CharField(
        label="Constancia del seguimiento",
        required=False,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
            "placeholder": "Ejemplo: el cliente lo incluirá en el presupuesto del próximo mes.",
        }),
    )


class ProgramacionPreventivoForm(FormularioSectorMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cliente"].queryset = self.fields["cliente"].queryset.filter(
            activo=True,
        )
        from .lavados import equipo_disponible
        self.fields["tecnico"].queryset = equipo_disponible()
        self.fields["tecnico"].required = False
        self.fields["tecnico"].empty_label = "Sin asignar — definir después"
        self.fields["tecnico"].help_text = "Puede programar la visita ahora y asignar el técnico más adelante desde Programación mensual."

    class Meta:
        model = ProgramacionMantenimientoPreventivo
        fields = [
            "cliente",
            "sector",
            "tecnico",
            "fecha_programada",
            "hora_programada",
            "observaciones",
        ]
        widgets = {
            "cliente": forms.Select(attrs={"class": "form-control"}),
            "sector": forms.Select(attrs={"class": "form-control"}),
            "tecnico": forms.Select(attrs={"class": "form-control"}),
            "fecha_programada": forms.DateInput(attrs={
                "class": "form-control",
                "type": "date",
            }),
            "hora_programada": forms.TimeInput(attrs={
                "class": "form-control",
                "type": "time",
            }),
            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
            }),
        }


# =========================================================
# MEDICIÓN DE EQUIPOS
# =========================================================

class MedicionEquipoPreventivoForm(forms.ModelForm):

    class Meta:
        model = MedicionEquipoPreventivo

        fields = [
            "equipo",
            "nombre_equipo",
            "voltaje_medido",
            "corriente_medida",
            "estado",
            "observaciones",
        ]

        widgets = {
            "equipo": forms.Select(attrs={
                "class": "form-control",
            }),

            "nombre_equipo": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Nombre o identificación del equipo",
            }),

            "voltaje_medido": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej: 220 V",
            }),

            "corriente_medida": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej: 8.5 A",
            }),

            "estado": forms.Select(attrs={
                "class": "form-control",
            }),

            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Observaciones del equipo",
            }),
        }

        labels = {
            "equipo": "Equipo registrado",
            "nombre_equipo": "Nombre del equipo",
            "voltaje_medido": "Voltaje medido",
            "corriente_medida": "Corriente medida",
            "estado": "Estado",
            "observaciones": "Observaciones",
        }


# =========================================================
# COMPONENTES HIDRÁULICOS
# =========================================================

class RevisionComponentePreventivoForm(forms.ModelForm):

    class Meta:
        model = RevisionComponentePreventivo

        fields = [
            "tipo",
            "estado",
            "observaciones",
        ]

        widgets = {
            "tipo": forms.Select(attrs={
                "class": "form-control",
            }),

            "estado": forms.Select(attrs={
                "class": "form-control",
            }),

            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Observaciones del componente",
            }),
        }

        labels = {
            "tipo": "Componente",
            "estado": "Estado",
            "observaciones": "Observaciones",
        }


# =========================================================
# TANQUES HIDRONEUMÁTICOS
# =========================================================

class RevisionTanquePreventivoForm(forms.ModelForm):

    class Meta:
        model = RevisionTanquePreventivo

        fields = [
            "tanque",
            "descripcion_tanque",
            "capacidad",
            "precarga_aire",
            "observaciones",
        ]

        widgets = {
            "tanque": forms.Select(attrs={
                "class": "form-control",
            }),

            "descripcion_tanque": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Descripción del tanque",
            }),

            "capacidad": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej: 300 litros",
            }),

            "precarga_aire": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej: 28 PSI",
            }),

            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Observaciones del tanque",
            }),
        }

        labels = {
            "tanque": "Tanque registrado",
            "descripcion_tanque": "Descripción",
            "capacidad": "Capacidad",
            "precarga_aire": "Precarga de aire",
            "observaciones": "Observaciones",
        }

class SeguimientoBitacoraForm(forms.Form):
    comentario = forms.CharField(
        label="Comentario de seguimiento", max_length=8000,
        widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Describa lo realizado o lo que queda pendiente."}),
    )
    estado = forms.ChoiceField(
        label="Estado después del seguimiento", required=False,
        choices=[("", "Mantener estado actual")] + [(valor, etiqueta) for valor, etiqueta in BitacoraOperativa.ESTADO if valor != "IMPORTADO"],
    )
